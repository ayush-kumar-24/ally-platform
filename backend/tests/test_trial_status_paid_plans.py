"""A paying founder is never on a trial, whatever the credit date says.

`founders.credits_expires_at` is NOT a trial field. It is the monthly credit
period end, stamped `add_month(now)` every time credits are granted
(credits/expiry.py), so every founder carries one -- subscribers included.
Read as a trial expiry it reports that a paying founder's trial ended the
moment their credit month lapsed, and AllyChat renders that verbatim:

    Free trial ended - upgrade to keep chatting

Seen live on 2026-10-13 by a founder whose own billing page read "Ally Pro,
your subscription is active", with 8,000 tokens a day untouched. Telling a
paying customer to upgrade is the worst direction for a billing display to be
wrong in, which is what makes this worth a file of its own.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.api.v1.plans.router import _trial_status
from app.plans.catalog import PlanTier, get_plan

PAID = [t for t in PlanTier if get_plan(t).is_paid]
EXPIRED = datetime.now(timezone.utc) - timedelta(days=30)
FUTURE = datetime.now(timezone.utc) + timedelta(days=5)


def test_the_catalog_still_has_a_free_tier_and_paid_ones():
    """The parametrised tests below are vacuous if this ever stops holding."""
    assert PAID, "no paid plans -- the rest of this file proves nothing"
    assert not get_plan(PlanTier.FREE).is_paid


@pytest.mark.parametrize("tier", PAID)
@pytest.mark.parametrize("when", [EXPIRED, FUTURE])
def test_a_paid_plan_reports_no_trial_at_all(tier, when):
    assert _trial_status(when, tier.value) is None


@pytest.mark.parametrize("tier", PAID)
def test_a_paid_plan_is_never_told_its_trial_expired(tier):
    """The exact failure: has_expired True under an active subscription is
    what puts "upgrade to keep chatting" in front of someone already paying."""
    status = _trial_status(EXPIRED, tier.value)
    assert status is None or status.get("has_expired") is not True


def test_the_free_tier_still_reports_its_expiry():
    """Unchanged on purpose: for a free founder the credit period genuinely IS
    the end of their allowance, so that reading stays. Only paid was wrong."""
    status = _trial_status(EXPIRED, PlanTier.FREE.value)
    assert status is not None and status["has_expired"] is True


def test_the_free_tier_still_reports_days_remaining():
    status = _trial_status(FUTURE, PlanTier.FREE.value)
    assert status is not None
    assert status["has_expired"] is False
    assert status["days_remaining"] >= 1


def test_an_unstamped_founder_has_no_trial_on_any_tier():
    for tier in PlanTier:
        assert _trial_status(None, tier.value) is None


def test_an_unknown_tier_does_not_crash_the_billing_page():
    """get_plan falls back rather than raising; a bad plan_type row must not
    take down /plans/me, which every page reads."""
    assert _trial_status(EXPIRED, "nonsense-tier") is not None


def test_the_endpoint_passes_the_tier_through():
    """The scoping is useless if the handler still calls it with the date
    alone -- which is how it shipped."""
    from app.core.paths import BACKEND_DIR

    source = (BACKEND_DIR / "app" / "api" / "v1" / "plans" / "router.py").read_text(
        encoding="utf-8")
    assert '"trial": _trial_status(trial_expires_at, tier)' in source
