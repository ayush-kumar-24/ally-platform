"""AWS Marketplace tables under RLS, as the runtime role `ally_app`, against the
real migration c2d8e4f1a937 (tests/day4_pg_harness.py).

  * registration and linking work as ally_app -- they take the system context
    themselves, because the rows they touch have no founder (yet);
  * a founder's own context reads their linked licence and nobody else's;
  * no founder context can read registration handles or claim an unowned
    licence directly: the handle, presented through the service, is the only
    way in.

Opt-in: ALLY_DAY4_PG_DSN must name a throwaway database (*test* / *scratch*).
"""

from __future__ import annotations

import os
import secrets
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from app.aws_marketplace.client import ResolvedCustomer
from app.aws_marketplace.service import MarketplaceRegistrationService
from app.db.session import set_founder_rls_context

DSN = os.environ.get("ALLY_DAY4_PG_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="ALLY_DAY4_PG_DSN not set (needs a throwaway Postgres)")

PRODUCT = "prod-ally-rls"


class FakeMetering:
    def __init__(self, resolved):
        self.resolved = resolved

    def resolve_customer(self, registration_token):
        return self.resolved


@pytest.fixture(scope="module")
def engine():
    from tests import day4_pg_harness as harness
    eng = harness.build(DSN)
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def AppSession(engine):
    eng = create_engine(DSN)

    @event.listens_for(eng, "connect")
    def _as_ally_app(dbapi_conn, _record):
        with dbapi_conn.cursor() as cur:
            cur.execute("SET ROLE ally_app")
        dbapi_conn.commit()

    yield sessionmaker(bind=eng)
    eng.dispose()


def _founder(engine) -> tuple[int, str]:
    uid = str(uuid4())
    with engine.begin() as c:
        c.execute(text("INSERT INTO auth.users (id, email) VALUES (:u, :e)"),
                  {"u": uid, "e": f"{uid[:8]}@rls.test"})
        fid = c.execute(text("INSERT INTO founders (user_id, full_name, email, plan_type) "
                             "VALUES (:u, 'RLS', :e, 'free') RETURNING founder_id"),
                        {"u": uid, "e": f"{uid[:8]}@rls.test"}).scalar_one()
    return fid, uid


def _service(db, resolved=None):
    return MarketplaceRegistrationService(db, FakeMetering(resolved), product_code=PRODUCT,
                                          ttl=timedelta(minutes=60))


def _resolved() -> ResolvedCustomer:
    account = "".join(secrets.choice("0123456789") for _ in range(12))
    return ResolvedCustomer(customer_aws_account_id=account, product_code=PRODUCT,
                            license_arn=f"arn:aws:license-manager::{account}:license:l-1")


def test_register_and_link_work_as_ally_app_and_stay_isolated(engine, AppSession):
    a_fid, a_uid = _founder(engine)
    b_fid, b_uid = _founder(engine)
    resolved = _resolved()

    db = AppSession()
    registration = _service(db, resolved).register("token-rls")
    db.close()

    # The founder request path: get_founder_record sets the founder context
    # first, then the service elevates for the claim itself.
    db = AppSession()
    set_founder_rls_context(db, a_uid)
    result = _service(db).link(a_fid, registration.handle)
    db.close()
    assert result.newly_linked is True

    def visible(uid: str, sql: str) -> int:
        s = AppSession()
        set_founder_rls_context(s, uid)
        try:
            return s.execute(text(sql)).scalar_one()
        finally:
            s.close()

    mine = ("SELECT count(*) FROM aws_marketplace_customers "
            f"WHERE customer_aws_account_id = '{resolved.customer_aws_account_id}'")
    assert visible(a_uid, mine) == 1
    assert visible(b_uid, mine) == 0
    assert visible(a_uid, "SELECT count(*) FROM aws_marketplace_registration_handles") == 0
    assert visible(b_uid, "SELECT count(*) FROM aws_marketplace_registration_handles") == 0


def test_a_founder_context_cannot_claim_an_unowned_licence_directly(engine, AppSession):
    _, uid = _founder(engine)
    b_fid, _ = _founder(engine)
    resolved = _resolved()
    db = AppSession()
    _service(db, resolved).register("token-rls-2")
    db.close()

    s = AppSession()
    set_founder_rls_context(s, uid)
    updated = s.execute(text(
        "UPDATE aws_marketplace_customers SET founder_id = :f, linked_at = now() "
        "WHERE customer_aws_account_id = :a"),
        {"f": b_fid, "a": resolved.customer_aws_account_id}).rowcount
    s.commit()
    s.close()
    assert updated == 0

    with engine.connect() as c:
        owner = c.execute(text("SELECT founder_id FROM aws_marketplace_customers "
                               "WHERE customer_aws_account_id = :a"),
                          {"a": resolved.customer_aws_account_id}).scalar_one()
    assert owner is None


def test_account_erasure_retains_the_licence_row_as_documented(engine, AppSession, tmp_path):
    """Pins the CURRENT retention behaviour (backend/docs/AWS_MARKETPLACE.md
    §4a), which awaits privacy/legal sign-off: erasure anonymises the founder
    and leaves the licence row exactly as it was, still pointing at the
    anonymised founder_id. If that decision changes, this test should change
    with it -- deliberately, not by accident."""
    from app.db.session import set_admin_rls_context
    from app.privacy.deletion_executor import AccountDeletionExecutor
    from tests.test_erasure_pg import FakeExternal, FakeStorage

    fid, uid = _founder(engine)
    resolved = _resolved()
    db = AppSession()
    registration = _service(db, resolved).register("token-erasure")
    db.close()
    db = AppSession()
    set_founder_rls_context(db, uid)
    _service(db).link(fid, registration.handle)
    db.close()

    with engine.connect() as c:
        before = dict(c.execute(text("SELECT * FROM aws_marketplace_customers WHERE "
                                     "founder_id = :f"), {"f": fid}).mappings().one())

    uploads = tmp_path / "uploads"
    (uploads / "avatars").mkdir(parents=True)
    (uploads / "vision").mkdir()
    job = AppSession()
    set_admin_rls_context(job)
    result = AccountDeletionExecutor(job, external=FakeExternal(), storage=FakeStorage(),
                                     uploads_root=uploads).run(fid)
    job.close()
    assert result.status == "executed"

    with engine.connect() as c:
        after = dict(c.execute(text("SELECT * FROM aws_marketplace_customers WHERE "
                                    "founder_id = :f"), {"f": fid}).mappings().one())
        founder = c.execute(text("SELECT email, user_id::text FROM founders WHERE "
                                 "founder_id = :f"), {"f": fid}).one()
        handles = c.execute(text("SELECT count(*) FROM aws_marketplace_registration_handles "
                                 "WHERE customer_id = :c"), {"c": before["customer_id"]}).scalar()
    assert after == before
    assert founder.email == f"deleted-founder-{fid}@erased.ally.local"
    assert founder.user_id != uid
    # The consumed handle (hash + timestamps, no founder column) is untouched by
    # erasure; it is swept a day after expiry by a later registration.
    assert handles == 1
    # No founder session can ever read the licence again: the erased founder's
    # user_id was replaced, so get_founder_id() matches nothing for the old one.
    s = AppSession()
    set_founder_rls_context(s, uid)
    assert s.execute(text("SELECT count(*) FROM aws_marketplace_customers")).scalar_one() == 0
    s.close()


def test_capacity_exemption_claim_and_release_work_as_ally_app(engine, AppSession):
    """The claim and its release run as the runtime role under the system RLS
    context, exactly like link(); a founder context cannot touch the column."""
    resolved = _resolved()
    db = AppSession()
    registration = _service(db, resolved).register("token-exemption")
    db.close()

    db = AppSession()
    service = _service(db)
    candidate = service.exemption_candidate(registration.handle)
    assert candidate is not None and candidate.license_arn == resolved.license_arn
    assert service.claim_capacity_exemption(registration.handle, candidate.customer_id)
    assert not service.claim_capacity_exemption(registration.handle, candidate.customer_id)
    assert service.exemption_candidate(registration.handle) is None
    service.release_capacity_exemption(candidate.customer_id)
    assert service.exemption_candidate(registration.handle) is not None
    db.close()

    _, uid = _founder(engine)
    s = AppSession()
    set_founder_rls_context(s, uid)
    updated = s.execute(text(
        "UPDATE aws_marketplace_customers SET capacity_exemption_claimed_at = now() "
        "WHERE customer_id = :c"), {"c": candidate.customer_id}).rowcount
    s.commit()
    s.close()
    assert updated == 0
