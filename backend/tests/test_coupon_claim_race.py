"""A capped coupon must not be over-redeemed by concurrent checkouts.

THE RACE THIS FILE PINS

Both coupon caps -- max_per_founder and max_redemptions -- were enforced by
counting redemption rows and then inserting one (CouponService._validated ->
CouponRepository.reserve). Under PostgreSQL's default READ COMMITTED each
transaction sees the state before the other's insert, so two checkouts
submitted together both read "one slot left" and both take it. A single-use
code is used twice by opening two tabs; a "first 100" code reaches 101 the same
way. Real money, and no tooling needed to exploit it.

Real database and real threads, for the same reason test_diagnosis_start_race
uses them: a lock only means anything against genuinely concurrent
transactions. A fake repository would serialise the calls itself and pass
whether or not the fix existed.
"""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.coupons.repository import CouponRepository
from app.coupons.service import CouponService
from app.db.session import SessionLocal
from app.plans.catalog import PlanTier

NOW = datetime.now(timezone.utc)
TIER = PlanTier.STARTER


@pytest.fixture
def world():
    """One capped coupon and two founders, torn down in reverse-FK order."""
    db = SessionLocal()
    tag = uuid4().hex[:8]
    code = f"RACE{tag}".upper()
    founders = []
    for n in (1, 2):
        uid = uuid4()
        db.execute(text(
            "insert into auth.users (id,instance_id,aud,role,email) values "
            "(:i,'00000000-0000-0000-0000-000000000000','authenticated','authenticated',:e)"
            " on conflict do nothing"), {"i": uid, "e": f"coupon-race-{tag}-{n}@verify.test"})
        fid = db.execute(text(
            "insert into founders (user_id, full_name, email) values (:u,'Race',:e)"
            " returning founder_id"),
            {"u": uid, "e": f"coupon-race-{tag}-{n}@verify.test"}).scalar_one()
        founders.append(fid)
    coupon_id = db.execute(text("""
        insert into coupons (code, description, discount_type, discount_value,
                             max_redemptions, max_per_founder, valid_from,
                             valid_until, is_active)
        values (:c, 'race test', 'percent', 50, 1, 1, :from, :until, true)
        returning coupon_id"""),
        {"c": code, "from": NOW - timedelta(days=1), "until": NOW + timedelta(days=30)},
    ).scalar_one()
    db.commit()
    try:
        yield {"code": code, "coupon_id": coupon_id, "founders": founders}
    finally:
        db.execute(text("delete from coupon_redemptions where coupon_id = :c"),
                   {"c": coupon_id})
        db.execute(text("delete from payments where founder_id = any(:f)"),
                   {"f": founders})
        db.execute(text("delete from coupons where coupon_id = :c"), {"c": coupon_id})
        db.execute(text("delete from founders where founder_id = any(:f)"), {"f": founders})
        db.commit()
        db.close()


def _claim(args):
    """One checkout, in its own session/connection -- sharing one across threads
    would not exercise transaction-level locking at all.

    The optional barrier is what makes the race DETERMINISTIC. Without it the
    threads drift: each one opens a connection and inserts a payment row first,
    and that setup is slow enough that one transaction routinely finishes
    before the other reaches the claim. Measured here -- the two-founder case
    passed even with the lock removed, which would have made it a test that
    proves nothing. Releasing both threads at the same instant, after their
    setup and immediately before the claim, is what puts them in the critical
    section together.
    """
    code, founder_id, barrier = args
    db = SessionLocal()
    try:
        payment_id = db.execute(text("""
            insert into payments (founder_id, plan_tier, amount_inr, status, payment_gateway)
            values (:f, :t, 499, 'pending', 'razorpay') returning payment_id"""),
            {"f": founder_id, "t": TIER.value}).scalar_one()
        service = CouponService(CouponRepository(db))
        if barrier is not None:
            barrier.wait(timeout=10)       # both threads enter the claim together
        service.reserve(code=code, tier=TIER, founder_id=founder_id,
                        payment_id=payment_id)
        db.commit()
        return "claimed"
    except Exception as exc:                       # noqa: BLE001 -- one caller is meant to lose
        db.rollback()
        return exc
    finally:
        db.close()


def _live_redemptions(coupon_id: int) -> int:
    db = SessionLocal()
    try:
        return db.execute(
            text("select count(*) from coupon_redemptions where coupon_id = :c "
                 "and status in ('pending','confirmed')"), {"c": coupon_id}).scalar()
    finally:
        db.close()


def test_two_founders_racing_cannot_both_take_the_last_slot(world):
    """max_redemptions = 1, two different founders, submitted together.

    This is the global cap. Before the lock both counted zero and both
    inserted, so a code meant for one person was honoured for two.
    """
    code, coupon_id = world["code"], world["coupon_id"]
    gate = threading.Barrier(2)
    pairs = [(code, world["founders"][0], gate), (code, world["founders"][1], gate)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_claim, pairs))

    claimed = [r for r in results if r == "claimed"]
    assert len(claimed) == 1, f"exactly one claim may succeed, got: {results}"
    assert _live_redemptions(coupon_id) == 1, (
        "the cap must hold in the TABLE, not merely in the responses -- a second "
        "row is the over-redemption, whatever the API told the caller"
    )


def test_one_founder_racing_themselves_cannot_use_a_single_use_code_twice(world):
    """max_per_founder = 1, the same founder in two tabs.

    The per-founder cap, which is the easier of the two to hit by accident and
    the one a founder can trigger without any tooling.
    """
    code, coupon_id = world["code"], world["coupon_id"]
    me = world["founders"][0]
    gate = threading.Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_claim, [(code, me, gate), (code, me, gate)]))

    claimed = [r for r in results if r == "claimed"]
    assert len(claimed) == 1, f"the same founder must not claim twice, got: {results}"
    assert _live_redemptions(coupon_id) == 1


def test_a_sequential_claim_still_works(world):
    """The lock must not break the ordinary path it protects -- a first claim
    on an unused code has to succeed, or the fix is just an outage."""
    assert _claim((world["code"], world["founders"][0], None)) == "claimed"
    assert _live_redemptions(world["coupon_id"]) == 1


def test_an_unknown_code_still_raises_not_found(world):
    """The lock needs a coupon id, so reserve() now looks the code up before
    locking. A bad code must still fail as a bad code, not as something about
    locking."""
    from app.coupons.errors import CouponNotFoundError
    result = _claim(("NOSUCHCODE", world["founders"][0], None))
    assert isinstance(result, CouponNotFoundError)
