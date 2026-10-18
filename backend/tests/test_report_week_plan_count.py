"""Report item #8: the number beside the plan is the number in the plan.

Live, the two-week plan showed one action in Week 1 and one in Week 2, with
"6 / Actions to start in the next two weeks" printed directly beneath. Two
lists: the cards came from insights["next_steps"], the count from the
narrative's 3+3 plan. Nothing kept them in step because nothing connected them.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

from app.api.v1.reports.document import _roadmap, build_report_document


def _plan(confirm, solve=()):
    return SimpleNamespace(
        report_id=1, variant=None, tone_persona=None,
        unpopulated_sections=(),
        sections=(SimpleNamespace(
            key="priority_actions", heading="Priority actions", prose="",
            facts={"confirm_actions": [{"next_actions": list(confirm)}],
                   "solve_actions": [{"next_actions": list(solve)}]},
        ),),
    )


def _road_items(html: str) -> list[str]:
    block = html.split('<div class="road">')[1].split("</div></div>")[0]
    return re.findall(r"<li>(.*?)</li>", block)


_CONFIRM = ["Ten shop visits before any model work.",
            "Ask five owners what they would pay.",
            "Name an owner for compliance."]
_SOLVE = ["Stop writing new spec versions.",
          "Assign compliance by Friday.",
          "Zero hours on the financial model."]


def test_the_count_matches_the_actions_on_the_cards():
    html = build_report_document(_plan(_CONFIRM, _SOLVE), {})
    items = _road_items(html)
    assert len(items) == 6
    stat = re.search(r'stat-num">(\d+)</span>'
                     r'<span class="stat-label">Actions to start', html)
    assert stat and stat.group(1) == "6"


def test_every_planned_action_is_on_a_week():
    html = build_report_document(_plan(_CONFIRM, _SOLVE), {})
    items = _road_items(html)
    for line in _CONFIRM + _SOLVE:
        assert line in items


def test_the_cards_no_longer_come_from_a_different_list():
    """next_steps used to drive the weeks while the plan drove the count."""
    html = build_report_document(
        _plan(_CONFIRM, _SOLVE), {"next_steps": ["Something else entirely."]})
    assert "Something else entirely." not in html
    assert len(_road_items(html)) == 6


def test_a_report_with_no_plan_still_gets_its_weeks_from_next_steps():
    """An older snapshot that predates the 3+3 plan keeps its roadmap."""
    narrative = SimpleNamespace(report_id=1, variant=None, tone_persona=None,
                                unpopulated_sections=(), sections=())
    html = build_report_document(narrative, {"next_steps": ["Call ten owners.",
                                                            "Draft the pricing."]})
    items = _road_items(html)
    assert items == ["Call ten owners.", "Draft the pricing."]
    stat = re.search(r'stat-num">(\d+)</span>'
                     r'<span class="stat-label">Actions to start', html)
    assert stat and stat.group(1) == "2"


def test_no_step_is_dropped_without_saying_so():
    """A plan of ten put six on the page and lost four silently."""
    steps = [f"Step {i}." for i in range(1, 11)]
    html = _roadmap(steps, ())
    for step in steps:
        assert step in html


def test_the_plan_is_split_across_both_weeks():
    html = _roadmap([f"Step {i}." for i in range(1, 7)], ())
    assert "Week 1" in html and "Week 2" in html
    assert html.index("Step 1.") < html.index("Week 2") < html.index("Step 6.")


def test_an_empty_plan_renders_no_roadmap_and_no_count():
    assert _roadmap([], (("6", "Actions to start in the next two weeks"),)) == ""
