"""AWS Marketplace registration and account linking, end to end against the
real database (the backend-tests CI job's Postgres) with a fake ResolveCustomer.

What these pin down, in the order a buyer meets them:

  POST /aws-marketplace/register   token -> verified licence -> handle cookie,
                                   303 to the SPA. Never a token in a URL, a
                                   log line, a cookie or the database. Never
                                   access.
  GET  /aws-marketplace/registration   state only, no AWS identifiers.
  POST /aws-marketplace/link       the signed-in founder claims it; a licence
                                   owned by someone else is refused, never
                                   moved; retries are safe; concurrent claims
                                   resolve to exactly one owner.
"""

from __future__ import annotations

import logging
import secrets
import threading
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.aws_marketplace import client as mp
from app.aws_marketplace.client import ResolveCustomerError, ResolvedCustomer, get_metering_client
from app.aws_marketplace.errors import MarketplaceAccountAlreadyLinkedError
from app.aws_marketplace.service import MarketplaceRegistrationService, hash_handle
from app.core.auth import AuthUser
from app.core.auth.tokens import create_access_token
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app

BASE = "/api/v1/aws-marketplace"
PRODUCT = "prod-ally-test"
FIELD = "x-amzn-marketplace-token"
COOKIE = settings.AWS_MARKETPLACE_COOKIE_NAME


class FakeMetering:
    """Stands in for ResolveCustomer. Records only whether it was called -- a
    fake that kept tokens would make the "no token anywhere" checks lie."""

    def __init__(self, *, resolved: ResolvedCustomer | None = None,
                 error: ResolveCustomerError | None = None):
        self.resolved = resolved
        self.error = error
        self.calls = 0

    def resolve_customer(self, registration_token: str) -> ResolvedCustomer:
        self.calls += 1
        if self.error:
            raise self.error
        return self.resolved


def _account() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(12))


def _resolved(account: str | None = None, *, product: str = PRODUCT,
              license_arn: str | None = "default") -> ResolvedCustomer:
    account = account or _account()
    if license_arn == "default":
        license_arn = f"arn:aws:license-manager::{account}:license:l-{uuid4().hex[:16]}"
    return ResolvedCustomer(customer_aws_account_id=account, product_code=product,
                            license_arn=license_arn)


@pytest.fixture(autouse=True)
def _configured(monkeypatch):
    monkeypatch.setattr(settings, "AWS_MARKETPLACE_PRODUCT_CODE", PRODUCT)
    monkeypatch.setattr(settings, "PUBLIC_APP_URL", "https://app.goxlally.ai")
    yield
    app.dependency_overrides.pop(get_metering_client, None)


@pytest.fixture
def client():
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def cleanup():
    """Customers created by a test, deleted afterwards (handles cascade)."""
    accounts: list[str] = []
    yield accounts
    db = SessionLocal()
    for account in accounts:
        db.execute(text("delete from aws_marketplace_customers "
                        "where customer_aws_account_id = :a"), {"a": account})
    db.commit()
    db.close()


@pytest.fixture
def make_founder():
    created: list[tuple[int, str]] = []

    def _make(plan_type: str = "free") -> tuple[int, str]:
        db = SessionLocal()
        uid = str(uuid4())
        email = f"mp-test+{uid[:8]}@verify.test"
        db.execute(text("insert into auth.users (id,instance_id,aud,role,email) values "
                        "(:i,'00000000-0000-0000-0000-000000000000','authenticated',"
                        "'authenticated',:e)"), {"i": uid, "e": email})
        fid = db.execute(text("insert into founders (user_id, full_name, email, plan_type) "
                              "values (:u, 'MP Test', :e, :p) returning founder_id"),
                         {"u": uid, "e": email, "p": plan_type}).scalar()
        db.commit()
        db.close()
        created.append((fid, uid))
        return fid, uid

    yield _make
    db = SessionLocal()
    for fid, uid in created:
        db.execute(text("delete from aws_marketplace_customers where founder_id = :f"),
                   {"f": fid})
        db.execute(text("delete from subscriptions where founder_id = :f"), {"f": fid})
        db.execute(text("delete from founders where founder_id = :f"), {"f": fid})
        db.execute(text("delete from auth.users where id = :u"), {"u": uid})
    db.commit()
    db.close()


def _use(fake: FakeMetering) -> FakeMetering:
    app.dependency_overrides[get_metering_client] = lambda: fake
    return fake


def _auth(uid: str) -> dict:
    token, _ = create_access_token(AuthUser(id=uid, email="mp@verify.test", provider="dev"))
    return {"Authorization": f"Bearer {token}"}


def _register(client, token: str = "reg-token-123"):
    return client.post(f"{BASE}/register", data={FIELD: token})


def _handle_from(response) -> str:
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=")
    return cookie.split(";", 1)[0].split("=", 1)[1]


def _link(client, uid: str, handle: str | None, confirm: bool = True):
    headers = _auth(uid)
    if handle is not None:
        headers["Cookie"] = f"{COOKIE}={handle}"
    return client.post(f"{BASE}/link", json={"confirm": confirm}, headers=headers)


def _customer(account: str) -> dict | None:
    db = SessionLocal()
    row = db.execute(text("select * from aws_marketplace_customers "
                          "where customer_aws_account_id = :a"), {"a": account}).mappings().first()
    db.close()
    return dict(row) if row else None


def _handles(account: str) -> list[dict]:
    db = SessionLocal()
    rows = db.execute(text(
        "select h.* from aws_marketplace_registration_handles h "
        "join aws_marketplace_customers c using (customer_id) "
        "where c.customer_aws_account_id = :a order by h.handle_id"), {"a": account}).mappings()
    out = [dict(r) for r in rows]
    db.close()
    return out


# -- registration ---------------------------------------------------------------


def test_valid_registration_records_the_licence_and_sets_a_handle_cookie(client, cleanup):
    resolved = _resolved()
    cleanup.append(resolved.customer_aws_account_id)
    fake = _use(FakeMetering(resolved=resolved))
    token = "reg-token-" + secrets.token_hex(8)

    r = _register(client, token)

    assert r.status_code == 303
    assert r.headers["location"] == "https://app.goxlally.ai/aws-marketplace/link"
    assert fake.calls == 1

    cookie = r.headers["set-cookie"]
    attrs = {p.strip().split("=")[0].lower() for p in cookie.split(";")[1:]}
    assert {"httponly", "secure", "samesite", "path", "max-age"} <= attrs
    assert "samesite=lax" in cookie.lower()
    assert "path=/api/v1/aws-marketplace" in cookie.lower()
    assert "domain" not in attrs  # host-only: lands on app.goxlally.ai behind the rewrite

    handle = _handle_from(r)
    row = _customer(resolved.customer_aws_account_id)
    assert row["license_arn"] == resolved.license_arn
    assert row["product_code"] == PRODUCT
    assert row["founder_id"] is None and row["linked_at"] is None

    (h,) = _handles(resolved.customer_aws_account_id)
    assert h["handle_hash"] == hash_handle(handle) != handle
    assert h["consumed_at"] is None
    ttl = h["expires_at"] - h["created_at"]
    assert timedelta(minutes=59) < ttl <= timedelta(minutes=60)

    # The raw token is nowhere: not in the redirect, the cookie or the database.
    assert token not in r.headers["location"] and token not in cookie
    assert token not in str(row) and token not in str(h)


def test_registration_never_logs_the_token(client, cleanup, caplog):
    resolved = _resolved()
    cleanup.append(resolved.customer_aws_account_id)
    _use(FakeMetering(resolved=resolved))
    token = "secret-" + secrets.token_hex(12)
    logging.disable(logging.NOTSET)
    try:
        with caplog.at_level(logging.DEBUG):
            r = _register(client, token)
    finally:
        logging.disable(logging.CRITICAL)
    assert r.status_code == 303
    assert caplog.records, "expected the registration to be logged"
    for record in caplog.records:
        assert token not in record.getMessage()
        assert token not in str(record.__dict__)


@pytest.mark.parametrize("data,kwargs", [
    ({}, {}),                                       # field missing
    ({FIELD: ""}, {}),                              # empty
    ({FIELD: "has spaces in it"}, {}),              # malformed
    ({FIELD: "x" * 5000}, {}),                      # absurd length
    (None, {"json": {FIELD: "abc"}}),               # not a form post at all
])
def test_missing_or_malformed_token_never_reaches_aws(client, data, kwargs):
    fake = _use(FakeMetering(resolved=_resolved()))
    r = client.post(f"{BASE}/register", data=data, **kwargs)
    assert r.status_code == 303
    assert r.headers["location"].endswith("/aws-marketplace/link?outcome=invalid")
    assert fake.calls == 0
    assert 'Max-Age=0' in r.headers.get("set-cookie", "") or "expires=" in \
        r.headers.get("set-cookie", "").lower()


@pytest.mark.parametrize("kind,outcome", [
    (mp.INVALID, "invalid"),
    (mp.EXPIRED, "expired"),
    (mp.THROTTLED, "unavailable"),
    (mp.UNAVAILABLE, "unavailable"),   # AWS SDK / transport failure
])
def test_aws_refusals_redirect_with_an_outcome_and_record_nothing(client, kind, outcome):
    _use(FakeMetering(error=ResolveCustomerError(kind, "SomeCode")))
    r = _register(client)
    assert r.status_code == 303
    assert r.headers["location"] == (
        f"https://app.goxlally.ai/aws-marketplace/link?outcome={outcome}")
    assert not r.headers.get("set-cookie", "").startswith(f"{COOKIE}=") or \
        "Max-Age=0" in r.headers["set-cookie"]


def test_a_token_for_another_product_is_refused(client, cleanup):
    resolved = _resolved(product="prod-someone-else")
    cleanup.append(resolved.customer_aws_account_id)
    _use(FakeMetering(resolved=resolved))
    r = _register(client)
    assert r.headers["location"].endswith("?outcome=unsupported")
    assert _customer(resolved.customer_aws_account_id) is None


def test_a_response_without_a_licence_arn_is_refused(client, cleanup):
    resolved = _resolved(license_arn=None)
    cleanup.append(resolved.customer_aws_account_id)
    _use(FakeMetering(resolved=resolved))
    r = _register(client)
    assert r.headers["location"].endswith("?outcome=unavailable")
    assert _customer(resolved.customer_aws_account_id) is None


def test_unconfigured_product_code_refuses_without_calling_aws(client, monkeypatch):
    monkeypatch.setattr(settings, "AWS_MARKETPLACE_PRODUCT_CODE", "")
    fake = _use(FakeMetering(resolved=_resolved()))
    r = _register(client)
    assert r.headers["location"].endswith("?outcome=unavailable")
    assert fake.calls == 0


def test_unconfigured_still_tells_a_missing_token_apart(client, monkeypatch):
    """The preview runbook's body-preservation check relies on this: with the
    product code unset, a POST without the field is 'invalid' and one with it
    is 'unavailable' -- so a deployment can prove the form body arrives
    without ever calling AWS."""
    monkeypatch.setattr(settings, "AWS_MARKETPLACE_PRODUCT_CODE", "")
    fake = _use(FakeMetering(resolved=_resolved()))
    without = client.post(f"{BASE}/register", data={"other": "1"})
    with_field = _register(client, "preview-check-not-a-real-token")
    assert without.headers["location"].endswith("?outcome=invalid")
    assert with_field.headers["location"].endswith("?outcome=unavailable")
    assert fake.calls == 0


def test_repeated_registration_is_one_licence_with_fresh_handles(client, cleanup):
    resolved = _resolved()
    cleanup.append(resolved.customer_aws_account_id)
    _use(FakeMetering(resolved=resolved))

    first = _register(client, "same-token")
    second = _register(client, "same-token")

    assert first.status_code == second.status_code == 303
    assert _handle_from(first) != _handle_from(second)
    db = SessionLocal()
    count = db.execute(text("select count(*) from aws_marketplace_customers "
                            "where customer_aws_account_id = :a"),
                       {"a": resolved.customer_aws_account_id}).scalar()
    db.close()
    assert count == 1
    assert len(_handles(resolved.customer_aws_account_id)) == 2


def test_relative_redirect_when_public_app_url_is_unset(client, cleanup, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_APP_URL", "")
    resolved = _resolved()
    cleanup.append(resolved.customer_aws_account_id)
    _use(FakeMetering(resolved=resolved))
    r = _register(client)
    # Resolved by the browser against the URL it POSTed to: app.goxlally.ai.
    assert r.headers["location"] == "/aws-marketplace/link"


def test_get_on_the_registration_url_lands_on_the_link_page(client):
    r = client.get(f"{BASE}/register")
    assert r.status_code == 303
    assert r.headers["location"] == "https://app.goxlally.ai/aws-marketplace/link"


# -- registration state -----------------------------------------------------------


def test_registration_state_reports_no_identifiers(client, cleanup):
    resolved = _resolved()
    cleanup.append(resolved.customer_aws_account_id)
    _use(FakeMetering(resolved=resolved))
    handle = _handle_from(_register(client))

    r = client.get(f"{BASE}/registration", headers={"Cookie": f"{COOKIE}={handle}"})
    assert r.json() == {"state": "pending"}
    assert resolved.customer_aws_account_id not in r.text

    assert client.get(f"{BASE}/registration").json() == {"state": "none"}
    assert client.get(f"{BASE}/registration",
                      headers={"Cookie": f"{COOKIE}=forged"}).json() == {"state": "none"}


def test_forget_registration_clears_the_cookie(client):
    r = client.delete(f"{BASE}/registration")
    assert r.status_code == 204
    assert r.headers["set-cookie"].startswith(f"{COOKIE}=")
    assert "Max-Age=0" in r.headers["set-cookie"]


# -- linking ----------------------------------------------------------------------


def _registered(client, cleanup, resolved: ResolvedCustomer | None = None) -> tuple[str, str]:
    resolved = resolved or _resolved()
    cleanup.append(resolved.customer_aws_account_id)
    _use(FakeMetering(resolved=resolved))
    return _handle_from(_register(client)), resolved.customer_aws_account_id


def test_link_requires_a_signed_in_founder(client, cleanup, monkeypatch):
    handle, account = _registered(client, cleanup)
    # Outside dev's no-token shortcut, which resolves to a fixture founder.
    from app.core.auth import factory
    original = settings.AUTH_PROVIDER
    monkeypatch.setattr(settings, "AUTH_PROVIDER", "supabase")
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", "test-jwt-secret")
    factory.get_auth_provider.cache_clear()
    try:
        r = client.post(f"{BASE}/link", json={"confirm": True},
                        headers={"Cookie": f"{COOKIE}={handle}"})
    finally:
        # Restore before the cache is rebuilt, so later tests get the right provider.
        monkeypatch.setattr(settings, "AUTH_PROVIDER", original)
        factory.get_auth_provider.cache_clear()
    assert r.status_code == 401
    assert _customer(account)["founder_id"] is None


def test_link_requires_explicit_confirmation(client, cleanup, make_founder):
    handle, account = _registered(client, cleanup)
    _, uid = make_founder()
    r = _link(client, uid, handle, confirm=False)
    assert r.status_code == 400
    assert _customer(account)["founder_id"] is None


def test_new_founder_links_and_gets_no_access_from_it(client, cleanup, make_founder):
    """A brand-new founder (just signed up, no profile): the licence becomes
    theirs, and nothing about their access changes -- linking is identity, not
    entitlement."""
    handle, account = _registered(client, cleanup)
    fid, uid = make_founder()

    r = _link(client, uid, handle)

    assert r.status_code == 200, r.text
    body = r.json()
    assert body == {"status": "linked", "newly_linked": True,
                    "aws_account_hint": f"••••{account[-4:]}",
                    "subscription_status": "pending_verification"}
    assert "Max-Age=0" in r.headers["set-cookie"]
    row = _customer(account)
    assert row["founder_id"] == fid and row["linked_at"] is not None
    assert _handles(account)[0]["consumed_at"] is not None

    db = SessionLocal()
    plan = db.execute(text("select plan_type from founders where founder_id=:f"),
                      {"f": fid}).scalar()
    db.close()
    assert plan == "free"


def test_existing_founder_with_razorpay_keeps_it_untouched(client, cleanup, make_founder):
    """Both billing relationships coexist: linking writes nothing to the
    founder's plan or to the Razorpay subscription ledger."""
    handle, account = _registered(client, cleanup)
    fid, uid = make_founder(plan_type="pro")
    db = SessionLocal()
    db.execute(text(
        "insert into subscriptions (founder_id, plan_type, status, billing_cycle, amount_inr, "
        "payment_gateway, gateway_subscription_id) "
        "values (:f, 'pro', 'active', 'monthly', 999, 'razorpay', :g)"),
        {"f": fid, "g": f"sub_{uuid4().hex[:14]}"})
    db.commit()
    before = db.execute(text("select * from subscriptions where founder_id=:f"),
                        {"f": fid}).mappings().all()
    db.close()

    assert _link(client, uid, handle).status_code == 200

    db = SessionLocal()
    after = db.execute(text("select * from subscriptions where founder_id=:f"),
                       {"f": fid}).mappings().all()
    plan = db.execute(text("select plan_type from founders where founder_id=:f"),
                      {"f": fid}).scalar()
    db.close()
    assert [dict(r) for r in after] == [dict(r) for r in before]
    assert plan == "pro"
    assert _customer(account)["founder_id"] == fid


def test_link_without_a_cookie_or_with_a_forged_one_is_not_found(client, make_founder):
    _, uid = make_founder()
    assert _link(client, uid, None).status_code == 404
    assert _link(client, uid, "forged-handle").status_code == 404


def test_retrying_a_completed_link_is_success_for_its_owner(client, cleanup, make_founder):
    handle, account = _registered(client, cleanup)
    _, uid = make_founder()
    assert _link(client, uid, handle).json()["newly_linked"] is True

    again = _link(client, uid, handle)
    assert again.status_code == 200
    assert again.json()["newly_linked"] is False


def test_a_used_handle_cannot_be_replayed_by_someone_else(client, cleanup, make_founder):
    handle, account = _registered(client, cleanup)
    owner_fid, owner = make_founder()
    _, other = make_founder()
    assert _link(client, owner, handle).status_code == 200

    r = _link(client, other, handle)
    assert r.status_code == 410
    assert _customer(account)["founder_id"] == owner_fid


def test_an_expired_handle_is_refused(client, cleanup, make_founder):
    handle, account = _registered(client, cleanup)
    _, uid = make_founder()
    db = SessionLocal()
    db.execute(text("update aws_marketplace_registration_handles "
                    "set expires_at = now() - interval '1 second' where handle_hash = :h"),
               {"h": hash_handle(handle)})
    db.commit()
    db.close()

    state = client.get(f"{BASE}/registration", headers={"Cookie": f"{COOKIE}={handle}"})
    assert state.json() == {"state": "expired"}
    assert _link(client, uid, handle).status_code == 410
    assert _customer(account)["founder_id"] is None


def test_a_licence_owned_by_another_founder_is_never_reassigned(client, cleanup, make_founder):
    """The buyer registers again from AWS (a fresh handle) and someone else is
    signed in in this browser: refused, the owner keeps it, and the handle is
    left unused so the owner can still confirm with it."""
    resolved = _resolved()
    first, account = _registered(client, cleanup, resolved)
    owner_fid, owner = make_founder()
    _, intruder = make_founder()
    assert _link(client, owner, first).status_code == 200

    _use(FakeMetering(resolved=resolved))
    second = _handle_from(_register(client))
    r = _link(client, intruder, second)

    assert r.status_code == 409
    assert r.json()["error"] == "MarketplaceAccountAlreadyLinkedError"
    assert _customer(account)["founder_id"] == owner_fid
    assert _handles(account)[1]["consumed_at"] is None
    assert _link(client, owner, second).json() == {
        "status": "linked", "newly_linked": False,
        "aws_account_hint": f"••••{account[-4:]}",
        "subscription_status": "pending_verification"}


def test_concurrent_claims_produce_exactly_one_owner(client, cleanup, make_founder):
    """Two founders, two handles for the same licence, overlapping in time.

    Deterministic rather than a thread race: transaction A takes the licence
    row the way an in-flight claim does and is held open while founder B's
    claim runs. B must wait for A, then see A's owner and be refused. Without
    the row lock B reads the licence as unowned, waits only at its UPDATE, and
    overwrites A's claim when A commits -- the bug this exists to catch.
    """
    resolved = _resolved()
    _, account = _registered(client, cleanup, resolved)
    _use(FakeMetering(resolved=resolved))
    h2 = _handle_from(_register(client))
    f1, _ = make_founder()
    f2, _ = make_founder()

    holder = SessionLocal()
    holder.execute(text("select 1 from aws_marketplace_customers "
                        "where customer_aws_account_id = :a for update"), {"a": account})

    result: dict[str, object] = {}

    def claim() -> None:
        db = SessionLocal()
        service = MarketplaceRegistrationService(
            db, FakeMetering(), product_code=PRODUCT, ttl=timedelta(minutes=60))
        try:
            result["value"] = service.link(f2, h2)
        except Exception as exc:  # noqa: BLE001
            result["value"] = exc
        finally:
            db.close()

    thread = threading.Thread(target=claim)
    thread.start()
    thread.join(timeout=0.5)
    assert thread.is_alive(), "B's claim must wait for A's lock on the licence"

    holder.execute(text("update aws_marketplace_customers set founder_id = :f, "
                        "linked_at = now() where customer_aws_account_id = :a"),
                   {"f": f1, "a": account})
    holder.commit()
    holder.close()
    thread.join(timeout=30)

    assert isinstance(result.get("value"), MarketplaceAccountAlreadyLinkedError)
    assert _customer(account)["founder_id"] == f1
    assert _handles(account)[1]["consumed_at"] is None


def test_a_failed_commit_leaves_nothing_half_done(client, cleanup, make_founder):
    handle, account = _registered(client, cleanup)
    fid, _ = make_founder()

    db = SessionLocal()
    service = MarketplaceRegistrationService(
        db, FakeMetering(), product_code=PRODUCT, ttl=timedelta(minutes=60))

    def boom():
        raise RuntimeError("database went away")

    db.commit = boom
    with pytest.raises(RuntimeError):
        service.link(fid, handle)
    db.close()

    assert _customer(account)["founder_id"] is None
    assert _handles(account)[0]["consumed_at"] is None


def test_an_unexpected_client_failure_fails_closed_without_leaking_the_token(client, caplog):
    """Anything ResolveCustomer's wrapper did not anticipate -- here an error
    whose message carries the token -- is the "unavailable" page, not a 500,
    and the token reaches no log line."""
    token = "secret-" + secrets.token_hex(12)

    class Exploding:
        calls = 0

        def resolve_customer(self, registration_token):
            raise RuntimeError(f"unexpected failure handling {registration_token}")

    _use(Exploding())
    logging.disable(logging.NOTSET)
    try:
        with caplog.at_level(logging.DEBUG):
            r = _register(client, token)
    finally:
        logging.disable(logging.CRITICAL)
    assert r.status_code == 303
    assert r.headers["location"].endswith("?outcome=unavailable")
    assert any("failed unexpectedly" in rec.getMessage() for rec in caplog.records)
    for rec in caplog.records:
        assert token not in rec.getMessage() and token not in str(rec.__dict__)
