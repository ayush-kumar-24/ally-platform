"""A team account held at Pro must also get Pro's credits.

`ensure_team_plan` writes `plan_type = 'pro'` straight onto the row. It is not
a purchase, so nothing ever started a credit period: no allowance, no renewal
date. The teammate had every Pro feature and no credits at all, and once the
one-time signup grant expired thirty days after signup, Talk to Ally answered
`402 Out of credits` -- and told them their free trial had ended, beside a
sidebar reading Ally Pro.

Payment, autopay and the admin panel all start a period when they grant a
plan. This was the fourth door and the last one open.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.credits import InMemoryCreditRepository, build_credit_service
from app.credits.expiry import CreditState
from app.plans.catalog import PLANS, PlanTier
from app.plans.team import TEAM_TIER, ensure_team_credits

TEAM = "info@goxl.in"
OUTSIDER = "someone@example.com"
NOW = datetime(2026, 10, 14, 9, 0, tzinfo=timezone.utc)
PRO_CREDITS = PLANS[PlanTier(TEAM_TIER)].monthly_credits


class FakeFounder:
    def __init__(self, email, founder_id=1):
        self.email = email
        self.plan_type = TEAM_TIER
        self.founder_id = founder_id


class FakeDB:
    def __init__(self):
        self.rollbacks = 0

    def rollback(self):
        self.rollbacks += 1


def svc(state=None):
    repo = InMemoryCreditRepository()
    repo.seed_user(1, state if state is not None else CreditState())
    return build_credit_service(repo, clock=lambda: NOW), repo


def test_a_team_account_with_no_period_is_given_one():
    """THE bug. Pro includes credits; holding the tier handed over none."""
    credits, repo = svc()

    assert ensure_team_credits(FakeDB(), FakeFounder(TEAM), credits=credits) is True

    state = repo._states[1]
    assert state.monthly == PRO_CREDITS
    assert state.monthly_allowance == PRO_CREDITS
    assert state.renewal_date is not None


def test_it_is_a_no_op_once_a_period_exists():
    """It runs on every request that loads the founder. Starting a period
    refills the bucket outright, so a second start would mean infinite credits
    at one refill per request -- the reason this is `ensure`, not `start`."""
    credits, repo = svc()
    ensure_team_credits(FakeDB(), FakeFounder(TEAM), credits=credits)
    repo._states[1] = repo._states[1].__class__(
        **{**repo._states[1].__dict__, "monthly": 3})

    for _ in range(5):
        ensure_team_credits(FakeDB(), FakeFounder(TEAM), credits=credits)

    assert repo._states[1].monthly == 3, "spent credits were refilled"


def test_a_spent_month_is_not_topped_back_up():
    """Zero with a period is a founder who used their month. Settlement renews
    them on the renewal date; this must not do it early."""
    credits, repo = svc(CreditState(monthly=0, bonus=0, monthly_allowance=PRO_CREDITS,
                                    expires_at=NOW + timedelta(days=10),
                                    renewal_date=NOW + timedelta(days=10)))

    ensure_team_credits(FakeDB(), FakeFounder(TEAM), credits=credits)

    assert repo._states[1].monthly == 0


def test_a_lapsed_period_is_left_to_settlement():
    """A renewal date in the past is still a period -- settle() renews it and
    writes the ledger row. Starting a new one here would skip that."""
    credits, repo = svc(CreditState(monthly=0, bonus=0, monthly_allowance=PRO_CREDITS,
                                    expires_at=NOW - timedelta(days=2),
                                    renewal_date=NOW - timedelta(days=2)))
    before = repo._states[1].renewal_date

    ensure_team_credits(FakeDB(), FakeFounder(TEAM), credits=credits)

    assert repo._states[1].renewal_date == before


def test_a_founder_outside_the_team_list_gets_nothing():
    """This grants Pro credits for free. It must reach the team list only."""
    credits, repo = svc()

    assert ensure_team_credits(FakeDB(), FakeFounder(OUTSIDER), credits=credits) is False
    assert repo._states[1].total == 0


def test_no_founder_at_all_is_not_an_error():
    credits, _ = svc()
    assert ensure_team_credits(FakeDB(), None, credits=credits) is False


def test_a_ledger_failure_never_raises_and_rolls_back():
    """It runs on the path that loads the founder for every request. A credit
    ledger that is down must cost a teammate nothing more than the access they
    already had -- never a 500 on every page."""
    class Boom:
        def ensure_plan_period(self, *_a, **_kw):
            raise RuntimeError("ledger down")

    db = FakeDB()
    assert ensure_team_credits(db, FakeFounder(TEAM), credits=Boom()) is False
    assert db.rollbacks == 1


def test_the_allowance_comes_from_the_catalog():
    """Not a literal here. TEAM_TIER is Pro, and Pro's credits are the
    catalog's to change."""
    assert PRO_CREDITS > 0
    credits, repo = svc()
    ensure_team_credits(FakeDB(), FakeFounder(TEAM), credits=credits)
    assert repo._states[1].monthly == PLANS[PlanTier.PRO].monthly_credits


# --- the message the founder actually read ----------------------------------


# BASIC is paid but does not include ally_chat at all -- it fails the feature
# gate first, which is a different (403) answer and not what this is about.
@pytest.mark.parametrize("tier", [PlanTier.PRO, PlanTier.STARTER])
def test_a_paying_founder_is_never_told_their_free_trial_ended(tier):
    """`credits_expires_at` is every founder's current period end, on any plan.
    Reading it as a trial told a live Pro subscriber their free trial ended on
    18 September, with the subscription on the billing page beside it."""
    from app.plans.errors import OutOfCreditsError
    from app.plans.service import EntitlementService
    from app.plans.usage import InMemoryUsageRepository

    credits, _ = svc()
    service = EntitlementService(InMemoryUsageRepository(), credit_service=credits,
                                 clock=lambda: NOW)

    with pytest.raises(OutOfCreditsError) as exc:
        service.check_chat_allowed(1, tier, trial_expires_at=NOW - timedelta(days=26))

    assert "trial" not in exc.value.message.lower()
    assert exc.value.expired_at is None


def test_a_free_founder_is_still_told_their_trial_ended():
    """The distinction is worth keeping: someone whose trial lapsed with credits
    unused, told only "out of credits", reasonably thinks something is broken."""
    from app.plans.errors import OutOfCreditsError
    from app.plans.service import EntitlementService
    from app.plans.usage import InMemoryUsageRepository

    credits, _ = svc()
    service = EntitlementService(InMemoryUsageRepository(), credit_service=credits,
                                 clock=lambda: NOW)

    with pytest.raises(OutOfCreditsError) as exc:
        service.check_chat_allowed(1, PlanTier.FREE,
                                   trial_expires_at=NOW - timedelta(days=26))

    assert "free trial ended" in exc.value.message.lower()
