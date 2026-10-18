"""Report item #10: name the finding once, then refer back to it.

"Every Day Structured Differently" appeared on pages 1, 8, 9, 10 and 12 of one
live report. The honesty behind it was right; the repetition read as padding.

The caveat is NOT what was cut. "not tested yet" stays wherever it qualifies a
finding -- that is the report being honest about how much it knows, and it is
the single best thing in the document.
"""

from __future__ import annotations

from types import SimpleNamespace

from app.api.v1.reports.document import _root_cause, build_report_document
from app.api.v1.reports.narrator import TemplateNarrator, ToneGuidance


_LEAD = "Every Day Structured Differently"
_SECOND = "Routine Equated With Rigidity"


def _causes(n=2):
    rows = [{"label": _LEAD, "name": _LEAD, "rank": 1, "category": "Discipline",
             "confirmation_status": "unconfirmed", "confidence": 0.62},
            {"label": _SECOND, "name": _SECOND, "rank": 2, "category": "Discipline",
             "confirmation_status": "unconfirmed", "confidence": 0.41}]
    return rows[:n]


def _narrative():
    return SimpleNamespace(report_id=1, variant=None, tone_persona=None,
                           unpopulated_sections=(), sections=())


def test_the_finding_is_named_once_in_its_own_section():
    html = _root_cause(_narrative(), _causes(), (), ())
    assert html.count(_LEAD) == 1


def test_the_trail_refers_back_instead_of_restating_the_name():
    html = _root_cause(_narrative(), _causes(), (), ())
    assert "The pattern named above explains most of the rest." in html
    assert "One thing explains most of the rest: " + _LEAD not in html


def test_the_caveat_is_not_what_got_cut():
    html = _root_cause(_narrative(), _causes(), (), ())
    assert "not tested yet" in html


def test_the_grid_of_other_patterns_holds_the_others():
    html = _root_cause(_narrative(), _causes(), (), ())
    assert "What else pointed the same way" in html
    assert _SECOND in html
    assert "the main one" not in html


def test_one_cause_means_no_grid_of_alternatives():
    """A single-card grid headed "what else pointed the same way", holding the
    finding itself, was the fourth appearance of the name."""
    html = _root_cause(_narrative(), _causes(1), (), ())
    assert "What else pointed the same way" not in html
    assert html.count(_LEAD) == 1


def test_the_steps_lead_in_does_not_name_the_pattern_again():
    prose = TemplateNarrator()._why_steps(
        {"root_causes": [_LEAD, _SECOND]}, ToneGuidance(persona="Compass"))
    assert _LEAD not in prose
    assert prose == "These steps are for the pattern your answers pointed to."


def test_a_whole_document_names_the_finding_far_fewer_times():
    """Three mentions at most across the document: the opening summary, the
    finding's own heading, and the "still to check" caveat."""
    html = build_report_document(_narrative(), {
        "top_root_causes": _causes(),
        "business_health_score": {"pillars": []},
        "business_health": {"categories": []},
    })
    assert html.count(_LEAD) <= 3
