"""Report item #6: a trim must never read as a finished thought.

The live defect, from a Founder DNA section:

    A pattern worth naming: About six weeks ago, Arjun.

Six words off the front of a long answer, closed with a full stop, printed as
the finding. The same shape had already reached founders as "Core Motivation:
The bridge.", "Focus Attention: Last week." and "Emotional Intelligence:
Farhan." -- an answer that opens with a short reply and then explains it, cut
after the reply.
"""

from __future__ import annotations

from app.api.v1.reports.narrator import TemplateNarrator, ToneGuidance
from app.api.v1.reports.trimming import (
    MIN_THOUGHT_CHARS, first_thought, sentence_ends, trim_at_sentence,
)


# --- the reported line -------------------------------------------------------

_ARJUN = (
    "About six weeks ago, Arjun. He is my operations lead, and he told me I had "
    "been sitting on the Pune hiring decision for two months while he carried it."
)


def test_the_reported_fragment_is_no_longer_the_whole_insight():
    kept = first_thought(_ARJUN, 160)
    assert kept != "About six weeks ago, Arjun."
    assert "operations lead" in kept


def test_the_blind_spot_line_carries_the_substance():
    prose = TemplateNarrator()._founder_dna(
        {"strengths_blind_spots": (_ARJUN,)},
        ToneGuidance(persona="Compass"),
    )
    assert not prose.endswith("About six weeks ago, Arjun.")
    assert "A pattern worth naming: About six weeks ago, Arjun. He is my" in prose
    assert "operations lead" in prose


def test_a_bare_opening_reply_never_stands_as_a_card():
    """The live "Emotional Intelligence: Farhan." family."""
    for lead in ("Farhan.", "The bridge.", "Last week.", "I gather."):
        answer = lead + (" What I mean is that I check with the people closest to "
                         "the problem before I commit to anything.")
        kept = first_thought(answer, 220)
        assert kept != lead
        assert len(kept) >= MIN_THOUGHT_CHARS


# --- what must keep working --------------------------------------------------

def test_a_short_whole_answer_is_left_exactly_as_written():
    assert first_thought("You hold on to decisions too long.", 220) == (
        "You hold on to decisions too long.")
    assert trim_at_sentence("Runs without me.", 220) == "Runs without me."


def test_text_inside_the_budget_is_never_marked_as_trimmed():
    text = "We lose patients to a paper notebook. The front desk stays late."
    assert trim_at_sentence(text, 220) == text
    assert "…" not in trim_at_sentence(text, 220)


def test_a_trim_that_cannot_land_on_a_sentence_is_marked():
    endless = "I want " + "a much calmer business that pays me " * 20
    out = trim_at_sentence(endless, 160)
    assert out.endswith("…")
    assert len(out) <= 161


def test_a_sentence_end_is_only_used_when_it_keeps_most_of_the_budget():
    """Ending a 300-char quote after 20 chars buys a full stop and loses the
    answer. That is the trade the reported line made."""
    text = "It is hard. " + "There is a long explanation that follows it and keeps going " * 6
    out = trim_at_sentence(text, 300)
    assert out != "It is hard."
    assert len(out) > 150


# --- false sentence ends -----------------------------------------------------

def test_an_initial_is_not_a_sentence_end():
    text = "Arjun R. told me to stop."
    assert sentence_ends(text) == [len(text)]   # not after "R."
    # Both sentences are kept here because one alone is shorter than a thought;
    # the point is that neither ends at the initial.
    assert first_thought("Arjun R. told me to stop. And I did.", 220) == (
        "Arjun R. told me to stop. And I did.")


def test_an_abbreviation_is_not_a_sentence_end():
    text = "We serve approx. 40 clinics across Pune and Pimpri today."
    assert sentence_ends(text) == [len(text)]   # not after "approx."
    assert first_thought(text + " More soon.", 220) == text


def test_a_decimal_and_a_domain_are_not_sentence_ends():
    text = "Margin is 3.5 percent on goxl.in orders right now."
    assert sentence_ends(text) == [len(text)]   # not after "3." or "goxl."


def test_the_earliest_terminator_still_wins():
    """Searching "." before "!" would return the second sentence."""
    assert sentence_ends("Ship it! Then rest.")[0] == 8
