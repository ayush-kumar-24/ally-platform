"""Report item #7: Founder DNA is a report, not a transcript.

The section printed, per dimension, the read AND every question with every
answer under it -- "we asked X, you said Y", a dozen times over. The founder
had finished answering those questions minutes earlier. A page that reads the
session back to them is a record, not a reading.

Where there is a read, the card now carries the read and ONE short quote. The
question/answer pairing stays for cards with no read, where a bare answer
("The bridge", "Monday") means nothing without the question over it -- that was
its own live defect and it is not being traded away for this one.
"""

from __future__ import annotations

from app.api.v1.reports.document import _facts_html


_Q = [
    "Tell me about the last time someone on your team crossed a line you care about.",
    "What did you do about it?",
    "Would you do the same again?",
]
_A = [
    "A sales manager gave nine percent away without asking me first, and he had "
    "done it twice before with smaller accounts that year.",
    "I took the account back.",
    "Yes.",
]
_READ = "You mind more about the promise than the quarter."


def _html(**over):
    facts = {
        "core_values": list(_A),
        "_reads": {"core_values": _READ},
        "_questions": {"core_values": list(_Q)},
    }
    facts.update(over)
    return _facts_html(facts)


def test_the_questions_are_not_read_back_to_the_founder():
    html = _html()
    for question in _Q:
        assert question not in html


def test_the_read_leads_and_one_quote_backs_it_up():
    html = _html()
    assert _READ in html
    assert html.index(_READ) < html.index("In your words")
    assert "A sales manager gave nine percent away" in html


def test_only_one_answer_is_quoted():
    html = _html()
    assert html.count("In your words") == 1
    assert "I took the account back." not in html
    assert "fact-quote" in html


def test_the_answer_with_the_substance_is_the_one_quoted():
    """The short answers in a dimension are bare replies; the long one is where
    the founder said why. Order in the list must not decide it."""
    html = _html(core_values=["Yes.", "The bridge.",
                              "Because the clinic loses a patient every time the "
                              "front desk cannot find a file, and that is the "
                              "whole business."])
    assert "the clinic loses a patient" in html
    assert "The bridge." not in html


def test_a_long_quote_is_trimmed_not_printed_whole():
    essay = ("I care about this because " + "there is a great deal more to say "
             "about it and I will keep saying it " * 6)
    html = _html(core_values=[essay])
    assert essay not in html
    assert "I care about this because" in html


# --- what must keep working --------------------------------------------------

def test_a_card_with_no_read_still_shows_the_question():
    """The live "Core Motivation: The bridge" defect. A bare answer with no
    read needs its question or it says nothing."""
    html = _facts_html({
        "core_motivation": ["The bridge."],
        "_questions": {"core_motivation": ["A trophy on a shelf, or a bridge "
                                           "people still cross in fifty years?"]},
    })
    assert "or a bridge people still cross" in html
    assert "The bridge." in html


def test_a_read_with_no_quotable_answer_still_renders_its_evidence():
    """A dimension stored as a dict rather than a list of answers: the read is
    real, so the card stays, falling back to the generic rendering."""
    html = _facts_html({
        "archetype": {"name": "The Builder"},
        "_reads": {"archetype": "You build before you pitch."},
    })
    assert "You build before you pitch." in html
    assert "The Builder" in html
