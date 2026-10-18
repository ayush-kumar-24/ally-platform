"""The wellbeing paragraph needs evidence about wellbeing.

Section H prints the Founder Readiness Critical Gap description, which speaks
about the founder's state: "you are carrying more than you can hold right now.
That might be exhaustion, real fear of failing, or feeling alone in it."

From the 16 Oct run, that was printed for a founder who had described a weekly
routine she keeps ("on paper on my wall"), a two-day deep work block, and a
fortnightly call with a mentor, and who had answered "mentally clear and in
control: yes". Her Founder Readiness was Critical Gap on ONE scoped dimension
of five -- Time Allocation Reality -- which measures nothing about exhaustion.

payload.psychology_flagged already encoded the correct rule and says at length
why. Section H never consulted it: _section_order used `psychology_flagged OR
critical_gap`, and the OR bypassed the gate. These tests pin both paths to the
same trigger.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.api.v1.reports.generator import ReportNarrativeGenerator

CRITICAL_GAP_TEXT = (
    "You are carrying more than you can hold right now. That might be "
    "exhaustion, real fear of failing, or feeling alone in it."
)


def _payload(*, band="Critical Gap", distress=0, red_flag=False, note=None):
    """Just the fields the Section H path reads."""
    pillar = SimpleNamespace(
        name="Founder Readiness", band=band, band_description=CRITICAL_GAP_TEXT,
        red_flag_triggered=red_flag, red_flag_note=note,
    )
    return SimpleNamespace(
        pillars=[pillar],
        distress_evidence=distress,
        psychology_flagged=False,
        red_flag_pillars=[],
    )


def _section_h(payload):
    slots, facts = ReportNarrativeGenerator._slots_and_facts(
        ReportNarrativeGenerator, "psychological_note", payload, separate_identity=False)
    return slots, facts


# --- the regression --------------------------------------------------------

def test_no_wellbeing_evidence_means_no_wellbeing_claim():
    """Nandini's case: Critical Gap band, nothing asking about her state."""
    slots, facts = _section_h(_payload(distress=0))
    assert slots.get("section_h_text") is None
    assert facts.get("section") is None


def test_the_claim_is_made_when_a_wellbeing_answer_supports_it():
    """The section must still work -- this is a gate, not a deletion."""
    slots, facts = _section_h(_payload(distress=1))
    assert slots["section_h_text"] == CRITICAL_GAP_TEXT
    assert facts["section"] == "H"


# --- the two paths must agree ----------------------------------------------

def test_ordering_and_content_use_the_same_trigger():
    """Ordering a section the content path declines to fill is how a heading
    ends up over nothing."""
    gen = ReportNarrativeGenerator.__new__(ReportNarrativeGenerator)
    without = _payload(distress=0)
    with_ev = _payload(distress=1)
    assert gen._founder_readiness_flagged(without) is True   # band unchanged
    slots_without, _ = _section_h(without)
    slots_with, _ = _section_h(with_ev)
    assert slots_without.get("section_h_text") is None
    assert slots_with.get("section_h_text") is not None


def test_a_section_with_nothing_to_say_is_dropped_entirely():
    slots, facts = _section_h(_payload(distress=0))
    assert slots == {} or slots.get("section_h_text") is None
    assert facts == {} or facts.get("section") is None


# --- what must not change --------------------------------------------------

def test_a_red_flag_note_still_renders_without_the_band_claim():
    """The note is a different, evidenced statement and must survive."""
    slots, _ = _section_h(_payload(distress=0, red_flag=True,
                                   note="Time allocation is the weakest signal."))
    assert slots.get("red_flag_note") == "Time allocation is the weakest signal."


def test_a_healthy_band_never_rendered_this_and_still_does_not():
    slots, facts = _section_h(_payload(band="Developing", distress=5))
    assert slots.get("section_h_text") is None
    assert facts.get("section") is None


def test_the_pillar_is_still_banded_critical_gap():
    """The business reading is untouched -- only the narration of her inner
    life is gated. Founder Readiness stays first in the order to work in."""
    gen = ReportNarrativeGenerator.__new__(ReportNarrativeGenerator)
    fr, critical = gen._founder_readiness_state(_payload(distress=0))
    assert critical is True
    assert fr.band == "Critical Gap"
