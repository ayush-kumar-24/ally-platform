"""The pillar percentages have to account for themselves.

Each bar prints the pillar's share of the whole readiness model -- six pillars
summing to 100. Unscored pillars are dropped from the bars, which is right: a
bandless row reads as a pillar that failed rather than one the stage never put
in scope.

What was wrong is what the dropping left behind. A real report showed
25 + 20 + 15 + 10 = 70% and said nothing about the missing 30, which was
Revenue Maturity and Team & Leadership. A founder who adds the numbers up finds
a gap with no explanation, and the natural reading of an unexplained gap is
that something went wrong.
"""

from __future__ import annotations

import re

from app.api.v1.reports.document import _standing


def _note(html: str) -> str | None:
    m = re.search(r'<p class="muted">(.*?)</p>', html, re.S)
    return re.sub(r"&mdash;", "--", m.group(1)) if m else None


def _nandinis_pillars():
    """The exact set from the 16 Oct run."""
    return [
        {"pillar_name": "Founder Readiness", "weight": 25, "score": 20},
        {"pillar_name": "Strategic Clarity", "weight": 10, "score": 25},
        {"pillar_name": "Product & Execution", "weight": 15, "score": 55},
        {"pillar_name": "Market Clarity", "weight": 20, "score": 80},
        {"pillar_name": "Revenue Maturity", "weight": 20, "score": None,
         "not_assessed_reason": "stage"},
        {"pillar_name": "Team & Leadership", "weight": 10, "score": None,
         "not_assessed_reason": "solo"},
    ]


# --- the regression --------------------------------------------------------

def test_the_shortfall_is_stated_not_left_for_the_reader_to_find():
    note = _note(_standing(_nandinis_pillars(), bands={}))
    assert note is not None, "70% was shown with nothing accounting for the other 30"
    assert "70%" in note and "30%" in note


def test_both_missing_pillars_are_named():
    note = _note(_standing(_nandinis_pillars(), bands={}))
    assert "Revenue Maturity" in note
    assert "Team & Leadership" in note


def test_each_one_says_why_it_was_not_scored():
    note = _note(_standing(_nandinis_pillars(), bands={}))
    assert "not part of the picture at your stage" in note   # stage
    assert "you are solo" in note                            # solo


def test_it_says_the_gap_is_not_a_failure():
    """The reason the note exists at all: an unexplained gap reads as a fault."""
    note = _note(_standing(_nandinis_pillars(), bands={}))
    assert "not counted for or against you" in note


# --- it must stay quiet when there is nothing to explain --------------------

def test_a_complete_report_gains_no_note():
    pillars = [dict(p, score=50, not_assessed_reason=None)
               for p in _nandinis_pillars()]
    assert _note(_standing(pillars, bands={})) is None


def test_a_thin_session_says_so_in_its_own_words():
    pillars = _nandinis_pillars()
    pillars[-1] = dict(pillars[-1], not_assessed_reason="thin")
    note = _note(_standing(pillars, bands={}))
    assert "too few answers this time" in note


def test_an_unrecognised_reason_still_gets_a_plain_sentence():
    """A reason string the words map does not know must not render blank."""
    pillars = _nandinis_pillars()
    pillars[-1] = dict(pillars[-1], not_assessed_reason="something_new")
    note = _note(_standing(pillars, bands={}))
    assert "not scored this time" in note


# --- what must not change --------------------------------------------------

def test_unscored_pillars_still_do_not_get_a_bar():
    """Dropping them from the bars was correct and stays."""
    html = _standing(_nandinis_pillars(), bands={})
    bars = html.split('<p class="muted">')[0]
    assert "Revenue Maturity" not in bars
    assert "Team & Leadership" not in bars


def test_the_count_still_describes_what_is_on_the_page():
    html = _standing(_nandinis_pillars(), bands={})
    assert "Four areas of your business" in html
