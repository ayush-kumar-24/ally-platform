"""Granting a plan must start a credit PERIOD, not drop a one-off lump.

Settlement only ever renews the monthly bucket once `credits_renewal_date` has
passed. Nothing in the app wrote one -- not signup (migration 7c4f0f1a9d2e sets
credits_balance, monthly_credits and credits_expires_at, and stops there), not
`grant_plan`, not the admin panel, not the subscription grant. So every
founder's monthly credits expired thirty days after signup and never returned.

Live on 2026-10-13: a founder on Ally Pro -- a plan that includes 240 credits a
month -- hit `402 Out of credits` on Talk to Ally, told their free trial had
ended, with an active subscription on the billing page beside it.

`start_period` existed in credits/expiry.py the whole time and was called from
nowhere. These tests are what stop it going back to being dead code.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.credits.expiry import CreditState, settle
from app.credits.models import CreditOperation
from app.credits.repository import InMemoryCreditRepository
from app.credits.service import CreditService
from app.plans.catalog import PLANS, PlanTier

NOW = datetime(2026, 10, 13, 12, 0, tzinfo=timezone.utc)

# Read from the catalog, not pinned as a literal. It was 240 when these tests
# were written and is 260 since the ceiling moved to weekly -- a hardcoded copy
# means every future resize shows up here as a failure in credit PERIODS, which
# is not what this file is about. The number that matters to these tests is
# "whatever the plan includes"; test_plans.py is where the figure itself is
# pinned.
PRO_CREDITS = PLANS[PlanTier.PRO].monthly_credits


@pytest.fixture
def service():
    repo = InMemoryCreditRepository()
    repo.seed_user(7, CreditState(monthly=0, bonus=0))
    return CreditService(repo, clock=lambda: NOW), repo


def test_granting_a_plan_sets_a_renewal_date(service):
    """THE bug. Without this the bucket expires once and is gone for good --
    no amount of paying brings it back."""
    svc, repo = service
    svc.start_plan_period(7, PRO_CREDITS)

    state = repo._states[7]
    assert state.renewal_date is not None, "no renewal date -- credits can never return"
    assert state.monthly_allowance == PRO_CREDITS
    assert state.monthly == PRO_CREDITS


def test_the_credits_are_available_immediately(service):
    """Paid today, usable today -- not at the next cycle boundary."""
    svc, repo = service
    balance = svc.start_plan_period(7, PRO_CREDITS)

    assert balance.balance == PRO_CREDITS


def test_they_actually_renew_a_month_later(service):
    """The whole point. Settle a month on and the allowance comes back, which
    is exactly what did not happen for anyone before this."""
    svc, repo = service
    svc.start_plan_period(7, PRO_CREDITS)

    spent = repo._states[7].__class__(**{**repo._states[7].__dict__, "monthly": 0})
    settled, steps = settle(spent, NOW + timedelta(days=32))

    assert settled.monthly == PRO_CREDITS
    assert any(s.type == "renew" for s in steps)


def test_the_grant_is_recorded_in_the_ledger(service):
    """Credits appearing with no row behind them is unauditable -- the balance
    history must stay one chain."""
    svc, repo = service
    svc.start_plan_period(7, PRO_CREDITS)

    rows, _ = repo.list_transactions(7)
    assert [r.type for r in rows] == [CreditOperation.RENEW]
    assert rows[0].amount == PRO_CREDITS
    assert rows[0].balance_after == PRO_CREDITS


def test_the_free_tier_is_left_alone(service):
    """Free is a one-time signup grant by design (catalog: monthly_credits 0).
    Starting a period for it would zero credits the founder still has."""
    svc, repo = service
    repo.seed_user(7, CreditState(monthly=0, bonus=900))

    assert svc.start_plan_period(7, 0) is None
    assert repo._states[7].bonus == 900
    assert repo.list_transactions(7)[0] == []


def test_an_expired_allowance_is_settled_before_the_new_one_starts(service):
    """An upgrade must not quietly overwrite a lapsed balance: the ledger is a
    chain where each row's balance_before is the previous row's balance_after,
    and skipping the expiry would break it."""
    svc, repo = service
    repo.seed_user(7, CreditState(monthly=50, bonus=0,
                                  expires_at=NOW - timedelta(days=1),
                                  monthly_allowance=50))
    svc.start_plan_period(7, PRO_CREDITS)

    rows, _ = repo.list_transactions(7)
    types = [r.type for r in reversed(rows)]
    assert CreditOperation.EXPIRE in types
    assert repo._states[7].total == PRO_CREDITS


def test_bonus_credits_are_not_touched(service):
    """Top-ups are a separate bucket and a separate purchase. A plan grant
    replacing them would be taking something the founder paid for."""
    svc, repo = service
    repo.seed_user(7, CreditState(monthly=0, bonus=120))
    svc.start_plan_period(7, PRO_CREDITS)

    assert repo._states[7].bonus == 120
    assert repo._states[7].total == PRO_CREDITS + 120


# --- every door a plan can come through --------------------------------------
#
# Three of them, and before this only one granted credits at all -- the
# subscription path, and only as a one-off ADD. A founder put on Pro by the
# admin panel got the gates and no credits whatsoever, which is the likeliest
# way the 2026-10-13 account reached that state.
#
# The payment and autopay doors are proven in test_payments_service.py and
# test_autopay_trial.py, whose credit doubles now raise on `adjust` -- so a
# grant made the old way fails there rather than passing quietly. These cover
# the admin panel, which granted nothing at all.


def _panel(plan="free", balance=0):
    """The admin panel over a real in-memory credit repository, so what these
    assert is the ledger the panel actually writes."""
    from itertools import count

    from app.admin.panel_audit import AuditRecorder, InMemoryPanelAuditRepository
    from app.admin.panel_service import AdminPanelService
    from app.admin.rbac import PanelRole
    from app.admin.users_models import ConsentStatus, UserStatus, UserSummary
    from app.admin.users_repository import InMemoryAdminUserRepository
    from app.credits import build_credit_service

    summary = UserSummary(
        founder_id=7, full_name="Founder", email="f@example.com", phone="9990000007",
        business_name="Biz", status=UserStatus.ACTIVE, plan_type=plan,
        credits_balance=balance, diagnosis_completed=False,
        consent_status=ConsentStatus.GRANTED, created_at=NOW, last_active_at=NOW)

    repo = InMemoryAdminUserRepository([summary])
    credit_repo = InMemoryCreditRepository({7: balance})
    credits = build_credit_service(credit_repo, clock=lambda: NOW)
    c = count(1)
    audit = AuditRecorder(InMemoryPanelAuditRepository(), clock=lambda: NOW,
                          id_factory=lambda: f"e-{next(c)}")

    class _Super:
        role = PanelRole.SUPER_ADMIN
        admin_id = 99
        email = "a@goxl.in"

    panel = AdminPanelService(repo, credits=credits, audit=audit, clock=lambda: NOW)
    return panel, _Super(), credit_repo


def test_set_plan_grants_the_credits_the_plan_includes():
    """A founder put on Pro by the panel had the Pro gates and nothing in the
    bucket -- the plan row was the only thing written."""
    panel, super_admin, credit_repo = _panel()

    panel.set_plan(super_admin, 7, "pro", reason="upgrade")

    state = credit_repo._states[7]
    assert state.monthly == PRO_CREDITS
    assert state.monthly_allowance == PRO_CREDITS
    assert state.renewal_date is not None


def test_the_subscription_editor_grants_them_too():
    """Same founder, same outcome, different screen."""
    panel, super_admin, credit_repo = _panel()

    panel.update_subscription(super_admin, 7, plan="pro")

    assert credit_repo._states[7].monthly == PRO_CREDITS
    assert credit_repo._states[7].renewal_date is not None


def test_an_explicit_admin_figure_is_not_topped_up_by_the_plan():
    """An admin who names a number in the same call did the arithmetic on
    purpose. Adding Pro's own grant on top would grant more than was asked for and
    leave the audit log disagreeing with the balance."""
    panel, super_admin, credit_repo = _panel()

    result = panel.update_subscription(super_admin, 7, plan="pro", monthly_credits=200)

    assert result["changes"]["monthly_credits"]["balance_after"] == 200
    assert credit_repo._states[7].total == 200


def test_a_free_tier_downgrade_leaves_the_balance_alone():
    """Free includes no monthly credits, and a plan change is not a reason to
    take away what someone already has."""
    panel, super_admin, credit_repo = _panel(plan="pro", balance=90)

    panel.set_plan(super_admin, 7, "free", reason="downgrade")

    assert credit_repo._states[7].total == 90


def test_a_credit_failure_does_not_undo_the_plan_change():
    """The plan is written and audited before credits are attempted. A ledger
    hiccup must leave the founder on the plan they were moved to, short of
    credits someone can top up -- not off it with no record of why."""
    panel, super_admin, _ = _panel()

    def boom(*_a, **_kw):
        raise RuntimeError("ledger down")

    panel.credits.start_plan_period = boom

    after = panel.set_plan(super_admin, 7, "pro", reason="upgrade")

    assert after.plan_type == "pro"


# --- the one-off backfill ----------------------------------------------------
#
# The code fix only covers grants made from here on. Every founder whose plan
# was granted before it deployed still has no period, and nothing re-grants a
# plan somebody already holds -- so without this run their credits never return.


def test_the_backfill_targets_paid_tiers_from_the_catalog():
    """Not a hardcoded list. A tier added to the catalog is included without
    anyone remembering to edit the script."""
    from scripts.backfill_credit_periods import _paid_tiers

    paid = _paid_tiers()
    assert paid[PlanTier.PRO.value] == PLANS[PlanTier.PRO].monthly_credits
    assert PlanTier.FREE.value not in paid, "free is a one-time signup grant"
    assert all(c > 0 for c in paid.values())


def test_the_backfill_only_claims_founders_with_no_renewal_date():
    """Zero with a period is a founder who spent their month -- settlement owns
    them. Topping that up would hand out a second month early."""
    from scripts.backfill_credit_periods import _CANDIDATES

    assert "credits_renewal_date IS NULL" in _CANDIDATES
    assert "plan_type = ANY(:paid)" in _CANDIDATES


def test_the_backfill_writes_through_the_same_primitive_as_the_app():
    """Not its own UPDATE: a hand-written statement drifts, and then a founder's
    credits depend on whether the script or the app touched them last. Going
    through the service also puts a chained `renew` row in the ledger."""
    from app.core.paths import BACKEND_DIR

    source = (BACKEND_DIR / "scripts/backfill_credit_periods.py").read_text()
    assert "credits.ensure_plan_period(" in source
    assert "update founders" not in source.lower()


def test_the_backfill_sets_an_admin_rls_context():
    """Production connects as ally_app with founder isolation enforced. Without
    this the script reports zero founders against a full database and looks
    like it succeeded."""
    from app.core.paths import BACKEND_DIR

    source = (BACKEND_DIR / "scripts/backfill_credit_periods.py").read_text()
    assert source.count("set_admin_rls_context(db)") >= 3


def test_the_backfill_is_a_dry_run_unless_told_otherwise():
    from scripts.backfill_credit_periods import main
    import inspect

    from app.core.paths import BACKEND_DIR
    source = (BACKEND_DIR / "scripts/backfill_credit_periods.py").read_text()
    assert '"--confirm-writes", action="store_true"' in source
    assert "if not args.confirm_writes:" in source
    assert callable(main) and inspect.signature(main).parameters == {}
