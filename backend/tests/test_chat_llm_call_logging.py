"""Tests for the chat-path LLM call logging fix.

Live-confirmed bug: `llm_call_log` has always recorded every reasoning-pipeline
call but never a single chat-path call -- a real chat turn (200 OK, real Anthropic
response) left zero new rows even 15 minutes later. This covers the fix:
`record_chat_llm_call` (the logging function itself) and its wiring into
`ChatExecutionService.send_message` (call_logger is invoked with the right
arguments on success and on failure, is optional/backward-compatible, and can
never break the chat turn it's describing even if it raises).
"""

from decimal import Decimal
from datetime import datetime, timedelta, timezone

import pytest

from app.ai_chat import ChatExecutionService, ChatRequest, ContextWindowBuilder, build_conversation_service
from app.ai_chat.execution.llm_call_logging import record_chat_llm_call
from app.api.v1.ally.memory.schemas import MemorySearchRequest
from app.api.v1.ally.context.builder import AllyContextBuilder
from app.api.v1.ally.execution.provider import MockLLMProvider
from app.api.v1.ally.execution.schemas import (
    AIResponse, ExecutionMetadata, ResponseType, TokenUsage,
)
from app.api.v1.ally.execution import build_execution_service
from app.api.v1.ally.kg import InMemoryKnowledgeGraphRepository, build_knowledge_graph_service
from app.api.v1.ally.memory import InMemoryMemoryRepository, build_memory_service
from app.api.v1.ally.prompts.grounding import default_grounded_prompt_manager
from app.api.v1.ally.rag import InMemoryVectorRetrievalRepository, build_retrieval_service
from types import SimpleNamespace
import json

D = Decimal
T0 = datetime(2026, 7, 28, 11, 0, 0, tzinfo=timezone.utc)
ANSWER = "Here is your grounded answer."
VALID_BODY = json.dumps({"content": ANSWER, "response_type": "answer", "confidence": 0.8, "citations": []})


# --- direct tests of record_chat_llm_call -----------------------------------


class FakeSession:
    """Minimal stand-in for a SQLAlchemy Session -- records what was added.

    It carries `info` and `in_transaction` because every write now sets an RLS
    context on its own session, not just the ones that know the founder: the
    policy on llm_call_log refuses an insert from a session with no context at
    all. A double without them is a session the writer cannot use.
    """

    def __init__(self, raise_on_commit=False):
        self.added = []
        self.committed = False
        self.closed = False
        self.info = {}
        self._raise_on_commit = raise_on_commit

    def in_transaction(self):
        return False

    def add(self, row):
        self.added.append(row)

    def commit(self):
        if self._raise_on_commit:
            raise RuntimeError("db down")
        self.committed = True

    def close(self):
        self.closed = True


def _ok_response(provider="anthropic", model="claude-sonnet-5"):
    return AIResponse(
        ok=True, content=ANSWER, response_type=ResponseType.ANSWER.value, confidence=D("0.8"),
        citations=(), token_usage=TokenUsage.of(100, 40),
        metadata=ExecutionMetadata(provider=provider, model=model, temperature=D("0.7"),
                                   max_tokens=800, attempts=1, succeeded=True),
    )


def _failed_response():
    return AIResponse(
        ok=False, content="", response_type="none", confidence=None, citations=(),
        token_usage=TokenUsage(), metadata=None, error="all providers exhausted",
    )


def test_record_chat_llm_call_writes_expected_row_on_success():
    session = FakeSession()
    record_chat_llm_call(
        _ok_response(), founder_id=7, session_id=42, latency_ms=1234,
        session_factory=lambda: session,
    )
    assert session.committed and session.closed
    assert len(session.added) == 1
    row = session.added[0]
    assert row.task == "ally_chat"
    assert row.provider == "anthropic"
    assert row.model_id == "claude-sonnet-5"
    assert row.status == "ok"
    assert row.input_tokens == 100
    assert row.output_tokens == 40
    assert row.latency_ms == 1234
    assert row.founder_id == 7
    assert row.session_id == 42
    assert row.error is None
    # claude-sonnet-5 is in the pricing table -> a real (non-None) estimate.
    assert row.estimated_cost_usd is not None


def test_record_chat_llm_call_writes_error_row_on_failure():
    session = FakeSession()
    record_chat_llm_call(
        _failed_response(), founder_id=7, session_id=None, latency_ms=50,
        session_factory=lambda: session,
    )
    row = session.added[0]
    assert row.status == "error"
    assert row.error == "all providers exhausted"
    assert row.input_tokens is None and row.output_tokens is None
    assert row.estimated_cost_usd is None
    assert row.session_id is None


def test_record_chat_llm_call_unknown_model_gets_no_cost_estimate():
    session = FakeSession()
    record_chat_llm_call(
        # A model no vendor will publish a rate for, so this test stays about
        # fail-soft pricing. Real names were used here twice (gpt-4o-mini, then
        # gpt-5.4-nano) and both got priced, breaking a test about something
        # else each time.
        _ok_response(provider="openai", model="test-unpriced-model-v0"),
        founder_id=1, session_id=1,
        latency_ms=10, session_factory=lambda: session,
    )
    # Not in the pricing table -- estimate_cost returns None rather than
    # guessing or raising. Confirms the fail-soft behaviour this function
    # inherits from services.llm.telemetry.estimate_cost.
    assert session.added[0].estimated_cost_usd is None


def test_record_chat_llm_call_swallows_db_failure_never_raises():
    session = FakeSession(raise_on_commit=True)
    # Must not raise -- telemetry must never break the chat turn it describes.
    record_chat_llm_call(
        _ok_response(), founder_id=1, session_id=1, latency_ms=10,
        session_factory=lambda: session,
    )
    assert session.closed  # cleanup still happens even though commit blew up


def test_record_chat_llm_call_swallows_factory_failure_never_raises():
    def _boom():
        raise RuntimeError("no connection")
    # Must not raise even if getting a session at all fails.
    record_chat_llm_call(_ok_response(), founder_id=1, session_id=1, latency_ms=10, session_factory=_boom)


# --- wiring into ChatExecutionService ----------------------------------------


class WorldContextRepo:
    def get_founder(self, fid):
        return SimpleNamespace(founder_id=fid, full_name="Asha", stage_id=5, industry_mapped_id=3)

    def get_stage(self, sid):
        return SimpleNamespace(stage_name="Growth / Scaling", stage_order=6)

    def get_industry(self, iid):
        return SimpleNamespace(industry_name="SaaS")

    def get_session(self, sid):
        return SimpleNamespace(overall_confidence_score=D("72"), routing_state="validate",
                               distress_mode_triggered=False, session_state="stable")

    def get_latest_active_report(self, fid, session_id=None):
        return None

    def get_detected_root_causes(self, sid):
        return []

    def get_root_causes_by_ids(self, ids):
        return {}

    def get_internal_report(self, sid):
        return None


class FakeClock:
    def __init__(self, start=T0, step=timedelta(seconds=1)):
        self._now, self._step = start, step

    def now(self):
        v = self._now
        self._now += self._step
        return v


def _chat_service(*, call_logger=None, execution=None):
    memory = build_memory_service(InMemoryMemoryRepository(), clock=FakeClock())
    conversations = build_conversation_service(clock=FakeClock())
    retrieval = build_retrieval_service(InMemoryVectorRetrievalRepository([]))
    kg = build_knowledge_graph_service(InMemoryKnowledgeGraphRepository([], []))
    execution = execution or build_execution_service({"mock": MockLLMProvider(content=VALID_BODY)})
    window_builder = ContextWindowBuilder(
        conversation_service=conversations, memory=memory, retrieval=retrieval, knowledge_graph=kg)
    return ChatExecutionService(
        context_builder=AllyContextBuilder(WorldContextRepo()),
        conversation_service=conversations,
        context_window_builder=window_builder,
        prompt_manager=default_grounded_prompt_manager(),
        execution=execution,
        call_logger=call_logger,
        clock=FakeClock(),
    )


def test_call_logger_invoked_on_successful_turn():
    calls = []
    chat = _chat_service(call_logger=lambda ai, **kw: calls.append((ai, kw)))
    resp = chat.send_message(ChatRequest(founder_id=1, message="Why are my margins thin?", session_id=42))
    assert resp.ok
    assert len(calls) == 1
    ai, kw = calls[0]
    assert ai.ok and ai.content == ANSWER
    assert kw["founder_id"] == 1
    assert kw["session_id"] == 42
    assert isinstance(kw["latency_ms"], int) and kw["latency_ms"] >= 0


def test_no_call_logger_is_backward_compatible():
    # Default (call_logger=None) -- unchanged behaviour from before this fix,
    # must not error just because nothing was passed.
    chat = _chat_service(call_logger=None)
    resp = chat.send_message(ChatRequest(founder_id=1, message="Hello", session_id=1))
    assert resp.ok


def test_raising_call_logger_never_breaks_the_chat_turn():
    def _boom(ai, **kw):
        raise RuntimeError("logging exploded")
    chat = _chat_service(call_logger=_boom)
    resp = chat.send_message(ChatRequest(founder_id=1, message="Hello", session_id=1))
    # The chat turn must still succeed -- telemetry failing is never the
    # founder's problem. This is the whole point of the fail-open wrapping
    # around self.call_logger(...) in send_message.
    assert resp.ok
    assert resp.answer == ANSWER


# --- wiring the memory-write fix ---------------------------------------------


def _chat_service_with_memory(*, memory):
    conversations = build_conversation_service(clock=FakeClock())
    retrieval = build_retrieval_service(InMemoryVectorRetrievalRepository([]))
    kg = build_knowledge_graph_service(InMemoryKnowledgeGraphRepository([], []))
    execution = build_execution_service({"mock": MockLLMProvider(content=VALID_BODY)})
    window_builder = ContextWindowBuilder(
        conversation_service=conversations, memory=memory, retrieval=retrieval, knowledge_graph=kg)
    return ChatExecutionService(
        context_builder=AllyContextBuilder(WorldContextRepo()),
        conversation_service=conversations,
        context_window_builder=window_builder,
        prompt_manager=default_grounded_prompt_manager(),
        execution=execution,
        memory=memory,
        clock=FakeClock(),
    )


def test_a_chat_turn_never_copies_the_message_into_founder_memory():
    # Day 3 (MEMORY_CONTRACT.md D-30): the old behaviour this file used to
    # assert -- every founder message stored verbatim as WORKING memory -- is
    # exactly what the memory contract forbids. Raw chat stays in its
    # conversation; founder_memory gets nothing from a chat turn.
    memory = build_memory_service(InMemoryMemoryRepository(), clock=FakeClock())
    chat = _chat_service_with_memory(memory=memory)
    resp = chat.send_message(ChatRequest(
        founder_id=1, message="Why do my margins stay flat while revenue grows?", session_id=42))
    assert resp.ok
    found = memory.search(MemorySearchRequest(founder_id=1, include_expired=True,
                                              include_archived=True)).items
    assert found == ()


def test_no_memory_service_is_backward_compatible():
    # Default (memory=None passed explicitly via the plain _chat_service helper,
    # which is what every existing caller/test in this file already does) --
    # must not error just because nothing was passed.
    chat = _chat_service(call_logger=None)
    resp = chat.send_message(ChatRequest(founder_id=1, message="Hello", session_id=1))
    assert resp.ok


def test_raising_memory_store_never_breaks_the_chat_turn():
    class BoomMemory:
        def store(self, *a, **k):
            raise RuntimeError("memory store exploded")

    chat = _chat_service_with_memory(memory=BoomMemory())
    resp = chat.send_message(ChatRequest(founder_id=1, message="Hello", session_id=1))
    # Same fail-open guarantee as call_logger: a broken memory write must never
    # surface as a broken chat turn.
    assert resp.ok
    assert resp.answer == ANSWER


def test_no_memory_is_written_when_ai_execution_fails_either():
    # Formerly asserted the raw write happened even on failure; now no path
    # writes raw chat to memory, success or not.
    from app.api.v1.ally.execution.provider import LLMProvider as _LLMProvider

    class FailingProvider(_LLMProvider):
        def generate(self, request):
            raise RuntimeError("boom")

        def health(self):
            from app.api.v1.ally.execution.schemas import ProviderHealth
            return ProviderHealth(healthy=False, detail="down")

        def metadata(self):
            from app.api.v1.ally.execution.schemas import ProviderMetadata
            return ProviderMetadata(name="failing", models=("x",))

    memory = build_memory_service(InMemoryMemoryRepository(), clock=FakeClock())
    execution = build_execution_service({"mock": FailingProvider()})
    chat = _chat_service_with_memory(memory=memory)
    chat.execution = execution
    resp = chat.send_message(ChatRequest(founder_id=1, message="This will fail", session_id=1))
    assert not resp.ok
    found = memory.search(MemorySearchRequest(founder_id=1, include_expired=True,
                                              include_archived=True)).items
    assert found == ()


def test_chat_telemetry_applies_founder_rls_context():
    session = FakeSession()
    founder_uuid = "22222222-2222-2222-2222-222222222222"

    record_chat_llm_call(
        _ok_response(),
        founder_id=7,
        founder_uuid=founder_uuid,
        session_id=42,
        latency_ms=123,
        session_factory=lambda: session,
    )

    assert session.info["current_founder_uuid"] == founder_uuid
    assert session.added[0].founder_id == 7


# --- cache counters reach the log row ----------------------------------------

def test_a_cached_chat_turn_records_the_whole_prompt_not_the_remainder():
    """THE POINT of carrying these through. With a cache in play Anthropic
    reports `input_tokens` as the uncached remainder, so the row must keep the
    cached part too -- otherwise the Usage page reads a 1,920-token prompt as
    120 tokens and a working cache looks like founders typing less."""
    session = FakeSession()
    response = AIResponse(
        ok=True, content=ANSWER, response_type=ResponseType.ANSWER.value,
        confidence=D("0.8"), citations=(),
        token_usage=TokenUsage.of(120, 40, cache_read=1800, cache_write=0),
        metadata=ExecutionMetadata(provider="anthropic", model="claude-sonnet-5",
                                   temperature=D("0.7"), max_tokens=800,
                                   attempts=1, succeeded=True),
    )

    record_chat_llm_call(response, founder_id=7, session_id=1, latency_ms=10,
                         session_factory=lambda: session)

    row = session.added[0]
    assert row.input_tokens == 120
    assert row.cache_read_tokens == 1800
    assert row.cache_write_tokens == 0


def test_a_cached_chat_turn_is_priced_with_the_cache_rate():
    """A cache read costs a tenth of the input rate on Anthropic. Pricing the
    row from `input_tokens` alone would undercharge the turn by the whole
    cached prefix -- which is the part caching exists to make cheap, not
    free."""
    session = FakeSession()
    cached = AIResponse(
        ok=True, content=ANSWER, response_type=ResponseType.ANSWER.value,
        confidence=D("0.8"), citations=(),
        token_usage=TokenUsage.of(0, 0, cache_read=1_000_000),
        metadata=ExecutionMetadata(provider="anthropic", model="claude-sonnet-5",
                                   temperature=D("0.7"), max_tokens=800,
                                   attempts=1, succeeded=True),
    )

    record_chat_llm_call(cached, founder_id=7, session_id=1, latency_ms=10,
                         session_factory=lambda: session)

    # A million cached input tokens of Sonnet 5: $2/M input, a tenth cached.
    assert float(session.added[0].estimated_cost_usd) == pytest.approx(0.20)


def test_an_uncached_chat_turn_is_priced_exactly_as_before():
    """Every turn today. The cache arguments default to None, so nothing about
    an ordinary turn's cost changes."""
    session = FakeSession()
    record_chat_llm_call(_ok_response(), founder_id=7, session_id=1, latency_ms=10,
                         session_factory=lambda: session)

    row = session.added[0]
    assert row.cache_read_tokens is None and row.cache_write_tokens is None
    # 100 in / 40 out of Sonnet 5 at $2/$10 per million.
    assert float(row.estimated_cost_usd) == pytest.approx(
        100 * 2.0 / 1_000_000 + 40 * 10.0 / 1_000_000
    )
