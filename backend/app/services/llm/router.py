"""Task -> model resolution, read from the DB (`model_task_routing`).

Which model serves which task is DATA, not a code constant: changing it is an
UPDATE, not a deploy (same principle as scoring_rules). Engine code asks for a
task by name and never names a model or provider.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.llm import ModelTaskRouting
from app.services.llm.base import LLMConfigurationError


# Canonical task names. Engines reference these -- never a model string.
class LLMTask:
    ANSWER_INTERPRETATION = "answer_interpretation"
    NEXT_QUESTION_SELECTION = "next_question_selection"
    DISTRESS_DETECTION = "distress_detection"
    DIAGNOSIS_REASONING = "diagnosis_reasoning"
    ANSWER_CONSISTENCY = "answer_consistency"
    ARCHETYPE_ASSIGNMENT = "archetype_assignment"
    REPORT_NARRATIVE = "report_narrative"
    FIRST_IMPRESSION = "first_impression"
    FOUNDER_DNA_DIMENSION_RESOLUTION = "founder_dna_dimension_resolution"

    #: The help bot's two calls: pick which published answers fit the founder's
    #: question, then write a reply from ONLY those answers. Deliberately its own
    #: task rather than reusing a chat one -- it answers questions about the
    #: PRODUCT from approved content, never about the founder's business, so it
    #: wants different wiring and may want a cheaper model later.
    SUPPORT_ROUTING = "support_routing"
    SUPPORT_ANSWER = "support_answer"

    #: Choosing which two of a founder's shortlisted dashboard lines they see
    #: today. Its own task because it is the cheapest judgement in the product
    #: -- pick one of forty pre-written sentences -- and is routed to a small
    #: model accordingly, rather than inheriting a frontier one from a
    #: neighbouring task.
    DAILY_QUOTE_SELECTION = "daily_quote_selection"

    #: How to carry out a next step the intervention library has no method for
    #: -- the Recommendations page's gap filler. Its own task because it writes
    #: short method names and one-line briefs from a single step and nothing
    #: else: no founder answers, no root causes, no report. The cheapest useful
    #: judgement after the quote pick, and routed on its own merits rather than
    #: inheriting the report narrator's model.
    ACTION_PLAN_METHOD = "action_plan_method"

    ALL = (
        ANSWER_INTERPRETATION, NEXT_QUESTION_SELECTION, DISTRESS_DETECTION,
        DIAGNOSIS_REASONING, ANSWER_CONSISTENCY, ARCHETYPE_ASSIGNMENT, REPORT_NARRATIVE,
        FIRST_IMPRESSION, FOUNDER_DNA_DIMENSION_RESOLUTION,
        SUPPORT_ROUTING, SUPPORT_ANSWER, DAILY_QUOTE_SELECTION,
        ACTION_PLAN_METHOD,
    )


class LLMJob:
    """What a call was FOR, as written to `llm_call_log.task`.

    NOT the same thing as LLMTask, which is the ROUTING key -- the name of a
    `model_task_routing` row that says which model answers. Four different jobs
    share the `diagnosis_reasoning` routing row, each deliberately (see
    build_stage_detector and its neighbours in reasoning/deps.py: a new routing
    key has to have a row seeded before it resolves, so introducing one there
    would make the feature fail for a reason unrelated to what it does).

    The cost of that sharing landed on the spend report, which groups by this
    column: four jobs with different prompts, different sizes and different
    switches showed up as one line called "Working out the diagnosis", so
    "which of these is spending the money" had no answer. These labels are what
    the row says it was for, while routing stays exactly where it was.

    DELIBERATELY NOT IN `LLMTask.ALL`: that tuple is what seeds
    model_task_routing, and these have no row of their own on purpose.
    """

    #: Advice for a root cause the intervention library does not cover.
    RECOMMENDATION_FALLBACK = "recommendation_fallback"
    #: Filling the empty half of the free report's 3+3 plan.
    ACTION_PLAN_BALANCE = "action_plan_balance"
    #: Reviewing a whole session's grades once it is finished.
    SESSION_CALIBRATION = "session_calibration"
    #: Inferring the founder's stage when they did not declare one.
    STAGE_INFERENCE = "stage_inference"

    ALL = (RECOMMENDATION_FALLBACK, ACTION_PLAN_BALANCE, SESSION_CALIBRATION,
           STAGE_INFERENCE)


@dataclass(frozen=True)
class TaskModel:
    task: str
    provider: str
    model_id: str


def resolve_task_model(db: Session, task: str) -> TaskModel:
    """The active provider+model for `task`. Fails loudly if unmapped -- a task
    with no routing row is a misconfiguration, not a silent default."""
    row = db.execute(
        select(ModelTaskRouting).where(
            ModelTaskRouting.task == task, ModelTaskRouting.is_active.is_(True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise LLMConfigurationError(
            f"No active model routing for task {task!r}. Seed model_task_routing."
        )
    return TaskModel(task=task, provider=row.provider, model_id=row.model_id)
