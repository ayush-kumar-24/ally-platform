"""The four enforcement gaps: call booking, streaming, meter failure, usage metrics."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

from app.credits import InMemoryCreditRepository, build_credit_service
from app.credits.expiry import CreditState
from app.plans import (
    InMemoryUsageRepository,
    NoFreeCallsRemainingError,
    PlanTier,
    build_entitlement_service,
    period_month,
)
from app.plans.catalog import CALL_PRICE_INR
from app.plans.reconciliation import (
    InMemoryReconciliationRepository,
    ReconciliationService,
    report_meter_failure,
)

T0 = datetime(2026, 8, 2, 12, 0, tzinfo=timezone.utc)
UID = 1


def svc(balance=1000):
    usage = InMemoryUsageRepository()
    credits = build_credit_service(
        InMemoryCreditRepository({UID: CreditState(bonus=balance)}), clock=lambda: T0)
    return build_entitlement_service(usage, credit_service=credits, clock=lambda: T0), usage


# ── 1. free-call release ────────────────────────────────────────────────────


def test_release_returns_a_claimed_free_call():
    """A booking that fails after claiming must not eat the founder's allowance.

    Driven at the repository with an explicit allowance: no tier includes a free
    call today (booking is open to all and every call is paid), so there is no
    plan to claim one through. The release path is kept and tested because it is
    what stops a failed booking eating an allowance if one is ever reinstated.
    """
    _, usage = svc()
    assert usage.try_claim_free_call(UID, period_month(T0), 1, at=T0) is not None
    assert usage.get_calls(UID, period_month(T0)).free_calls_used == 1

    usage.release_free_call(UID, period_month(T0), at=T0)
    assert usage.get_calls(UID, period_month(T0)).free_calls_used == 0


def test_release_floors_at_zero():
    """A double release must not manufacture free calls out of nothing."""
    _, usage = svc()
    for _ in range(3):
        usage.release_free_call(UID, period_month(T0), at=T0)
    assert usage.get_calls(UID, period_month(T0)).free_calls_used == 0


def test_release_restores_exactly_one():
    _, usage = svc()
    for _ in range(2):
        assert usage.try_claim_free_call(UID, period_month(T0), 2, at=T0) is not None
    assert usage.get_calls(UID, period_month(T0)).free_calls_used == 2
    usage.release_free_call(UID, period_month(T0), at=T0)
    assert usage.get_calls(UID, period_month(T0)).free_calls_used == 1


def test_no_tier_can_claim_a_free_call():
    """Booking is open to everyone and every call is charged, so a claim must be
    refused on every tier -- with the price the founder will actually pay."""
    s, _ = svc()
    for tier in PlanTier:
        with pytest.raises(NoFreeCallsRemainingError) as exc:
            s.consume_free_call(UID, tier)
        # Read the constant rather than repeating the number: this assertion
        # was left on Rs 300 when the price moved to Rs 199, so the test failed
        # for a change it was meant to be indifferent to.
        assert exc.value.price == CALL_PRICE_INR, tier


def test_concurrent_bookings_cannot_both_take_the_last_free_call():
    s, usage = svc()
    barrier = threading.Barrier(2)
    results = []

    def book():
        barrier.wait(timeout=5)
        # An explicit allowance of 1, not a tier: no plan includes a free call
        # today, and the race being guarded lives in the repository claim.
        results.append("free"
                       if usage.try_claim_free_call(UID, period_month(T0), 1, at=T0) is not None
                       else "paid")

    threads = [threading.Thread(target=book) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert sorted(results) == ["free", "paid"]
    assert usage.get_calls(UID, period_month(T0)).free_calls_used == 1


# ── 2. streaming meter ──────────────────────────────────────────────────────


def test_metered_stream_charges_after_completion():
    from app.api.v1.chat.router import metered_stream
    from app.api.v1.plans.dependencies import ChatGate

    s, usage = svc()
    gate = ChatGate(founder_id=UID, tier=PlanTier.PRO, service=s, enforced=True)

    class Usage:
        prompt_tokens, completion_tokens = 400, 600

    class Metrics:
        token_usage = Usage()

    class Event:
        metrics = Metrics()

    list(metered_stream(iter([Event(), Event()]), gate))
    assert usage.get_daily(UID, T0.date()).tokens_used == 1_000


def test_metered_stream_charges_even_if_client_disconnects():
    """Hanging up early must not be a free-usage loophole."""
    from app.api.v1.chat.router import metered_stream
    from app.api.v1.plans.dependencies import ChatGate

    s, usage = svc()
    gate = ChatGate(founder_id=UID, tier=PlanTier.PRO, service=s, enforced=True)

    class Usage:
        prompt_tokens, completion_tokens = 300, 200

    class Event:
        metrics = type("M", (), {"token_usage": Usage()})()

    stream = metered_stream(iter([Event(), Event(), Event()]), gate)
    next(stream)                       # consume one chunk...
    stream.close()                     # ...then abandon the stream

    assert usage.get_daily(UID, T0.date()).tokens_used == 500


def test_metered_stream_with_no_usage_charges_nothing():
    from app.api.v1.chat.router import metered_stream
    from app.api.v1.plans.dependencies import ChatGate

    s, usage = svc()
    gate = ChatGate(founder_id=UID, tier=PlanTier.PRO, service=s, enforced=True)
    list(metered_stream(iter([object(), object()]), gate))
    assert usage.get_daily(UID, T0.date()).tokens_used == 0


# ── 3. meter failure -> reconciliation ──────────────────────────────────────


def test_meter_failure_is_recorded_not_swallowed():
    from app.api.v1.plans.dependencies import ChatGate

    class Broken:
        def record_chat_usage(self, *a, **k):
            raise RuntimeError("meter down")

    recon = InMemoryReconciliationRepository()
    gate = ChatGate(founder_id=UID, tier="pro", service=Broken(), enforced=True,
                    reconciliation=recon)

    assert gate.record(2_500) is None            # user still gets their reply
    pending = recon.list_unresolved()
    assert len(pending) == 1
    assert pending[0].tokens == 2_500 and pending[0].credits_owed == 3
    assert "meter down" in pending[0].error


def test_first_diagnosis_failure_is_not_queued():
    """Nothing was owed, so there is nothing to reconcile."""
    from app.api.v1.plans.dependencies import ChatGate

    class Broken:
        def record_chat_usage(self, *a, **k):
            raise RuntimeError("boom")

    recon = InMemoryReconciliationRepository()
    gate = ChatGate(founder_id=UID, tier="free", service=Broken(), enforced=True,
                    reconciliation=recon)
    gate.record(3_000, is_first_diagnosis=True)
    assert recon.list_unresolved() == []


def test_report_meter_failure_never_raises_even_if_the_queue_is_broken():
    """This runs after a successful reply -- it must not be able to fail the request."""
    class BrokenStore:
        def record(self, **kwargs):
            raise RuntimeError("queue down")

    report_meter_failure(BrokenStore(), founder_id=UID, tokens=100, credits_owed=1,
                         source="chat", error=RuntimeError("original"))
    report_meter_failure(None, founder_id=UID, tokens=100, credits_owed=1,
                         source="chat", error=RuntimeError("original"))


def test_reconciliation_replay_charges_and_resolves():
    recon = InMemoryReconciliationRepository()
    recon.record(founder_id=UID, tokens=2_000, credits_owed=2, source="chat",
                 error="boom", at=T0)
    credits = build_credit_service(
        InMemoryCreditRepository({UID: CreditState(bonus=100)}), clock=lambda: T0)

    service = ReconciliationService(recon, credit_service=credits, clock=lambda: T0)
    assert service.pending() == {"entries": 1, "tokens": 2_000, "credits": 2}

    result = service.replay()
    assert result == {"attempted": 1, "resolved": 1, "failed": 0}
    assert credits.get_balance(UID).balance == 98        # charged
    assert service.pending()["entries"] == 0


def test_replay_leaves_failures_for_the_next_run():
    """One founder's failure must not block the rest of the backlog."""
    recon = InMemoryReconciliationRepository()
    recon.record(founder_id=UID, tokens=1_000, credits_owed=1, source="chat",
                 error="e", at=T0)
    recon.record(founder_id=999, tokens=1_000, credits_owed=1, source="chat",
                 error="e", at=T0)          # unknown founder -> will fail
    credits = build_credit_service(
        InMemoryCreditRepository({UID: CreditState(bonus=100)}), clock=lambda: T0)

    result = ReconciliationService(recon, credit_service=credits, clock=lambda: T0).replay()
    assert result["resolved"] == 1 and result["failed"] == 1
    assert len(recon.list_unresolved()) == 1            # retried next time


# ── 4. usage metrics ────────────────────────────────────────────────────────


# The three tests that stood here pinned a blended cost rate -- one price per
# 1,000 tokens for every model, read from ALLY_BLENDED_COST_PER_1K -- including
# that a bad value fell back to a default. That rate is gone, so they are gone
# with it rather than being adapted to something they were not written for.
#
# Why it went: it priced every model the same with no input/output split, so it
# disagreed with the AI spend page, which prices per model from published rates.
# Two admin screens disagreeing about money is how people come to trust neither.
# Cost per founder is now summed from the per-call estimate telemetry already
# stores, so the codebase has ONE pricing implementation and this page is not a
# second opinion. What replaced these tests lives in test_admin_usage_metrics.py.


def test_usage_summary_reports_a_failed_read_instead_of_zero():
    """A failed query is an error, not "no usage". Degrading to 0 made a broken
    read indistinguishable from an idle system -- and showed "Nothing unbilled"."""
    from app.admin.errors import AdminDataUnavailableError
    from app.admin.usage_metrics import UsageMetricsService

    class DeadDB:
        rolled_back = False

        def execute(self, *a, **k):
            raise RuntimeError("relation does not exist")

        def rollback(self):
            DeadDB.rolled_back = True

    svc = UsageMetricsService(DeadDB(), clock=lambda: T0)
    with pytest.raises(AdminDataUnavailableError) as err:
        svc.summary(founder_id=UID)
    assert err.value.status_code == 503
    assert DeadDB.rolled_back
    with pytest.raises(AdminDataUnavailableError):
        svc.daily_series()
    with pytest.raises(AdminDataUnavailableError):
        svc.top_consumers()


# --- ChatGate.record() must not lose `source` -------------------------------
#
# `record()` accepted a `source` and dropped it on the way to
# record_chat_usage, so every metered call landed on the default "chat"
# counter whatever it asked for. The streaming path was passing
# source="stream" and had been silently recorded as "chat" the whole time --
# visible in production as a daily_token_usage table containing chat rows and
# nothing else, despite two sources being in the code.
#
# The bug was benign only by accident: "chat" is the counter chat_gate checks,
# so streamed tokens did land somewhere enforced. The moment a caller passes a
# source that IS budgeted separately -- planning, with its own 7,700/day
# ceiling -- silently banking it under chat spends the wrong allowance and
# leaves the planning ceiling unenforceable.

def test_chat_gate_record_forwards_source_to_the_right_counter():
    from app.api.v1.plans.dependencies import ChatGate

    usage = InMemoryUsageRepository()
    service = build_entitlement_service(usage, clock=lambda: T0)
    gate = ChatGate(founder_id=UID, tier=PlanTier.PRO.value, service=service,
                    enforced=True, reconciliation=None)

    gate.record(1_000, source="planning", reason="Plan Your Day")
    gate.record(400)  # default: chat

    day = T0.date()
    assert usage.get_daily(UID, day, source="planning").tokens_used == 1_000
    assert usage.get_daily(UID, day, source="chat").tokens_used == 400


def test_streaming_records_against_the_counter_the_gate_checks():
    """Streaming is chat, not a third budget.

    chat_gate checks the "chat" counter, so a streamed reply recorded anywhere
    else would be banked where nothing reads it -- the ceiling would stop
    applying to every streamed message.
    """
    usage = InMemoryUsageRepository()
    service = build_entitlement_service(usage, clock=lambda: T0)

    from app.api.v1.plans.dependencies import ChatGate
    gate = ChatGate(founder_id=UID, tier=PlanTier.PRO.value, service=service,
                    enforced=True, reconciliation=None)
    # Exactly what app/api/v1/chat/router.py's stream finaliser calls.
    gate.record(2_500, reason="Ally chat (streamed)")

    assert usage.get_daily(UID, T0.date(), source="chat").tokens_used == 2_500
