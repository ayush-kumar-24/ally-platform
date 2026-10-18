"""Report item #9: the lines from her own answers lead, not the library's.

Live, round one read "Fix three daily anchors" and "Protect the first hour
from messages". The three lines that actually came from what she said --
"stop writing new spec versions until five owners have used the current one",
"assign compliance to a named person by Friday", "zero hours on the financial
model until ten shop visits" -- sat in round two, under "Once those come back".

Why it happened: every line is ranked by the rank of the root cause it serves.
The curated library covers the top-ranked causes, so the authored lines serve
the lower-ranked ones and sort beneath. Right for causes, wrong for this page.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

from app.api.v1.reports.document import (
    _answer_derived, _specific_first, _three_steps, build_report_document,
)


_GENERIC = ["Fix three daily anchors.", "Protect the first hour from messages."]
_SPECIFIC = ["Stop writing new spec versions until five owners have used the current one.",
             "Assign compliance to a named person by Friday.",
             "Zero hours on the financial model until ten shop visits."]


def _narrative(*, flag_specific=True):
    groups = [{"next_actions": list(_GENERIC), "priority": 1,
               "from_your_answers": False},
              {"next_actions": list(_SPECIFIC), "priority": 4,
               "from_your_answers": flag_specific}]
    return SimpleNamespace(
        report_id=1, variant=None, tone_persona=None, unpopulated_sections=(),
        sections=(SimpleNamespace(
            key="priority_actions", heading="Priority actions", prose="",
            facts={"confirm_actions": groups, "solve_actions": []},
        ),),
    )


def test_the_answer_derived_lines_are_the_numbered_steps():
    headline, rest = _three_steps(_GENERIC + _SPECIFIC, [],
                                  frozenset(_SPECIFIC))
    assert [line for line, _kind in headline] == _SPECIFIC
    assert [line for line, _kind in rest] == _GENERIC


def test_the_generic_lines_are_not_dropped_only_moved():
    html = build_report_document(_narrative(), {})
    for line in _GENERIC + _SPECIFIC:
        assert line in html


def test_round_two_is_where_the_library_lines_land():
    html = build_report_document(_narrative(), {})
    assert "Once those come back" in html
    assert html.index(_SPECIFIC[0]) < html.index("Once those come back")
    assert html.index("Once those come back") < html.index(_GENERIC[0])


def test_week_one_holds_the_same_three_lines_as_the_numbered_steps():
    html = build_report_document(_narrative(), {})
    road = html.split('<div class="road">')[1]
    week2 = road.index("Week 2")
    for line in _SPECIFIC:
        assert 0 < road.index(line) < week2


def test_the_flag_is_read_off_the_narrative():
    assert _answer_derived(_narrative()) == frozenset(_SPECIFIC)
    assert _answer_derived(_narrative(flag_specific=False)) == frozenset()


# --- what must keep working --------------------------------------------------

def test_an_older_report_keeps_the_order_it_had():
    """No flag on the snapshot means no reshuffle on a guess."""
    html = build_report_document(_narrative(flag_specific=False), {})
    assert html.index(_GENERIC[0]) < html.index(_SPECIFIC[0])


def test_nothing_is_re_ranked_inside_either_group():
    lines = ["a", "b", "c", "d"]
    assert _specific_first(lines, frozenset({"c", "b"})) == ["b", "c", "a", "d"]
    assert _specific_first(lines, frozenset()) == lines


def test_the_confirm_solve_split_still_decides_the_mix():
    """Two confirm, one solve, as before -- specificity reorders WITHIN a half,
    it does not collapse the halves together."""
    headline, _rest = _three_steps(["c1", "c2", "c3"], ["s1", "s2"],
                                   frozenset({"c3"}))
    assert [line for line, _k in headline] == ["c3", "c1", "s1"]
    assert [kind for _l, kind in headline] == ["Confirm", "Confirm", "Solve"]
