"""LLM task->model routing + per-call telemetry -- hermetic (no DB, no network)."""

import asyncio
from decimal import Decimal

import pytest

from app.services.llm.base import (
    LLMConfigurationError,
    LLMMessage,
    LLMProviderError,
    LLMRequest,
    LLMResponse,
    LLMRole,
    LLMUsage,
)
from app.services.llm.router import LLMTask, resolve_task_model
from app.services.llm.telemetry import LoggingLLMProvider, estimate_cost

REQ = LLMRequest(messages=(LLMMessage(role=LLMRole.USER, content="hi"),))


# --- pricing ----------------------------------------------------------------

def test_estimate_cost_sonnet():
    # (1000*2 + 1000*10) / 1e6 = 0.012
    #
    # Was 0.018, from a recorded rate of $3/$15. Anthropic's pricing page states
    # the $2/$10 launch pricing "is now the standard price" and the increase to
    # $3/$15 "will not occur", so the rate -- and this -- were corrected.
    assert estimate_cost("claude-sonnet-5", 1000, 1000) == Decimal("0.012")


def test_estimate_cost_unknown_or_missing_tokens_is_none():
    assert estimate_cost("no-such-model", 1, 1) is None
    assert estimate_cost("claude-sonnet-5", None, 5) is None


# --- router -----------------------------------------------------------------

class _Result:
    def __init__(self, v): self._v = v
    def scalar_one_or_none(self): return self._v


class _FakeDB:
    """`info` and `in_transaction` are not decoration: every telemetry write
    now sets an RLS context on its own session (the policy on llm_call_log
    refuses a context-less insert), so a session double without them is one the
    writer cannot use."""

    def __init__(self, row): self._row = row; self.added = []; self.info = {}
    def execute(self, stmt): return _Result(self._row)
    def add(self, obj): self.added.append(obj)
    def commit(self): pass
    def close(self): pass
    def in_transaction(self): return False


class _Row:
    provider = "anthropic"
    model_id = "claude-sonnet-5"


def test_resolve_task_model_ok():
    tm = resolve_task_model(_FakeDB(_Row()), LLMTask.REPORT_NARRATIVE)
    assert tm.provider == "anthropic" and tm.model_id == "claude-sonnet-5"


def test_resolve_task_model_missing_raises():
    with pytest.raises(LLMConfigurationError):
        resolve_task_model(_FakeDB(None), "unmapped_task")


def test_every_task_is_registered_in_the_enum():
    """ALL is what seeds model_task_routing, so a task missing from it has no
    active routing row and raises at first use rather than falling back."""
    assert set(LLMTask.ALL) == {
        "answer_interpretation", "next_question_selection", "distress_detection",
        "diagnosis_reasoning", "answer_consistency", "archetype_assignment",
        "report_narrative", "first_impression",
        "founder_dna_dimension_resolution",
        # The help bot's two calls. Their routing rows are seeded by migration
        # c8e3a41f7b52; if you add a task here, add the row there too.
        "support_routing", "support_answer",
        # The nightly personalised quote. Its routing row is seeded by migration
        # b4f2a91c7e63, same rule as the two above. Added to LLMTask.ALL with
        # that feature and missed here, so this assertion described the enum as
        # it was before daily quotes existed.
        "daily_quote_selection",
        # How to carry out a next step the intervention library covers with no
        # method. Routing row seeded by migration a3d7f19c5e84, same rule again.
        "action_plan_method",
    }


# --- telemetry wrapper ------------------------------------------------------

class _FakeProvider:
    name = "fake"
    def __init__(self, resp=None, err=None): self._resp, self._err = resp, err
    async def generate(self, req):
        if self._err: raise self._err
        return self._resp


def _wrap(inner, db):
    return LoggingLLMProvider(inner, task="t", provider="anthropic", model_id="claude-sonnet-5",
                              founder_id=42, session_id=7, session_factory=lambda: db)


def test_ok_call_logs_row_with_cost():
    db = _FakeDB(None)
    resp = LLMResponse(text="ok", model="claude-sonnet-5", provider="anthropic",
                       usage=LLMUsage(input_tokens=1000, output_tokens=1000))
    out = asyncio.run(_wrap(_FakeProvider(resp=resp), db).generate(REQ))
    assert out.text == "ok"
    assert len(db.added) == 1
    row = db.added[0]
    assert row.status == "ok" and row.input_tokens == 1000 and row.output_tokens == 1000
    assert row.estimated_cost_usd == Decimal("0.012")   # $2/$10 per MTok
    assert row.founder_id == 42 and row.session_id == 7 and row.latency_ms is not None


def test_error_call_logs_error_and_reraises():
    db = _FakeDB(None)
    with pytest.raises(LLMProviderError):
        asyncio.run(_wrap(_FakeProvider(err=LLMProviderError("boom")), db).generate(REQ))
    assert len(db.added) == 1 and db.added[0].status == "error" and db.added[0].estimated_cost_usd is None


def test_logging_failure_never_breaks_the_call():
    class _BadDB(_FakeDB):
        def add(self, obj): raise RuntimeError("db down")
    resp = LLMResponse(text="ok", model="m", provider="anthropic",
                       usage=LLMUsage(input_tokens=1, output_tokens=1))
    out = asyncio.run(_wrap(_FakeProvider(resp=resp), _BadDB(None)).generate(REQ))
    assert out.text == "ok"  # telemetry failure swallowed


def test_reasoning_telemetry_applies_founder_rls_context():
    db = _FakeDB(None)
    founder_uuid = "11111111-1111-1111-1111-111111111111"

    resp = LLMResponse(
        text="ok",
        model="claude-sonnet-5",
        provider="anthropic",
        usage=LLMUsage(input_tokens=10, output_tokens=5),
    )

    wrapped = LoggingLLMProvider(
        _FakeProvider(resp=resp),
        task="archetype_assignment",
        provider="anthropic",
        model_id="claude-sonnet-5",
        founder_id=42,
        founder_uuid=founder_uuid,
        session_id=7,
        session_factory=lambda: db,
    )

    asyncio.run(wrapped.generate(REQ))

    assert db.info["current_founder_uuid"] == founder_uuid
    assert db.added[0].founder_id == 42


def test_provider_for_task_propagates_founder_identity(monkeypatch):
    from app.services.llm import tasks as tasks_module
    from app.services.llm.router import TaskModel

    founder_uuid = "33333333-3333-3333-3333-333333333333"

    class FounderResult:
        def scalar_one_or_none(self):
            return 42

    class FounderDB:
        info = {"current_founder_uuid": founder_uuid}

        def execute(self, stmt):
            return FounderResult()

    base = _FakeProvider()

    monkeypatch.setattr(
        tasks_module,
        "resolve_task_model",
        lambda db, task: TaskModel(
            task=task,
            provider="anthropic",
            model_id="claude-sonnet-5",
        ),
    )
    monkeypatch.setattr(
        tasks_module,
        "get_provider",
        lambda provider: base,
    )

    wrapped = tasks_module.provider_for_task(
        FounderDB(),
        LLMTask.ARCHETYPE_ASSIGNMENT,
    )

    assert wrapped._founder_id == 42
    assert wrapped._founder_uuid == founder_uuid


# --- what a call was for, vs which row routed it -----------------------------

def test_a_job_can_be_logged_under_its_own_name_while_sharing_a_routing_row(monkeypatch):
    """Four jobs share the `diagnosis_reasoning` routing row -- each for a
    reason (a new routing key has to be seeded before it resolves). The spend
    report groups by the LOGGED name, so sharing the row meant they arrived as
    one line and it could not say which of them was spending."""
    from app.services.llm import tasks as tasks_module
    from app.services.llm.router import LLMJob, TaskModel

    routed = []

    def _resolve(db, task):
        routed.append(task)
        return TaskModel(task=task, provider="anthropic", model_id="claude-sonnet-5")

    monkeypatch.setattr(tasks_module, "resolve_task_model", _resolve)
    monkeypatch.setattr(tasks_module, "get_provider", lambda provider: _FakeProvider())

    wrapped = tasks_module.provider_for_task(
        _FakeDB(None), LLMTask.DIAGNOSIS_REASONING,
        logged_as=LLMJob.STAGE_INFERENCE,
    )

    # Routed by the shared row...
    assert routed == [LLMTask.DIAGNOSIS_REASONING]
    # ...and recorded as the job it actually was.
    assert wrapped._task == "stage_inference"


def test_without_a_label_a_call_is_logged_under_its_routing_task(monkeypatch):
    """Every existing caller keeps its current behaviour."""
    from app.services.llm import tasks as tasks_module
    from app.services.llm.router import TaskModel

    monkeypatch.setattr(tasks_module, "resolve_task_model",
                        lambda db, task: TaskModel(task=task, provider="anthropic",
                                                   model_id="claude-sonnet-5"))
    monkeypatch.setattr(tasks_module, "get_provider", lambda provider: _FakeProvider())

    wrapped = tasks_module.provider_for_task(_FakeDB(None), LLMTask.REPORT_NARRATIVE)

    assert wrapped._task == LLMTask.REPORT_NARRATIVE


def test_log_labels_are_not_routing_tasks():
    """LLMTask.ALL is what seeds model_task_routing. A label added there would
    demand a routing row that is not supposed to exist -- and the four jobs
    these name resolve through `diagnosis_reasoning` on purpose."""
    from app.services.llm.router import LLMJob

    assert not set(LLMJob.ALL) & set(LLMTask.ALL)
