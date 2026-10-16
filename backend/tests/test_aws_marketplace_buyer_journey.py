"""The two things that can stop an AWS Marketplace buyer from finishing.

PART 1 -- ROOT CAUSES, as the code behaves TODAY. These pass now and are the
evidence behind backend/docs/AWS_MARKETPLACE.md §7:

  * A first-time identity signing in while direct-signup capacity is 0 is
    waitlisted with no founder row, so linking a resolved registration fails
    with FounderNotFoundError -- after the buyer has already paid AWS.
  * The launch gate is not enforced by the API: with launch_state armed, the
    registration POST and the registration-state read both still work. It is
    the SPA's holding screen (frontend/src/components/LaunchGate.jsx) that
    blocks /aws-marketplace/link and /guided/login.

PART 2 -- THE PROPOSED CAPACITY EXEMPTION, NOT YET APPROVED OR BUILT. Every
test is xfail(strict=True): it documents the contract of the proposed
POST /api/v1/aws-marketplace/session and fails until it exists. When the
implementation lands, remove the marker -- strict mode turns any test that
starts passing early into a failure, so none can be forgotten.

Real database (backend-tests CI job), Supabase-style tokens from conftest's
`supabase_client`, AWS faked.
"""

from __future__ import annotations

import secrets
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.aws_marketplace.client import ResolvedCustomer, get_metering_client
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app

BASE = "/api/v1/aws-marketplace"
PRODUCT = "prod-ally-journey"
COOKIE = settings.AWS_MARKETPLACE_COOKIE_NAME


class FakeMetering:
    def __init__(self, resolved):
        self.resolved = resolved

    def resolve_customer(self, registration_token):
        return self.resolved


def _resolved() -> ResolvedCustomer:
    account = "".join(secrets.choice("0123456789") for _ in range(12))
    return ResolvedCustomer(customer_aws_account_id=account, product_code=PRODUCT,
                            license_arn=f"arn:aws:license-manager::{account}:license:l-j")


@pytest.fixture
def world(supabase_client, monkeypatch):
    """Capacity at 0, the integration configured, and cleanup of everything a
    test creates: identities, founders, waitlist rows, licences."""
    client, make_token = supabase_client
    monkeypatch.setattr(settings, "AWS_MARKETPLACE_PRODUCT_CODE", PRODUCT)
    monkeypatch.setattr(settings, "PUBLIC_APP_URL", "https://app.goxlally.ai")

    db = SessionLocal()
    original_capacity = db.execute(text("select remaining from direct_signup_capacity")).scalar()
    db.execute(text("update direct_signup_capacity set remaining = 0"))
    db.commit()
    db.close()

    made = {"uids": [], "emails": [], "accounts": []}

    def identity() -> tuple[str, str, dict]:
        uid = str(uuid4())
        email = f"mp-journey+{uid[:8]}@verify.test"
        s = SessionLocal()
        s.execute(text("insert into auth.users (id,instance_id,aud,role,email) values "
                       "(:i,'00000000-0000-0000-0000-000000000000','authenticated',"
                       "'authenticated',:e)"), {"i": uid, "e": email})
        s.commit()
        s.close()
        made["uids"].append(uid)
        made["emails"].append(email)
        return uid, email, {"Authorization": f"Bearer {make_token(sub=uid, email=email)}"}

    def registration(resolved: ResolvedCustomer | None = None) -> tuple[str, str]:
        resolved = resolved or _resolved()
        made["accounts"].append(resolved.customer_aws_account_id)
        app.dependency_overrides[get_metering_client] = lambda: FakeMetering(resolved)
        r = client.post(f"{BASE}/register", data={"x-amzn-marketplace-token": "tok-journey"},
                        follow_redirects=False)
        assert r.status_code == 303 and r.headers["set-cookie"].startswith(f"{COOKIE}=")
        return r.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1], \
            resolved.customer_aws_account_id

    yield {"client": client, "identity": identity, "registration": registration}

    app.dependency_overrides.pop(get_metering_client, None)
    s = SessionLocal()
    for account in made["accounts"]:
        s.execute(text("delete from aws_marketplace_customers where customer_aws_account_id=:a"),
                  {"a": account})
    for uid in made["uids"]:
        s.execute(text("delete from founders where user_id = :u"), {"u": uid})
        s.execute(text("delete from auth.users where id = :u"), {"u": uid})
    for email in made["emails"]:
        s.execute(text("delete from waitlist_registrations where lower(email) = lower(:e)"),
                  {"e": email})
    s.execute(text("update direct_signup_capacity set remaining = :r"), {"r": original_capacity})
    s.commit()
    s.close()


def _founder_count(uid: str) -> int:
    s = SessionLocal()
    n = s.execute(text("select count(*) from founders where user_id = :u"), {"u": uid}).scalar()
    s.close()
    return n


def _capacity() -> int:
    s = SessionLocal()
    n = s.execute(text("select remaining from direct_signup_capacity")).scalar()
    s.close()
    return n


def _owner(account: str):
    s = SessionLocal()
    v = s.execute(text("select founder_id from aws_marketplace_customers "
                       "where customer_aws_account_id = :a"), {"a": account}).scalar()
    s.close()
    return v


# =============================================================================
# PART 1 -- root causes, today's behaviour (these PASS)
# =============================================================================


def test_root_cause_first_time_buyer_is_waitlisted_and_cannot_link(world):
    client = world["client"]
    handle, account = world["registration"]()
    uid, _, upstream = world["identity"]()

    session = client.post("/api/v1/auth/session", headers=upstream)

    assert session.status_code == 200
    assert session.json()["waitlisted"] is True
    assert session.json()["provisioned"] is False
    assert _founder_count(uid) == 0

    # The waitlisted identity still receives Ally tokens -- but there is no
    # founder behind them, so the link the buyer came to make is impossible.
    token = session.json()["access_token"]
    link = client.post(f"{BASE}/link", json={"confirm": True},
                       headers={"Authorization": f"Bearer {token}",
                                "Cookie": f"{COOKIE}={handle}"})
    assert link.status_code == 404
    assert link.json()["error"] == "FounderNotFoundError"
    assert _owner(account) is None


def test_root_cause_launch_gate_is_not_enforced_by_the_api(world):
    """Armed gate: the API still registers and reports state. The holding
    screen is purely the SPA's -- so it is a UX/product control, not a
    security boundary, and exempting a route from it changes no access."""
    client = world["client"]
    s = SessionLocal()
    before = s.execute(text("select state from launch_state where id = 1")).scalar()
    s.execute(text("update launch_state set state = 'armed' where id = 1"))
    s.commit()
    try:
        status = client.get("/api/v1/launch/status").json()
        assert status["is_open"] is False
        handle, _ = world["registration"]()
        state = client.get(f"{BASE}/registration", headers={"Cookie": f"{COOKIE}={handle}"})
        assert state.json() == {"state": "pending"}
    finally:
        s.execute(text("update launch_state set state = :s where id = 1"), {"s": before})
        s.commit()
        s.close()


def test_root_cause_registration_cookie_never_reaches_auth_session():
    """Why a capacity exemption cannot simply be added to /auth/session: the
    handle cookie is scoped to /api/v1/aws-marketplace, so the browser never
    sends it there. The proposed endpoint lives under that path instead."""
    from app.api.v1.aws_marketplace.router import COOKIE_PATH
    assert COOKIE_PATH == "/api/v1/aws-marketplace"
    assert not "/api/v1/auth/session".startswith(COOKIE_PATH)


# =============================================================================
# PART 2 -- proposed POST /api/v1/aws-marketplace/session (xfail until approved)
# =============================================================================

PENDING = pytest.mark.xfail(
    strict=True,
    reason="proposed capacity exemption for verified Marketplace registrations -- "
           "awaiting approval (backend/docs/AWS_MARKETPLACE.md §7b)")


@pytest.fixture
def exemption_on(monkeypatch):
    monkeypatch.setattr(settings, "AWS_MARKETPLACE_CAPACITY_EXEMPTION", True, raising=False)


def _mp_session(client, upstream: dict, handle: str | None):
    headers = dict(upstream)
    if handle is not None:
        headers["Cookie"] = f"{COOKIE}={handle}"
    return client.post(f"{BASE}/session", headers=headers)


@PENDING
def test_verified_registration_provisions_a_first_time_buyer_at_capacity_zero(world, exemption_on):
    client = world["client"]
    handle, account = world["registration"]()
    uid, _, upstream = world["identity"]()

    r = _mp_session(client, upstream, handle)

    assert r.status_code == 200
    body = r.json()
    assert body["provisioned"] is True and body["waitlisted"] is False
    assert _founder_count(uid) == 1
    assert _capacity() == 0                 # the public pool is not spent
    assert _owner(account) is None          # provisioning is not linking

    s = SessionLocal()
    plan = s.execute(text("select plan_type from founders where user_id=:u"), {"u": uid}).scalar()
    s.close()
    assert plan == "free"                   # no paid access from this path

    # ...and the explicit, confirmed link then works with the new session.
    link = client.post(f"{BASE}/link", json={"confirm": True},
                       headers={"Authorization": f"Bearer {body['access_token']}",
                                "Cookie": f"{COOKIE}={handle}"})
    assert link.status_code == 200


@PENDING
@pytest.mark.parametrize("handle_kind", ["absent", "forged", "expired", "consumed"])
def test_without_a_valid_pending_handle_it_behaves_exactly_like_auth_session(
        world, exemption_on, handle_kind):
    client = world["client"]
    handle, _ = world["registration"]()
    if handle_kind in ("expired", "consumed"):
        column = "expires_at" if handle_kind == "expired" else "consumed_at"
        value = "now() - interval '1 second'" if handle_kind == "expired" else "now()"
        s = SessionLocal()
        from app.aws_marketplace.service import hash_handle
        s.execute(text(f"update aws_marketplace_registration_handles set {column} = {value} "
                       "where handle_hash = :h"), {"h": hash_handle(handle)})
        s.commit()
        s.close()
    sent = {"absent": None, "forged": "forged-handle"}.get(handle_kind, handle)
    uid, _, upstream = world["identity"]()

    r = _mp_session(client, upstream, sent)

    assert r.status_code == 200
    assert r.json()["waitlisted"] is True and r.json()["provisioned"] is False
    assert _founder_count(uid) == 0


@PENDING
def test_the_exemption_is_spent_once_per_licence(world, exemption_on):
    """One subscription must not mint unlimited free accounts: a second
    registration of the same licence, presented by a different new identity,
    is not exempt."""
    client = world["client"]
    resolved = _resolved()
    first, _ = world["registration"](resolved)
    second, _ = world["registration"](resolved)
    _, _, upstream_a = world["identity"]()
    uid_b, _, upstream_b = world["identity"]()

    assert _mp_session(client, upstream_a, first).json()["provisioned"] is True
    r = _mp_session(client, upstream_b, second)
    assert r.json()["waitlisted"] is True
    assert _founder_count(uid_b) == 0


@PENDING
def test_a_licence_already_owned_grants_no_exemption(world, exemption_on):
    client = world["client"]
    resolved = _resolved()
    first, account = world["registration"](resolved)
    _, _, upstream_owner = world["identity"]()
    owner = _mp_session(client, upstream_owner, first).json()
    client.post(f"{BASE}/link", json={"confirm": True},
                headers={"Authorization": f"Bearer {owner['access_token']}",
                         "Cookie": f"{COOKIE}={first}"})
    assert _owner(account) is not None

    again, _ = world["registration"](resolved)
    uid, _, upstream = world["identity"]()
    r = _mp_session(client, upstream, again)
    assert r.json()["waitlisted"] is True
    assert _founder_count(uid) == 0


@PENDING
def test_an_existing_founder_is_signed_in_unchanged(world, exemption_on):
    client = world["client"]
    s = SessionLocal()
    s.execute(text("update direct_signup_capacity set remaining = 1"))
    s.commit()
    s.close()
    uid, _, upstream = world["identity"]()
    assert client.post("/api/v1/auth/session", headers=upstream).json()["provisioned"] is True
    handle, _ = world["registration"]()

    r = _mp_session(client, upstream, handle)

    assert r.status_code == 200
    assert r.json()["provisioned"] is False and r.json()["waitlisted"] is False
    assert _founder_count(uid) == 1


@PENDING
def test_an_erased_identity_is_still_refused(world, exemption_on):
    from app.lifecycle.erased_identities import record
    client = world["client"]
    handle, _ = world["registration"]()
    uid, _, upstream = world["identity"]()
    s = SessionLocal()
    record(s, uid)
    s.commit()
    s.close()
    try:
        r = _mp_session(client, upstream, handle)
        assert r.status_code == 403
        assert r.json()["error"] == "AccountErasedError"
        assert _founder_count(uid) == 0
    finally:
        from app.lifecycle.erased_identities import identity_hash
        s = SessionLocal()
        s.execute(text("delete from erased_identities where identity_hash = :h"),
                  {"h": identity_hash(uid)})
        s.commit()
        s.close()


@PENDING
def test_switched_off_by_default(world, monkeypatch):
    """The exemption ships behind AWS_MARKETPLACE_CAPACITY_EXEMPTION (default
    False): deploying the code changes nothing until someone turns it on, and
    turning it off is the rollback."""
    monkeypatch.setattr(settings, "AWS_MARKETPLACE_CAPACITY_EXEMPTION", False, raising=False)
    client = world["client"]
    handle, _ = world["registration"]()
    uid, _, upstream = world["identity"]()
    r = _mp_session(client, upstream, handle)
    assert r.status_code == 200
    assert r.json()["waitlisted"] is True
    assert _founder_count(uid) == 0


@PENDING
def test_the_endpoint_is_rate_limited_like_sign_in(world, exemption_on):
    client = world["client"]
    _, _, upstream = world["identity"]()
    codes = [_mp_session(client, upstream, None).status_code for _ in range(21)]
    assert codes[:20].count(429) == 0
    assert codes[20] == 429


@PENDING
def test_a_bad_upstream_token_is_refused_before_anything_else(world, exemption_on):
    client = world["client"]
    handle, _ = world["registration"]()
    r = _mp_session(client, {"Authorization": "Bearer not-a-jwt"}, handle)
    assert r.status_code == 401
