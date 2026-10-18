"""A single hedged answer must not become the founder's headline problem.

From a real run: the report's main finding was "Every Day Structured
Differently", for a founder who had just described the weekly routine she
keeps and a two-day deep work block, and who answered Yes to executing
consistently.

The engine was not ignoring her. One question mapping to that area was asked,
and her answer did contain a negative -- "my time is structured and the
building time isn't" -- so Amber was defensible. What was not defensible is
that one Amber, on one probe, outranked everything else and got stated back
to her as the thing in her way.

These tests pin the boundary: a lone Amber is rejected, while a lone Red and
any twice-probed cause still survive. The point is not to make the engine
quieter -- it is to stop one hedge outweighing a transcript.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.api.v1.reasoning.config import RuleCode, build_reasoning_config

D = Decimal
MAX_BAND = D("2")  # a Red answer


def confidence(*probe_scores: int) -> Decimal:
    """Reproduce the engine's detection_confidence for one cause.

    Mirrors root_cause._build_detection: intensity across ALL probes (Green
    included, because a Green is evidence the cause is NOT active) multiplied
    by corroboration n/(n+1), which caps a lone answer at half.
    """
    members = [D(s) for s in probe_scores]
    assert any(m != 0 for m in members), "a cause needs non-Green evidence to open"
    intensity = sum(members) / (MAX_BAND * len(members))
    probes = D(len(members))
    return (intensity * (probes / (probes + D(1)))).quantize(D("0.0001"))


def floor() -> Decimal:
    """The floor the engine will actually use, built from the live rules.

    Read through build_reasoning_config rather than asserted as a literal, so
    this tracks whichever value ships -- whether that comes from the code
    default or from a scoring_rules row someone has retuned.
    """
    from app.api.v1.reasoning.repository import ReasoningRepository
    from app.db.session import SessionLocal

    session = SessionLocal()
    try:
        rule_values = ReasoningRepository(session).get_active_rule_values()
    finally:
        session.close()
    return build_reasoning_config(rule_values).branching.root_cause_min_detection_confidence


# --- the regression ---------------------------------------------------------

def test_one_amber_no_longer_clears_the_floor():
    """The exact shape that produced the wrong headline."""
    assert confidence(1) == D("0.2500")
    assert confidence(1) < floor()


def test_one_amber_used_to_clear_the_old_floor():
    """Documents why the floor moved: 0.25 beat 0.20 by 0.05."""
    assert confidence(1) >= D("0.20")


# --- what must still get through -------------------------------------------

def test_one_red_still_speaks():
    """A single clear Red is a real signal and must not be collateral damage."""
    assert confidence(2) == D("0.5000")
    assert confidence(2) >= floor()


def test_a_cause_probed_twice_still_speaks():
    assert confidence(1, 1) == D("0.3333")
    assert confidence(1, 1) >= floor()


def test_double_red_still_speaks():
    assert confidence(2, 2) >= floor()


# --- what was already correct and should stay so ----------------------------

def test_amber_then_green_stays_rejected():
    """Probed twice, mostly fine. Already below both floors; stays out."""
    assert confidence(1, 0) == D("0.1667")
    assert confidence(1, 0) < floor()


def test_all_green_cannot_open_a_cause_at_all():
    with pytest.raises(AssertionError):
        confidence(0, 0)


# --- the floor itself -------------------------------------------------------

def test_floor_sits_between_a_lone_amber_and_a_lone_red():
    """The line we actually chose, stated as the property it has to hold.

    Anything in (0.25, 0.50] works. If someone retunes this, THIS is the
    invariant to preserve -- not the specific number.
    """
    assert confidence(1) < floor() <= confidence(2)
