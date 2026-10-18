"""An answer that rejected the question is not evidence the question held.

From the 16 Oct run, printed under "what you said that is already working":

    Q: "Who actually hands over the money, the patient, an employer, an
        insurer or the government?"
    A: "None of those -- the pharmacy owner, out of his own pocket."

The answer is a good one. The pairing is the problem: together they show the
report presenting a rejected premise as proof the premise held. The founder
sells software to a shopkeeper; the question offered only care-chain payers.

The safety of the rule is that it matches the OPENING only. "I tried four
channels and none of those worked" is a real answer containing the same words,
and filtering it would delete a genuine admission from the founder's own
evidence -- the exact failure the surrounding module was written to avoid.
"""

from __future__ import annotations

import re

from app.api.v1.reports.document import _working
from app.api.v1.reports.non_answers import is_non_answer, rejects_the_premise

HER_ANSWER = "None of those — the pharmacy owner, out of his own pocket."
THE_QUESTION = ("Who actually hands over the money, the patient, an employer, "
                "an insurer or the government?")
A_GOOD_ANSWER = ("47 pharmacy owners, face to face, since March across Nashik, "
                 "Nagpur and Indore. 41 of them put stock-outs in their top "
                 "three problems without me prompting.")


# --- the detector ----------------------------------------------------------

def test_her_answer_is_recognised_as_rejecting_the_premise():
    assert rejects_the_premise(HER_ANSWER)


def test_a_real_answer_containing_the_phrase_is_not_caught():
    """The whole reason this is a prefix match and not a search."""
    assert not rejects_the_premise(
        "I tried four channels and none of those worked")


def test_an_answer_merely_starting_with_none_is_not_caught():
    assert not rejects_the_premise("None of my competitors do this yet")


def test_a_good_answer_is_not_caught():
    assert not rejects_the_premise(A_GOOD_ANSWER)


def test_it_is_not_the_same_thing_as_declining_to_answer():
    """Different test, different purpose. She answered, and answered well."""
    assert not is_non_answer(HER_ANSWER)


# --- the report ------------------------------------------------------------

def _quotes(html: str) -> list[str]:
    return re.findall(r'<div class="quote-a">&ldquo;(.*?)&rdquo;</div>', html, re.S)


def test_the_mismatched_pair_is_no_longer_quoted_as_a_strength():
    html = _working([{"question": THE_QUESTION, "answer": HER_ANSWER,
                        "category": "Idea & Validation"}])
    assert _quotes(html) == []


def test_the_next_green_answer_takes_the_slot_instead():
    """Skipping it must not cost the founder their evidence section."""
    html = _working([
        {"question": THE_QUESTION, "answer": HER_ANSWER, "category": "Idea & Validation"},
        {"question": "Has anyone else told you this problem is real?",
         "answer": A_GOOD_ANSWER, "category": "Idea & Validation"},
    ])
    quotes = _quotes(html)
    assert len(quotes) == 1
    assert "47 pharmacy owners" in quotes[0]


def test_good_answers_are_still_quoted_untouched():
    """Don't break what works -- the 47-interviews quote was exactly right."""
    html = _working([{"question": "Has anyone else told you this problem is real?",
                        "answer": A_GOOD_ANSWER, "category": "Idea & Validation"}])
    assert "47 pharmacy owners" in _quotes(html)[0]


def test_a_section_with_nothing_left_to_quote_renders_nothing():
    """Rather than a heading over an empty column."""
    assert _working([{"question": THE_QUESTION, "answer": HER_ANSWER}]) == ""
