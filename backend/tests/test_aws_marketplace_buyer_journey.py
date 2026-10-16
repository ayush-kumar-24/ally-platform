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

PART 2 -- THE CAPACITY EXEMPTION, POST /api/v1/aws-marketplace/session. A
first-time buyer whose licence AWS confirms as a PAID, ACTIVE, PROVISIONED
agreement may create an account past capacity 0 -- once per licence, as an
ordinary Free founder, with nothing linked. Every other case is exactly
/auth/session. (These began as strict-xfail specifications in ce406bd.) The
AWS verification itself is unit-tested against botocore's real
marketplace-agreement model in test_aws_marketplace_entitlement.py; here a
fake verifier stands in for it.

PART 1's first test still holds after PART 2: /auth/session itself is
unchanged, so a first-time identity there is still waitlisted.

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
        _delete_founder(s, uid)
        s.execute(text("delete from auth.users where id = :u"), {"u": uid})
    for email in made["emails"]:
        s.execute(text("delete from waitlist_registrations where lower(email) = lower(:e)"),
                  {"e": email})
    s.execute(text("update direct_signup_capacity set remaining = :r"), {"r": original_capacity})
    s.commit()
    s.close()


def _delete_founder(s, uid: str) -> None:
    """Real provisioning writes consent, credit and settings rows for a new
    founder. Delete whatever references it -- found from the catalog rather
    than listed, so a table added to signup later cannot break this cleanup."""
    fid = s.execute(text("select founder_id from founders where user_id = :u"),
                    {"u": uid}).scalar()
    if fid is None:
        return
    refs = s.execute(text("""
        select c.conrelid::regclass::text, a.attname
        from pg_constraint c
        join pg_attribute a on a.attrelid = c.conrelid and a.attnum = c.conkey[1]
        where c.contype = 'f' and c.confrelid = 'public.founders'::regclass""")).all()
    for _ in range(3):  # a child of a child: repeat until nothing is left
        for table, column in refs:
            s.execute(text(f"delete from {table} where {column} = :f"), {"f": fid})
    s.execute(text("delete from founders where founder_id = :f"), {"f": fid})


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
# PART 2 -- POST /api/v1/aws-marketplace/session
# =============================================================================

from app.aws_marketplace import entitlement as ent  # noqa: E402
from app.aws_marketplace.entitlement import EntitlementVerdict, get_entitlement_verifier  # noqa: E402
from app.aws_marketplace.service import MarketplaceRegistrationService, hash_handle  # noqa: E402


class FakeVerifier:
    def __init__(self, reason: str = ent.ELIGIBLE):
        self.reason = reason
        self.calls: list[tuple[str, str]] = []

    def verify(self, customer_aws_account_id, license_arn):
        self.calls.append((customer_aws_account_id, license_arn))
        return EntitlementVerdict(self.reason, "agmt-test")


@pytest.fixture
def verifier(monkeypatch):
    """Exemption switched on, and AWS's answer under the test's control."""
    monkeypatch.setattr(settings, "AWS_MARKETPLACE_CAPACITY_EXEMPTION", True)
    fake = FakeVerifier()
    app.dependency_overrides[get_entitlement_verifier] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_entitlement_verifier, None)


def _mp_session(client, upstream: dict, handle: str | None):
    headers = dict(upstream)
    if handle is not None:
        headers["Cookie"] = f"{COOKIE}={handle}"
    return client.post(f"{BASE}/session", headers=headers)


def _claimed(account: str):
    s = SessionLocal()
    v = s.execute(text("select capacity_exemption_claimed_at from aws_marketplace_customers "
                       "where customer_aws_account_id = :a"), {"a": account}).scalar()
    s.close()
    return v


def test_a_verified_paid_buyer_is_provisioned_at_capacity_zero(world, verifier):
    client = world["client"]
    handle, account = world["registration"]()
    uid, _, upstream = world["identity"]()

    r = _mp_session(client, upstream, handle)

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["provisioned"] is True and body["waitlisted"] is False
    assert len(verifier.calls) == 1 and verifier.calls[0][0] == account
    assert _founder_count(uid) == 1
    assert _capacity() == 0                 # the public pool is not spent
    assert _claimed(account) is not None    # the licence's one exemption is
    assert _owner(account) is None          # provisioning is not linking

    # Exactly what any direct sign-up gets -- Free, the one-time signup grant,
    # expiring in 30 days -- and nothing paid.
    s = SessionLocal()
    row = s.execute(text(
        "select plan_type, credits_balance, credits_expires_at - created_at as ttl "
        "from founders where user_id = :u"), {"u": uid}).mappings().one()
    s.close()
    from app.plans.catalog import PLANS, PlanTier
    assert row["plan_type"] == "free"
    assert row["credits_balance"] == PLANS[PlanTier.FREE].signup_credits
    assert 29 <= row["ttl"].days <= 30

    link = client.post(f"{BASE}/link", json={"confirm": True},
                       headers={"Authorization": f"Bearer {body['access_token']}",
                                "Cookie": f"{COOKIE}={handle}"})
    assert link.status_code == 200
    assert link.json()["subscription_status"] == "pending_verification"


@pytest.mark.parametrize("reason", [
    ent.FREE_TRIAL, ent.NO_POSITIVE_CHARGE, ent.NOT_PROVISIONED, ent.NO_AGREEMENT,
    ent.AMBIGUOUS, ent.ACCOUNT_MISMATCH, ent.UNAVAILABLE,
])
def test_anything_short_of_a_verified_paid_agreement_is_waitlisted(world, verifier, reason):
    """Free trials and $0 offers do not qualify; neither does any AWS answer
    that is not a clear yes. Nothing is spent."""
    verifier.reason = reason
    client = world["client"]
    handle, account = world["registration"]()
    uid, _, upstream = world["identity"]()

    r = _mp_session(client, upstream, handle)

    assert r.status_code == 200
    assert r.json()["waitlisted"] is True and r.json()["provisioned"] is False
    assert _founder_count(uid) == 0
    assert _claimed(account) is None


@pytest.mark.parametrize("handle_kind", ["absent", "forged", "expired", "consumed"])
def test_without_a_valid_pending_handle_it_behaves_exactly_like_auth_session(
        world, verifier, handle_kind):
    client = world["client"]
    handle, account = world["registration"]()
    if handle_kind in ("expired", "consumed"):
        column = "expires_at" if handle_kind == "expired" else "consumed_at"
        value = "now() - interval '1 second'" if handle_kind == "expired" else "now()"
        s = SessionLocal()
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
    assert verifier.calls == []             # AWS is not even asked
    assert _claimed(account) is None


def test_the_exemption_is_spent_once_per_licence(world, verifier):
    """One subscription must not mint a second account: another registration
    of the same licence, presented by a different new identity, is waitlisted."""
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


def test_a_licence_already_owned_grants_no_exemption(world, verifier):
    client = world["client"]
    resolved = _resolved()
    first, account = world["registration"](resolved)
    _, _, upstream_owner = world["identity"]()
    owner = _mp_session(client, upstream_owner, first).json()
    client.post(f"{BASE}/link", json={"confirm": True},
                headers={"Authorization": f"Bearer {owner['access_token']}",
                         "Cookie": f"{COOKIE}={first}"})
    assert _owner(account) is not None
    verifier.calls.clear()

    again, _ = world["registration"](resolved)
    uid, _, upstream = world["identity"]()
    r = _mp_session(client, upstream, again)
    assert r.json()["waitlisted"] is True
    assert _founder_count(uid) == 0
    assert verifier.calls == []


def test_an_existing_founder_signs_in_unchanged_and_spends_nothing(world, verifier):
    client = world["client"]
    s = SessionLocal()
    s.execute(text("update direct_signup_capacity set remaining = 1"))
    s.commit()
    s.close()
    uid, _, upstream = world["identity"]()
    assert client.post("/api/v1/auth/session", headers=upstream).json()["provisioned"] is True
    handle, account = world["registration"]()

    r = _mp_session(client, upstream, handle)

    assert r.status_code == 200
    assert r.json()["provisioned"] is False and r.json()["waitlisted"] is False
    assert _founder_count(uid) == 1
    assert verifier.calls == [] and _claimed(account) is None


def test_an_erased_identity_is_refused_and_spends_nothing(world, verifier):
    from app.lifecycle.erased_identities import identity_hash, record
    client = world["client"]
    handle, account = world["registration"]()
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
        assert verifier.calls == [] and _claimed(account) is None
    finally:
        s = SessionLocal()
        s.execute(text("delete from erased_identities where identity_hash = :h"),
                  {"h": identity_hash(uid)})
        s.commit()
        s.close()


def test_switched_off_by_default(world):
    """Default config: the endpoint is /auth/session and AWS is never asked."""
    assert settings.AWS_MARKETPLACE_CAPACITY_EXEMPTION is False
    fake = FakeVerifier()
    app.dependency_overrides[get_entitlement_verifier] = lambda: fake
    try:
        client = world["client"]
        handle, account = world["registration"]()
        uid, _, upstream = world["identity"]()
        r = _mp_session(client, upstream, handle)
    finally:
        app.dependency_overrides.pop(get_entitlement_verifier, None)
    assert r.status_code == 200
    assert r.json()["waitlisted"] is True
    assert _founder_count(uid) == 0
    assert fake.calls == [] and _claimed(account) is None


def test_auth_session_ignores_marketplace_state_entirely(world, verifier):
    """Ordinary sign-in is untouched: even handed a valid handle and with the
    exemption on, /auth/session still waitlists at capacity 0."""
    client = world["client"]
    handle, account = world["registration"]()
    uid, _, upstream = world["identity"]()
    r = client.post("/api/v1/auth/session",
                    headers={**upstream, "Cookie": f"{COOKIE}={handle}"})
    assert r.json()["waitlisted"] is True
    assert _founder_count(uid) == 0
    assert verifier.calls == [] and _claimed(account) is None


def test_a_founder_not_created_releases_the_exemption(world, verifier, monkeypatch):
    """If provisioning creates nothing (here: forced), the licence keeps its
    exemption for the buyer's next attempt."""
    from app.api.v1.auth import routes
    monkeypatch.setattr(routes, "ensure_founder_or_waitlist",
                        lambda identity, db, ip_address="0.0.0.0", **kw: (None, False, False))
    client = world["client"]
    handle, account = world["registration"]()
    _, _, upstream = world["identity"]()

    r = _mp_session(client, upstream, handle)

    assert r.status_code == 200 and r.json()["provisioned"] is False
    assert _claimed(account) is None


def test_a_crash_after_claiming_releases_the_exemption(world, verifier, monkeypatch):
    from app.api.v1.auth import routes

    def boom(*args, **kwargs):
        raise RuntimeError("provisioning exploded")

    monkeypatch.setattr(routes, "ensure_founder_or_waitlist", boom)
    client = world["client"]
    handle, account = world["registration"]()
    _, _, upstream = world["identity"]()

    with pytest.raises(RuntimeError):
        _mp_session(client, upstream, handle)
    assert _claimed(account) is None


def test_the_claim_is_atomic_against_a_concurrent_claim(world):
    """Deterministic, as for link(): another transaction holds the licence row
    mid-claim; this claim must wait for it, then see the exemption spent. A
    claim that read without the lock would also mark it and both buyers would
    get an account."""
    import threading
    from datetime import timedelta

    handle, account = world["registration"]()
    s = SessionLocal()
    customer_id = s.execute(text("select customer_id from aws_marketplace_customers "
                                 "where customer_aws_account_id = :a"), {"a": account}).scalar()
    s.close()

    holder = SessionLocal()
    holder.execute(text("select 1 from aws_marketplace_customers where customer_id = :c "
                        "for update"), {"c": customer_id})
    result: dict = {}

    def claim():
        db = SessionLocal()
        service = MarketplaceRegistrationService(db, FakeMetering(None), product_code=PRODUCT,
                                                 ttl=timedelta(minutes=60))
        try:
            result["claimed"] = service.claim_capacity_exemption(handle, customer_id)
        finally:
            db.close()

    thread = threading.Thread(target=claim)
    thread.start()
    thread.join(timeout=0.5)
    assert thread.is_alive(), "the claim must wait for the licence row lock"
    holder.execute(text("update aws_marketplace_customers set "
                        "capacity_exemption_claimed_at = now() where customer_id = :c"),
                   {"c": customer_id})
    holder.commit()
    holder.close()
    thread.join(timeout=30)
    assert result.get("claimed") is False


def test_the_endpoint_is_rate_limited_like_sign_in(world, verifier):
    client = world["client"]
    _, _, upstream = world["identity"]()
    codes = [_mp_session(client, upstream, None).status_code for _ in range(21)]
    assert codes[:20].count(429) == 0
    assert codes[20] == 429


def test_a_bad_upstream_token_is_refused_before_anything_else(world, verifier):
    client = world["client"]
    handle, account = world["registration"]()
    r = _mp_session(client, {"Authorization": "Bearer not-a-jwt"}, handle)
    assert r.status_code == 401
    assert verifier.calls == [] and _claimed(account) is None


# -- regressions from the pre-merge review -------------------------------------


def test_a_committed_account_keeps_the_exemption_spent_when_read_back_fails(world, verifier,
                                                                            monkeypatch):
    """The exact sequence the review reproduced against ed644d2.

    Provisioning commits buyer A's founder row, then the read-back of that row
    fails. ensure_founder_or_waitlist's catch-all reports "waitlisted", so the
    session step says nothing was provisioned. The route used to believe it and
    release the licence's exemption -- and buyer B, presenting the same cookie,
    got a second account past capacity. The exemption must stay spent, and B
    must not get an account through this licence."""
    import app.services.provisioning as prov
    client = world["client"]
    handle, account = world["registration"]()
    uid_a, _, upstream_a = world["identity"]()

    def read_back_fails(db, founder_id):
        raise RuntimeError("transient failure reading back the founder just committed")

    with monkeypatch.context() as m:
        m.setattr(prov.founder_repository, "get", read_back_fails)
        a = _mp_session(client, upstream_a, handle)

    assert a.status_code == 200
    assert a.json()["provisioned"] is False          # what the session step reported...
    assert _founder_count(uid_a) == 1                # ...though A's account was committed
    assert _claimed(account) is not None             # so the exemption stays spent

    uid_b, _, upstream_b = world["identity"]()
    b = _mp_session(client, upstream_b, handle)
    assert b.status_code == 200
    assert b.json()["provisioned"] is False and b.json()["waitlisted"] is True
    assert _founder_count(uid_b) == 0


def test_a_crash_after_the_account_commit_keeps_the_exemption_spent(world, verifier,
                                                                    monkeypatch):
    """Same guarantee when the failure is an exception after provisioning
    committed (here: issuing the token pair), not a misreported result."""
    from app.api.v1.auth import routes
    client = world["client"]
    handle, account = world["registration"]()
    uid, _, upstream = world["identity"]()

    def token_failure(*args, **kwargs):
        raise RuntimeError("token issuing failed after the founder was committed")

    monkeypatch.setattr(routes, "_token_pair", token_failure)
    with pytest.raises(RuntimeError):
        _mp_session(client, upstream, handle)
    assert _founder_count(uid) == 1
    assert _claimed(account) is not None


def test_a_raising_verifier_fails_closed(world, verifier):
    class Exploding:
        def verify(self, *args):
            raise RuntimeError("verifier bug")

    app.dependency_overrides[get_entitlement_verifier] = lambda: Exploding()
    client = world["client"]
    handle, account = world["registration"]()
    uid, _, upstream = world["identity"]()
    r = _mp_session(client, upstream, handle)
    assert r.status_code == 200 and r.json()["waitlisted"] is True
    assert _founder_count(uid) == 0 and _claimed(account) is None


def test_the_request_session_is_idle_while_aws_is_asked(world, verifier):
    """The founder lookup and everything else before the AWS call run on the
    system session; the request session must not sit in an open transaction
    holding a pooled connection for the length of the Agreement API calls."""
    from app.db.session import SessionLocal as _SessionLocal
    from app.db.session import get_db

    seen: dict = {}

    def recording_get_db():
        db = _SessionLocal()
        seen["request_db"] = db
        try:
            yield db
        finally:
            db.close()

    class Inspecting(FakeVerifier):
        def verify(self, account, license_arn):
            seen["in_transaction_during_verify"] = seen["request_db"].in_transaction()
            return super().verify(account, license_arn)

    app.dependency_overrides[get_db] = recording_get_db
    app.dependency_overrides[get_entitlement_verifier] = lambda: Inspecting()
    try:
        client = world["client"]
        handle, _ = world["registration"]()
        _, _, upstream = world["identity"]()
        r = _mp_session(client, upstream, handle)
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert r.status_code == 200 and r.json()["provisioned"] is True
    assert seen["in_transaction_during_verify"] is False


def test_a_database_error_finding_the_candidate_means_no_exemption():
    """Unit: exemption_candidate() fails closed like claim() -- None, not a 500."""
    from datetime import timedelta
    from sqlalchemy.exc import OperationalError

    class BrokenSession:
        info: dict = {}

        def in_transaction(self):
            return False

        def execute(self, *args, **kwargs):
            raise OperationalError("select ...", {}, Exception("connection lost"))

        def rollback(self):
            pass

    service = MarketplaceRegistrationService(BrokenSession(), FakeMetering(None),
                                             product_code=PRODUCT, ttl=timedelta(minutes=60))
    assert service.exemption_candidate("any-handle") is None
    assert service.founder_exists("00000000-0000-0000-0000-000000000000") is None
