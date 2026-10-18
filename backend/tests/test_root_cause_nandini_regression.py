"""The real engine, on the real answer that produced the wrong headline.

tests/test_root_cause_lone_amber.py pins the arithmetic. This one puts the
actual answer through StandardRootCauseEngine.detect() and _focus(), so the
claim "the fix works" rests on the engine's own output rather than on a
reimplementation of its formula.

The case, from a production run on 16 Oct 2026. The founder was asked one
question feeding "Deep Work Never Scheduled":

    "Do you set aside specific time for this idea, or does it only get
     whatever time is left over?"

She answered that she keeps a weekly routine -- Monday shop visits, Friday
write-up, "on paper on my wall" -- and that her co-founder's building time is
the part that is not scheduled: "my time is structured and the building time
isn't."

Amber is a fair reading of that: there IS a real negative in it. What was not
fair is that this one Amber, from one probe, became the headline finding and
was stated back to her as the thing in her way -- in a report that elsewhere
quoted her describing a two-day deep work block.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from app.api.v1.reasoning.engines.root_cause import StandardRootCauseEngine
from app.api.v1.reasoning.schemas import AnswerClassification, CategoryRisk
from app.models.enums import ScoreLabel

D = Decimal

DEEP_WORK_NEVER_SCHEDULED = 976  # root_causes.root_cause_id, seeded
TIME_QUESTION = 90_001           # "Do you set aside specific time for this idea..."


def _context(floor: str):
    """Every branching knob the engine reads, at its shipped value except the
    floor, which is the thing under test."""
    return SimpleNamespace(
        config=SimpleNamespace(
            branching=SimpleNamespace(
                root_cause_min_detection_confidence=D(floor),
                root_cause_max_candidates=8,
                amber_cluster_trigger=3,
            )
        )
    )


def _her_answer(label: ScoreLabel, score: str) -> AnswerClassification:
    return AnswerClassification(
        answer_id=1, question_id=TIME_QUESTION, label=label, score=D(score),
        is_distress_flagged=False,
    )


def _questions():
    return {
        TIME_QUESTION: SimpleNamespace(
            question_id=TIME_QUESTION,
            root_cause_id=DEEP_WORK_NEVER_SCHEDULED,
            category="Founder Psychology",
        )
    }


def _category_risks():
    """Founder Psychology came back weakest in the real run."""
    return [
        CategoryRisk(category="Founder Psychology", raw_score=D("1"), max_score=D("2"),
                     normalised_risk=D("0.5"), is_flagged=True, answers_count=1)
    ]


def _detect(label=ScoreLabel.AMBER, score="1", floor="0.30"):
    engine = StandardRootCauseEngine(repository=None)
    ctx = _context(floor)
    return engine.detect(
        classifications=[_her_answer(label, score)],
        category_risks=_category_risks(),
        questions=_questions(),
        context=ctx,
    )


# --- the engine reproduces the bug at the old floor -------------------------

def test_at_the_old_floor_her_one_amber_became_a_candidate():
    """Proves the bug was real, through the engine, not through my arithmetic."""
    detections = _detect(floor="0.20")
    assert [d.root_cause_id for d in detections] == [DEEP_WORK_NEVER_SCHEDULED]
    assert detections[0].detection_confidence == D("0.2500")


# --- and the fix removes it -------------------------------------------------

def test_at_the_shipped_floor_it_is_dropped():
    assert _detect(floor="0.30") == []


# --- while a genuine signal still gets through ------------------------------

def test_a_clear_red_on_the_same_single_question_still_surfaces():
    """The guard against over-correcting. Had she said "it gets whatever is
    left over", that is a Red, and it must still reach the report."""
    detections = _detect(label=ScoreLabel.RED, score="2", floor="0.30")
    assert [d.root_cause_id for d in detections] == [DEEP_WORK_NEVER_SCHEDULED]
    assert detections[0].detection_confidence == D("0.5000")


def test_a_second_amber_on_another_question_still_surfaces():
    """Two hedges pointing the same way is corroboration, and survives."""
    engine = StandardRootCauseEngine(repository=None)
    second_q = TIME_QUESTION + 1
    questions = _questions()
    questions[second_q] = SimpleNamespace(
        question_id=second_q, root_cause_id=DEEP_WORK_NEVER_SCHEDULED,
        category="Founder Psychology",
    )
    detections = engine.detect(
        classifications=[
            _her_answer(ScoreLabel.AMBER, "1"),
            AnswerClassification(answer_id=2, question_id=second_q,
                                 label=ScoreLabel.AMBER, score=D("1"),
                                 is_distress_flagged=False),
        ],
        category_risks=_category_risks(),
        questions=questions,
        context=_context("0.30"),
    )
    assert [d.root_cause_id for d in detections] == [DEEP_WORK_NEVER_SCHEDULED]
    assert detections[0].detection_confidence == D("0.3333")


# --- and the pre-existing behaviour is unchanged ----------------------------

def test_an_all_green_answer_still_opens_nothing():
    """Had she simply said "yes, I set aside time", nothing should open --
    this worked before the change and must keep working."""
    assert _detect(label=ScoreLabel.GREEN, score="0", floor="0.30") == []
