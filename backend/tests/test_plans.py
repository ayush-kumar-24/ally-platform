"""Plan catalog, entitlement gates, weekly token meter and call allowances."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import pytest

from app.credits import InMemoryCreditRepository, build_credit_service
from app.credits.expiry import CreditState
from app.plans import (

    CALL_PRICE_INR,
    WeeklyTokenLimitError,
    Feature,
    FeatureNotInPlanError,
    InMemoryUsageRepository,
    NoFreeCallsRemainingError,
    OutOfCreditsError,
    PlanTier,
    all_plans,
    build_entitlement_service,
    credits_for_tokens,
    get_plan,
    next_daily_reset,
    next_weekly_reset,
    period_month,
    usage_day,
    usage_week_days,
    usage_week_start,
)

# Several tests below describe the Free tier as it stands DURING THE TESTING
# PHASE, when it carries almost the whole product. At public launch Free is
# emptied (settings.PUBLIC_LAUNCH -- see app/plans/catalog.py) and those
# assertions stop being true by design, not by regression.
#
# They are skipped rather than deleted: the testing-phase shape is the live
# configuration today, and it is worth pinning while it is. Delete them the day
# PUBLIC_LAUNCH becomes the permanent default.
from app.core.config import settings as _settings

testing_phase_only = pytest.mark.skipif(
    _settings.PUBLIC_LAUNCH,
    reason="describes the Free tier before public launch; Free is empty once PUBLIC_LAUNCH is on",
)


T0 = datetime(2026, 8, 2, 12, 0, tzinfo=timezone.utc)
UID = 1


def svc(tier=PlanTier.FREE, balance=1000, now=T0):
    usage = InMemoryUsageRepository()
    credits = build_credit_service(
        InMemoryCreditRepository({UID: CreditState(bonus=balance)}), clock=lambda: now)
    return build_entitlement_service(usage, credit_service=credits, clock=lambda: now), usage


# ── catalog ─────────────────────────────────────────────────────────────────


def test_four_tiers_in_price_order():
    plans = all_plans()
    assert [p.tier for p in plans] == [PlanTier.FREE, PlanTier.BASIC,
                                       PlanTier.STARTER, PlanTier.PRO]
    assert [p.price_inr for p in plans] == [0, 199, 499, 999]


def test_struck_through_price_is_only_ever_a_real_saving():
    """`mrp_inr` renders as a strikethrough next to what we charge. A value
    equal to or below `price_inr` would put a crossed-out number on the pricing
    page that saves the founder nothing -- a false claim, not a formatting bug."""
    for plan in all_plans():
        if plan.mrp_inr:
            assert plan.mrp_inr > plan.price_inr, plan.name
            assert plan.has_offer, plan.name
        else:
            assert not plan.has_offer, plan.name
    assert [(p.mrp_inr, p.price_inr) for p in all_plans() if p.has_offer] == [
        (300, 199), (600, 499), (1_200, 999)]


def test_starter_is_the_only_one_time_purchase():
    """Starter is one diagnosis paid for once; Plus and Pro renew monthly. A
    one-time plan carrying monthly credits would be a renewing grant with no
    renewing payment behind it, so the two facts must agree."""
    assert [p.tier for p in all_plans() if p.one_time] == [PlanTier.BASIC]
    for plan in all_plans():
        if plan.one_time:
            assert plan.is_paid, plan.name
            assert plan.monthly_credits == 0, plan.name


def test_paid_credit_ladder_ascends():
    """Paying more must grant more, or the pricing page contradicts itself."""
    _, _, plus, pro = all_plans()
    assert plus.monthly_credits == 110
    assert pro.monthly_credits == 260
    assert plus.monthly_credits < pro.monthly_credits


def test_free_is_currently_a_testing_allowance_and_outgrants_paid_tiers():
    """Free grants 1,431 credits -- roughly 8x Pro -- because it is sized for the
    closed testing phase, not for a public free tier.

    This is deliberate and it is also a landmine. It inverts the ladder the test
    above protects: a pricing page rendered from this catalog today would show
    the free plan giving eight times what Pro does. That is harmless while the
    only users are invited testers and nobody can see a pricing page, and it is
    indefensible the moment either stops being true.

    Asserted rather than merely commented so that shrinking Free back to a real
    free tier breaks this test and forces the ladder invariant to be restored,
    instead of the inversion quietly surviving into launch.
    """
    free, _, starter, pro = all_plans()
    assert free.signup_credits == 1_431 and free.monthly_credits == 0
    assert free.signup_credits > pro.monthly_credits > starter.monthly_credits


def test_weekly_limits():
    free, basic, starter, pro = all_plans()
    # Basic has no chat, so it has no chat budget. Zero rather than a small
    # number on purpose: a non-zero ceiling here would read as an allowance the
    # founder could spend, and there is no metered surface for them to spend it on.
    assert (basic.weekly_token_limit, basic.planning_weekly_token_limit) == (0, 0)
    # Free sits at 56,000 (the old 8,000/day x 7) for the testing phase --
    # deliberately above Starter, which is why this is not asserted as an
    # ascending ladder. At launch it is zero; see test_free_tier_at_launch.
    assert (free.weekly_token_limit, starter.weekly_token_limit, pro.weekly_token_limit) \
        == (56_000, 25_000, 60_000)
    # Planning meters separately, and only Free is sized for it so far.
    assert free.planning_weekly_token_limit == 53_900
    assert starter.planning_weekly_token_limit == 0


def test_metered_day_boundary_is_local_midnight_not_utc():
    """The allowance rolls over at midnight where the founder actually is.

    Keyed on UTC, an IST founder's day ended at 05:30 local -- so someone who
    ran out at 9pm was told to wait for "midnight" and found nothing there for
    another five and a half hours. These four moments straddle 18:30 UTC, which
    is 00:00 IST.
    """
    just_before = datetime(2026, 8, 25, 18, 25, tzinfo=timezone.utc)   # 23:55 IST
    just_after = datetime(2026, 8, 25, 18, 35, tzinfo=timezone.utc)    # 00:05 IST

    assert usage_day(just_before) == date(2026, 8, 25)
    assert usage_day(just_after) == date(2026, 8, 26)

    # 20:00 UTC is 01:30 IST -- already tomorrow locally, still today in UTC.
    # This is the case the UTC key got wrong every single night.
    assert usage_day(datetime(2026, 8, 25, 20, 0, tzinfo=timezone.utc)) == date(2026, 8, 26)

    # And the founder is told the local midnight, expressed absolutely.
    assert next_daily_reset(just_before) == datetime(2026, 8, 25, 18, 30, tzinfo=timezone.utc)
    assert next_daily_reset(just_after) == datetime(2026, 8, 26, 18, 30, tzinfo=timezone.utc)


def test_unused_tokens_do_not_carry_over():
    """A new day starts at the full limit, not at limit + whatever was spared.

    The allowance is a ceiling per day, not a balance that accrues -- which
    holds because tomorrow reads a key with no row behind it, so there is
    nothing to add yesterday's remainder to.
    """
    usage = InMemoryUsageRepository()
    day_one, day_two = date(2026, 8, 25), date(2026, 8, 26)
    limit = get_plan(PlanTier.FREE).weekly_token_limit

    usage.add_tokens(4242, day_one, 6_000, at=datetime(2026, 8, 25, 6, tzinfo=timezone.utc))
    assert usage.get_daily(4242, day_one).remaining(limit) == limit - 6_000

    # 2,000 went unspent yesterday and must not appear as head-room today.
    assert usage.get_daily(4242, day_two).tokens_used == 0
    assert usage.get_daily(4242, day_two).remaining(limit) == limit


def test_monthly_credits_are_reachable_under_the_weekly_ceiling():
    """The whole point of the 'smaller tank' decision: nothing strands.

    `reachable_monthly_tokens` is the FIVE-reset figure, because a calendar
    month can hold five Mondays. Sizing credits against the four-reset figure
    would leave a founder in a five-Monday month with a meter that still has
    head-room and a credit balance that refuses them -- a 402 on an allowance
    they paid for, which is the one direction this must never miss in.
    """
    from app.plans import TOKENS_PER_CREDIT
    for plan in all_plans():
        if plan.monthly_credits:
            granted_tokens = plan.monthly_credits * TOKENS_PER_CREDIT
            assert granted_tokens <= plan.reachable_monthly_tokens, plan.name


def test_free_call_allowances():
    free, basic, starter, pro = all_plans()
    # Nobody gets an included call. Booking is open to every tier and every call
    # is paid at CALL_PRICE_INR -- "free to book, priced per call", not an
    # allowance that differs by plan.
    assert (free.free_calls_per_month, basic.free_calls_per_month,
            starter.free_calls_per_month, pro.free_calls_per_month) == (0, 0, 0, 0)


def test_unknown_tier_falls_back_to_free():
    """Fails closed -- a typo must not hand someone Pro."""
    assert get_plan("enterprise").tier is PlanTier.FREE
    assert get_plan(None).tier is PlanTier.FREE
    assert get_plan("").tier is PlanTier.FREE


@pytest.mark.parametrize("tokens,expected", [(0, 0), (1, 1), (999, 1), (1000, 1),
                                             (1001, 2), (5500, 6)])
def test_credits_round_up(tokens, expected):
    """Rounding down would make many small requests free."""
    assert credits_for_tokens(tokens) == expected


# ── feature gates ───────────────────────────────────────────────────────────


@testing_phase_only
def test_every_tier_gets_the_assessment_and_what_comes_out_of_it():
    s, _ = svc()
    for tier in PlanTier:
        # Founder DNA and Business DNA are absent on purpose: they are sections
        # of the report the diagnosis writes, not features a plan can withhold.
        for feature in (Feature.DIAGNOSIS, Feature.VOICE_DIAGNOSIS,
                        Feature.REPORTS, Feature.CALL_BOOKING):
            assert s.has_feature(tier, feature), (tier, feature)


def test_basic_buys_the_diagnosis_and_its_report_and_nothing_else():
    """Rs 199 is exactly one thing: run the adaptive diagnosis, read the Clarity
    Report. No workspace to act in, no Ally answering, nothing Ally initiates.
    Asserted per feature rather than by counting so that adding anything to
    _BASE has to be a deliberate decision about this tier, not a side effect."""
    s, _ = svc()
    for feature in (Feature.ALLY_CHAT, Feature.VOICE_CHAT, Feature.NEXT_STEPS,
                    Feature.GOALS, Feature.PLAN_YOUR_DAY, Feature.VISION,
                    Feature.RECOMMENDATIONS, Feature.KNOWLEDGE_CHAT,
                    Feature.EMAIL_NOTIFICATIONS, Feature.PRIORITY_CALL,
                    Feature.KNOW_MY_ENERGY):
        assert not s.has_feature(PlanTier.BASIC, feature), feature


def test_starter_buys_the_conversation_but_not_ally_initiating():
    """Rs 499 is where Ally answers; Rs 999 is where Ally starts things. Vision,
    recommendations, the knowledge base, mail and call priority all sit on the
    far side of that line -- this is the distinction the two paid tiers sell."""
    s, _ = svc()
    assert s.has_feature(PlanTier.STARTER, Feature.ALLY_CHAT)
    assert s.has_feature(PlanTier.STARTER, Feature.NEXT_STEPS)
    assert s.has_feature(PlanTier.STARTER, Feature.PLAN_YOUR_DAY)
    for feature in (Feature.VISION, Feature.RECOMMENDATIONS, Feature.KNOWLEDGE_CHAT,
                    Feature.EMAIL_NOTIFICATIONS, Feature.PRIORITY_CALL):
        assert not s.has_feature(PlanTier.STARTER, feature), feature
        assert s.has_feature(PlanTier.PRO, feature), feature


def test_free_never_out_grants_paid_on_the_scarce_perk():
    """Free deliberately out-grants Rs 499 on features that cost us only tokens
    (see the catalog comment). PRIORITY_CALL is the one it must never take:
    a place in the call queue ahead of founders who paid for it is taken FROM
    someone, which no amount of testing-phase generosity justifies.

    EMAIL_NOTIFICATIONS used to be held to the same line and no longer is. It
    is not scarce in that sense -- it costs us a send, not another founder's
    slot -- and the team tests on Free accounts, so withholding it meant
    nobody building the reminder path ever saw one arrive. It leaves with the
    rest of _FREE_TESTING at PUBLIC_LAUNCH."""
    s, _ = svc()
    assert not s.has_feature(PlanTier.FREE, Feature.PRIORITY_CALL)
    assert s.has_feature(PlanTier.FREE, Feature.EMAIL_NOTIFICATIONS)


def test_voice_in_chat_is_paid_only():
    s, _ = svc()
    assert not s.has_feature(PlanTier.FREE, Feature.VOICE_CHAT)
    assert s.has_feature(PlanTier.STARTER, Feature.VOICE_CHAT)
    assert s.has_feature(PlanTier.PRO, Feature.VOICE_CHAT)


@testing_phase_only
def test_plan_your_day_is_included_free_during_the_testing_phase():
    """Normally a paid feature. Free carries it for the closed test because the
    tier grants a planning token budget (7,700/day), and a budget without the
    feature that spends it is a tester hitting 403 on their first planning action.

    Asserted rather than commented so moving it back to _PAID -- which must happen
    when Free is resized for launch -- breaks this test instead of silently
    changing what testers can do.
    """
    s, _ = svc()
    assert s.has_feature(PlanTier.FREE, Feature.PLAN_YOUR_DAY)
    assert s.has_feature(PlanTier.STARTER, Feature.PLAN_YOUR_DAY)


def test_voice_chat_is_still_paid_only():
    """The paid/free split still exists -- Plan Your Day is the one exception."""
    s, _ = svc()
    assert not s.has_feature(PlanTier.FREE, Feature.VOICE_CHAT)
    assert s.has_feature(PlanTier.STARTER, Feature.VOICE_CHAT)


def test_know_my_energy_is_pro_only():
    s, _ = svc()
    assert not s.has_feature(PlanTier.FREE, Feature.KNOW_MY_ENERGY)
    assert not s.has_feature(PlanTier.STARTER, Feature.KNOW_MY_ENERGY)
    assert s.has_feature(PlanTier.PRO, Feature.KNOW_MY_ENERGY)


def test_require_feature_names_the_upgrade():
    s, _ = svc()
    # Voice chat, not Plan Your Day: the latter is temporarily included in Free
    # for the testing phase, so it no longer raises from Free at all.
    with pytest.raises(FeatureNotInPlanError) as exc:
        s.require_feature(PlanTier.FREE, Feature.VOICE_CHAT)
    assert exc.value.required_plan == "Plus"
    with pytest.raises(FeatureNotInPlanError) as exc:
        s.require_feature(PlanTier.STARTER, Feature.KNOW_MY_ENERGY)
    assert exc.value.required_plan == "Pro"


# ── chat gate ordering ──────────────────────────────────────────────────────


def test_free_user_blocked_from_voice_chat_with_403_not_429():
    """Order matters: telling a Free user 'out of tokens' would be useless, since
    Monday's reset still would not let them use voice."""
    s, usage = svc(PlanTier.FREE)
    usage.add_tokens(UID, T0.date(), 99_999, at=T0)      # also over the weekly cap
    with pytest.raises(FeatureNotInPlanError):
        s.check_chat_allowed(UID, PlanTier.FREE, voice=True)


@testing_phase_only
def test_weekly_limit_blocks_before_credits():
    """The rate ceiling must fire ahead of the credit check: a founder who is out
    of tokens for the week should be told when it resets, not told to pay."""
    free, *_ = all_plans()
    s, usage = svc(PlanTier.FREE, balance=0)
    # Seeded from the catalog, not a literal -- this test previously pinned 4,000
    # and silently stopped testing anything the moment the limit was raised: the
    # seed fell under the new ceiling, so the credit check fired first and the
    # ordering this exists to prove went unverified.
    usage.add_tokens(UID, T0.date(), free.weekly_token_limit, at=T0)
    with pytest.raises(WeeklyTokenLimitError):
        s.check_chat_allowed(UID, PlanTier.FREE)


@testing_phase_only
def test_chat_and_planning_meter_separately():
    """Exhausting one feature must not disable the other -- they are different
    features sharing only a founder."""
    free, *_ = all_plans()
    s, usage = svc(PlanTier.FREE)
    usage.add_tokens(UID, T0.date(), free.weekly_token_limit, at=T0, source="chat")

    with pytest.raises(WeeklyTokenLimitError):
        s.check_chat_allowed(UID, PlanTier.FREE, source="chat")
    # Planning still has its whole allowance.
    s.check_chat_allowed(UID, PlanTier.FREE, source="planning")

    usage.add_tokens(UID, T0.date(), free.planning_weekly_token_limit,
                     at=T0, source="planning")
    with pytest.raises(WeeklyTokenLimitError):
        s.check_chat_allowed(UID, PlanTier.FREE, source="planning")


@testing_phase_only
def test_out_of_credits_blocks():
    s, _ = svc(PlanTier.FREE, balance=0)
    with pytest.raises(OutOfCreditsError):
        s.check_chat_allowed(UID, PlanTier.FREE)


def test_allowed_when_under_all_limits():
    s, _ = svc(PlanTier.STARTER, balance=50)
    s.check_chat_allowed(UID, PlanTier.STARTER, voice=True)     # no raise


@testing_phase_only
def test_first_diagnosis_bypasses_credits_and_daily_limit():
    """It is the hook -- a founder must never hit a paywall midway through it."""
    s, usage = svc(PlanTier.FREE, balance=0)
    usage.add_tokens(UID, T0.date(), 999_999, at=T0)
    s.check_chat_allowed(UID, PlanTier.FREE, is_first_diagnosis=True)   # no raise


# ── metering / charging ─────────────────────────────────────────────────────


def test_usage_records_tokens_and_charges_credits():
    s, usage = svc(PlanTier.STARTER, balance=100)
    result = s.record_chat_usage(UID, PlanTier.STARTER, tokens=2_500)
    assert result["tokens_used"] == 2_500
    assert result["credits_charged"] == 3                    # 2,500 -> 3 credits
    assert result["daily_used"] == 2_500                     # the row that was written
    assert result["weekly_used"] == 2_500
    assert result["weekly_remaining"] == 22_500              # 25,000 - 2,500
    assert usage.get_daily(UID, T0.date()).tokens_used == 2_500


def test_first_diagnosis_records_tokens_but_charges_nothing():
    s, usage = svc(PlanTier.FREE, balance=100)
    result = s.record_chat_usage(UID, PlanTier.FREE, tokens=3_000, is_first_diagnosis=True)
    assert result["credits_charged"] == 0
    assert usage.get_daily(UID, T0.date()).tokens_used == 3_000   # ceiling still protected


def test_usage_accumulates_within_a_day():
    s, _ = svc(PlanTier.PRO, balance=1000)
    s.record_chat_usage(UID, PlanTier.PRO, tokens=1_000)
    result = s.record_chat_usage(UID, PlanTier.PRO, tokens=2_000)
    assert result["daily_used"] == 3_000 and result["weekly_remaining"] == 57_000


def test_a_new_day_is_a_new_key_not_a_reset():
    """Yesterday's row survives; today simply starts at zero."""
    usage = InMemoryUsageRepository()
    usage.add_tokens(UID, date(2026, 8, 1), 4_000, at=T0)
    assert usage.get_daily(UID, date(2026, 8, 1)).tokens_used == 4_000
    assert usage.get_daily(UID, date(2026, 8, 2)).tokens_used == 0


# ── calls ───────────────────────────────────────────────────────────────────


def test_free_user_always_pays_for_calls():
    s, _ = svc(PlanTier.FREE)
    q = s.quote_call(UID, PlanTier.FREE)
    assert q.is_free is False and q.price_inr == CALL_PRICE_INR and q.free_remaining == 0
    with pytest.raises(NoFreeCallsRemainingError):
        s.consume_free_call(UID, PlanTier.FREE)


def test_every_tier_books_freely_and_pays_per_call():
    """Booking is open to every tier and every call is charged. No plan includes
    a call, so the price a founder sees does not depend on what they pay us --
    only on whether they want a call."""
    for tier in PlanTier:
        s, _ = svc(tier)
        q = s.quote_call(UID, tier)
        assert q.is_free is False, tier
        assert q.price_inr == CALL_PRICE_INR, tier
        assert q.free_remaining == 0, tier
        with pytest.raises(NoFreeCallsRemainingError):
            s.consume_free_call(UID, tier)


def test_free_call_claims_are_counted_per_month():
    """No tier grants a free call today, so this drives the allowance mechanism
    directly rather than through a plan. It is kept because the reset is the
    part that would silently break if an included call is ever reinstated --
    a counter that never rolls over turns one free call a month into one ever."""
    usage = InMemoryUsageRepository()
    # Returns the new CallUsage on success and None when the allowance is spent.
    assert usage.try_claim_free_call(UID, "2026-08", 1, at=T0) is not None
    assert usage.try_claim_free_call(UID, "2026-08", 1, at=T0) is None
    assert usage.get_calls(UID, "2026-08").free_calls_used == 1
    # A new period starts from zero.
    assert usage.try_claim_free_call(UID, "2026-09", 1,
                                     at=T0 + timedelta(days=31)) is not None


def test_period_month_key():
    assert period_month(datetime(2026, 8, 2, tzinfo=timezone.utc)) == "2026-08"
    assert period_month(datetime(2026, 12, 31, tzinfo=timezone.utc)) == "2026-12"


# ── summary ─────────────────────────────────────────────────────────────────


def test_entitlements_summary():
    s, usage = svc(PlanTier.PRO, balance=240)
    usage.add_tokens(UID, T0.date(), 1_000, at=T0)
    e = s.entitlements(UID, PlanTier.PRO)
    assert e.plan_name == "Pro" and e.credits_balance == 240
    assert e.weekly_token_limit == 60_000 and e.weekly_tokens_remaining == 59_000
    assert e.free_calls_allowance == 0 and e.free_calls_remaining == 0
    assert "know_my_energy" in e.features


# ── concurrency ─────────────────────────────────────────────────────────────


def test_concurrent_token_recording_does_not_lose_counts():
    s, usage = svc(PlanTier.PRO, balance=100_000)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: s.record_chat_usage(UID, PlanTier.PRO, tokens=100),
                      range(40)))

    assert usage.get_daily(UID, T0.date()).tokens_used == 4_000


def test_concurrent_free_call_claims_do_not_exceed_allowance():
    """Driven at the repository with an explicit allowance: no catalog tier
    grants a call today, and this guards the claim itself, not the catalog."""
    usage = InMemoryUsageRepository()

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = [r is not None for r in pool.map(
            lambda _: usage.try_claim_free_call(UID, "2026-08", 2, at=T0), range(15))]

    assert results.count(True) == 2 and results.count(False) == 13
    assert usage.get_calls(UID, "2026-08").free_calls_used == 2


def test_free_call_claim_is_atomic_under_forced_interleaving():
    """Threads alone rarely hit the window, so force it.

    A repository that reads the count, yields, then increments is the check-then-act
    bug this guards against: both callers would see "1 remaining" and both claim the
    last free call. The claim must be one indivisible operation.
    """
    import threading
    from app.plans.usage import InMemoryUsageRepository

    barrier = threading.Barrier(2)

    class SlowRepo(InMemoryUsageRepository):
        def try_claim_free_call(self, founder_id, period, allowance, *, at):
            barrier.wait(timeout=5)      # both threads arrive together
            return super().try_claim_free_call(founder_id, period, allowance, at=at)

    repo = SlowRepo()
    results = []

    def claim():
        # An explicit allowance of exactly 1, not a tier: no plan includes a
        # call today, and the window being guarded is in the repository.
        results.append("claimed"
                       if repo.try_claim_free_call(UID, period_month(T0), 1, at=T0) is not None
                       else "refused")

    threads = [threading.Thread(target=claim) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert sorted(results) == ["claimed", "refused"]
    assert repo.get_calls(UID, period_month(T0)).free_calls_used == 1


# ── rollout flag ────────────────────────────────────────────────────────────


def test_enforcement_defaults_on_in_code_and_env_can_still_override_either_way():
    """The gate no longer ships dormant -- its storage exists, and (pre-beta,
    2026-08-16) the code default itself flipped to True so a deploy that
    forgets to set the env var explicitly still gets metered LLM usage rather
    than silently unbounded access. Pin the resolution order, which is the
    part that can actually break, not just the ambient value.

    That order matters: it read only os.environ before, which meant
    PLAN_ENFORCEMENT_ENABLED=true in .env was ignored (pydantic-settings parses
    .env into Settings and never exports it to the environment), so the flag
    looked set and enforcement stayed silently off.
    """
    import os

    from app.api.v1.plans.dependencies import enforcement_enabled
    from app.core.config import settings

    original_env = os.environ.pop("PLAN_ENFORCEMENT_ENABLED", None)
    original_setting = settings.PLAN_ENFORCEMENT_ENABLED
    try:
        assert type(settings).model_fields["PLAN_ENFORCEMENT_ENABLED"].default is True

        settings.PLAN_ENFORCEMENT_ENABLED = False
        assert enforcement_enabled() is False          # falls back to settings
        settings.PLAN_ENFORCEMENT_ENABLED = True
        assert enforcement_enabled() is True           # .env can enable it

        os.environ["PLAN_ENFORCEMENT_ENABLED"] = "false"
        assert enforcement_enabled() is False          # the environment still wins
        os.environ["PLAN_ENFORCEMENT_ENABLED"] = "true"
        assert enforcement_enabled() is True            # and can re-enable it too
    finally:
        settings.PLAN_ENFORCEMENT_ENABLED = original_setting
        os.environ.pop("PLAN_ENFORCEMENT_ENABLED", None)
        if original_env is not None:
            os.environ["PLAN_ENFORCEMENT_ENABLED"] = original_env


@pytest.mark.parametrize("value,expected", [("1", True), ("true", True), ("YES", True),
                                            ("0", False), ("", False), ("off", False)])
def test_enforcement_flag_parsing(value, expected, monkeypatch):
    from app.api.v1.plans.dependencies import enforcement_enabled
    monkeypatch.setenv("PLAN_ENFORCEMENT_ENABLED", value)
    assert enforcement_enabled() is expected


def test_disabled_gate_is_a_pass_through_that_charges_nothing():
    from app.api.v1.plans.dependencies import ChatGate
    gate = ChatGate(founder_id=UID, tier="free", service=None, enforced=False)
    assert gate.record(5_000) is None
    gate.require_voice()                      # must not raise while dormant


def test_enabled_gate_charges_and_meters():
    from app.api.v1.plans.dependencies import ChatGate
    s, usage = svc(PlanTier.STARTER, balance=100)
    gate = ChatGate(founder_id=UID, tier=PlanTier.STARTER, service=s, enforced=True)
    result = gate.record(2_500)
    assert result["credits_charged"] == 3
    assert usage.get_daily(UID, T0.date()).tokens_used == 2_500


def test_enabled_gate_enforces_voice():
    from app.api.v1.plans.dependencies import ChatGate
    s, _ = svc(PlanTier.FREE)
    with pytest.raises(FeatureNotInPlanError):
        ChatGate(founder_id=UID, tier=PlanTier.FREE, service=s, enforced=True).require_voice()
    # paid tier passes
    ChatGate(founder_id=UID, tier=PlanTier.PRO, service=s, enforced=True).require_voice()


def test_metering_failure_does_not_fail_the_users_request():
    """The reply already exists and provider tokens are already spent -- a broken
    counter must not turn a successful answer into an error for the founder."""
    from app.api.v1.plans.dependencies import ChatGate

    class Broken:
        def record_chat_usage(self, *a, **k):
            raise RuntimeError("meter down")

    gate = ChatGate(founder_id=UID, tier="pro", service=Broken(), enforced=True)
    assert gate.record(1_000) is None          # swallowed, not raised


# ── the weekly window ───────────────────────────────────────────────────────
#
# These are the tests the change exists for. The daily ones above still pass
# because the ROWS are still daily; what follows pins the part that is new --
# the ceiling is a sum over the week, so the shape of a founder's spending
# inside that week stops mattering.


@testing_phase_only
def test_a_whole_week_of_allowance_is_spendable_in_one_day():
    """The headline promise. Under the daily ceiling this was the refusal case.

    A Plus founder's week is 25,000 tokens. Spending 24,999 of them on a single
    Tuesday must leave them admitted, because nothing about the budget is keyed
    to the day any more. Under the old ceiling this founder was refused at
    3,500 and told to come back tomorrow -- which is exactly the behaviour the
    founders complained about: the one evening they had time to think was the
    evening Ally stopped answering.
    """
    tuesday = datetime(2026, 8, 4, 21, 0, tzinfo=timezone.utc)
    s, usage = svc(PlanTier.STARTER, now=tuesday)
    usage.add_tokens(UID, usage_day(tuesday), 24_999, at=tuesday)

    s.check_chat_allowed(UID, PlanTier.STARTER)                  # admitted
    assert s.remaining_weekly_tokens(UID, PlanTier.STARTER) == 1

    # And the next token spent closes it, on the same day.
    usage.add_tokens(UID, usage_day(tuesday), 1, at=tuesday)
    with pytest.raises(WeeklyTokenLimitError):
        s.check_chat_allowed(UID, PlanTier.STARTER)


@testing_phase_only
def test_spending_earlier_in_the_same_week_still_counts():
    """The other half of the deal: a week's allowance is not a week of days.

    Monday's 25,000 has to still be spent on Thursday. A ceiling that summed
    only the current day would hand every founder seven full allowances a week,
    which is the bug this test would catch.
    """
    monday = datetime(2026, 8, 3, 9, 0, tzinfo=timezone.utc)
    thursday = datetime(2026, 8, 6, 9, 0, tzinfo=timezone.utc)
    s, usage = svc(PlanTier.STARTER, now=thursday)
    usage.add_tokens(UID, usage_day(monday), 25_000, at=monday)

    assert s.remaining_weekly_tokens(UID, PlanTier.STARTER) == 0
    with pytest.raises(WeeklyTokenLimitError):
        s.check_chat_allowed(UID, PlanTier.STARTER)


@testing_phase_only
def test_last_weeks_spending_does_not_count_against_this_week():
    """Sunday's exhaustion must not survive into Monday.

    2026-08-02 is a Sunday and 2026-08-03 the Monday after it -- consecutive
    days in DIFFERENT metered weeks, which is the one boundary a window-sum
    implementation can get wrong by an off-by-one and still look right on every
    other pair of dates.
    """
    sunday = datetime(2026, 8, 2, 9, 0, tzinfo=timezone.utc)
    monday = datetime(2026, 8, 3, 9, 0, tzinfo=timezone.utc)
    assert usage_day(sunday).weekday() == 6 and usage_day(monday).weekday() == 0

    s, usage = svc(PlanTier.STARTER, now=monday)
    usage.add_tokens(UID, usage_day(sunday), 25_000, at=sunday)

    assert s.remaining_weekly_tokens(UID, PlanTier.STARTER) == 25_000
    s.check_chat_allowed(UID, PlanTier.STARTER)                  # admitted


def test_the_metered_week_runs_monday_to_sunday_in_the_founders_own_zone():
    """Built on usage_day, so the week turns over at local midnight, not 05:30 IST.

    These two moments straddle 18:30 UTC on a Sunday, which is Monday 00:00 IST.
    Keyed on the UTC date instead, the five and a half hours between them would
    sit in the previous week -- so a founder chatting at 1am Monday would be
    spending Sunday's exhausted allowance and be refused on a fresh week.
    """
    sunday_late = datetime(2026, 8, 9, 18, 25, tzinfo=timezone.utc)   # 23:55 IST Sun
    monday_early = datetime(2026, 8, 9, 18, 35, tzinfo=timezone.utc)  # 00:05 IST Mon

    assert usage_week_days(sunday_late) == (date(2026, 8, 3), date(2026, 8, 9))
    assert usage_week_days(monday_early) == (date(2026, 8, 10), date(2026, 8, 16))

    # 20:00 UTC Sunday is 01:30 IST Monday -- already next week locally.
    assert usage_week_start(datetime(2026, 8, 9, 20, 0, tzinfo=timezone.utc)) \
        == date(2026, 8, 10)

    # And the founder is told that local Monday midnight, expressed absolutely.
    assert next_weekly_reset(sunday_late) == datetime(2026, 8, 9, 18, 30, tzinfo=timezone.utc)
    assert next_weekly_reset(monday_early) == datetime(2026, 8, 16, 18, 30, tzinfo=timezone.utc)


def test_the_refusal_names_the_day_not_just_the_time():
    """"Resets at 00:00" is nearly useless when the wait could be six days."""
    wednesday = datetime(2026, 8, 5, 12, 0, tzinfo=timezone.utc)
    s, usage = svc(PlanTier.PRO, now=wednesday)
    usage.add_tokens(UID, usage_day(wednesday), 60_000, at=wednesday)

    with pytest.raises(WeeklyTokenLimitError) as caught:
        s.check_chat_allowed(UID, PlanTier.PRO)

    # `.message`, not str(exc): AppError stores the text on an attribute and
    # never calls super().__init__ with it, so str(exc) is the arg tuple.
    message = caught.value.message
    assert "Weekly limit reached" in message
    assert "Monday" in message                     # the weekday, spelled out
    assert "60,000" in message                     # the ceiling, grouped
    assert caught.value.status_code == 429


@testing_phase_only
def test_chat_and_planning_keep_separate_weekly_windows():
    """The source dimension survives the move off daily budgets.

    Spread across two days inside one week, so this fails if either the window
    or the source filter is dropped from the sum.
    """
    monday = datetime(2026, 8, 3, 9, 0, tzinfo=timezone.utc)
    friday = datetime(2026, 8, 7, 9, 0, tzinfo=timezone.utc)
    free, *_ = all_plans()
    s, usage = svc(PlanTier.FREE, now=friday)

    half = free.weekly_token_limit // 2
    usage.add_tokens(UID, usage_day(monday), half, at=monday, source="chat")
    usage.add_tokens(UID, usage_day(friday), free.weekly_token_limit - half,
                     at=friday, source="chat")

    with pytest.raises(WeeklyTokenLimitError):
        s.check_chat_allowed(UID, PlanTier.FREE, source="chat")
    # Planning's own week is untouched.
    s.check_chat_allowed(UID, PlanTier.FREE, source="planning")
    assert s.remaining_weekly_tokens(UID, PlanTier.FREE, source="planning") \
        == free.planning_weekly_token_limit


def test_entitlements_report_the_week_not_the_day():
    """What the chat meter and the admin panel both draw from.

    Two days of spending inside one week: an entitlements call that read only
    `now`'s row would report the second day's 1,000 and draw a meter that
    resets itself every midnight under a ceiling that does not.
    """
    monday = datetime(2026, 8, 3, 9, 0, tzinfo=timezone.utc)
    friday = datetime(2026, 8, 7, 9, 0, tzinfo=timezone.utc)
    s, usage = svc(PlanTier.PRO, balance=260, now=friday)
    usage.add_tokens(UID, usage_day(monday), 4_000, at=monday)
    usage.add_tokens(UID, usage_day(friday), 1_000, at=friday)

    e = s.entitlements(UID, PlanTier.PRO)
    assert e.weekly_token_limit == 60_000
    assert e.weekly_tokens_used == 5_000
    assert e.weekly_tokens_remaining == 55_000


def test_a_founder_over_the_ceiling_never_reports_a_negative_budget():
    """Usage recorded under the OLD daily ceilings can already sit past the new
    weekly one in the week this ships -- a Pro founder could have run 8,000 a
    day for seven days, which is 56,000, under a 60,000 week. More to the
    point, the gate admits any request where used < limit and only charges the
    real cost afterwards, so overshoot is normal and permanent. A negative
    number here renders as "-1,200 tokens left this week", which reads as a
    debt the founder owes.
    """
    friday = datetime(2026, 8, 7, 9, 0, tzinfo=timezone.utc)
    s, usage = svc(PlanTier.PRO, now=friday)
    usage.add_tokens(UID, usage_day(friday), 61_200, at=friday)

    assert s.remaining_weekly_tokens(UID, PlanTier.PRO) == 0
    e = s.entitlements(UID, PlanTier.PRO)
    assert e.weekly_tokens_remaining == 0
    assert e.weekly_tokens_used == 61_200          # the truth, unclamped
