"""Telemetry rows land under the real RLS policies, as the runtime role.

WHY THIS FILE EXISTS. `llm_call_log` is in the founder-isolation set
(d91c6e4b72aa), and both writers open their own fresh session, which carries no
context. On RDS -- where `ally_app` is subject to RLS -- that meant every call
we could not name a founder for was REFUSED by WITH CHECK and then swallowed by
the never-break-the-call handler. The nightly quote sweep, the help bot
answering someone who is not signed in, and any report rebuilt by the recovery
sweep wrote nothing at all, and the admin panel could not tell that apart from
"no such calls were made".

Every test here goes through the real writers (`LoggingLLMProvider`,
`record_chat_llm_call`) as `ally_app`, against policies created by the
migrations themselves via tests/day4_pg_harness.py -- not a hand-copied
predicate, which is exactly the kind of copy that would have agreed with the
bug.

SQLite cannot host this: there is no RLS, no `get_founder_id()` and no
`set_config`, so the whole failure is invisible there. That is why it went
unnoticed.

Opt-in: ALLY_DAY4_PG_DSN must name a throwaway database (*test* / *scratch*).
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from app.ai_chat.execution.llm_call_logging import record_chat_llm_call
from app.api.v1.ally.execution.schemas import (
    AIResponse,
    ExecutionMetadata,
    ResponseType,
    TokenUsage,
)
from app.services.llm.base import LLMMessage, LLMRequest, LLMRole, LLMResponse, LLMUsage
from app.services.llm.telemetry import LoggingLLMProvider

DSN = os.environ.get("ALLY_DAY4_PG_DSN", "")
pytestmark = pytest.mark.skipif(
    not DSN, reason="ALLY_DAY4_PG_DSN not set (needs a throwaway Postgres)"
)

MODEL = "claude-sonnet-5"
REQUEST = LLMRequest(messages=(LLMMessage(role=LLMRole.USER, content="hi"),))


@pytest.fixture(scope="module")
def engine():
    from tests import day4_pg_harness as harness

    eng = harness.build(DSN)
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def AppSession(engine):
    """Sessions that run as `ally_app` -- the role production uses, and the only
    one the policies apply to. As the owner every test here passes whether the
    fix is present or not."""
    eng = create_engine(DSN)

    @event.listens_for(eng, "connect")
    def _as_ally_app(dbapi_conn, _record):
        with dbapi_conn.cursor() as cur:
            cur.execute("SET ROLE ally_app")
        dbapi_conn.commit()

    yield sessionmaker(bind=eng)
    eng.dispose()


def _founder(engine) -> tuple[int, str]:
    uid = str(uuid4())
    with engine.begin() as c:
        c.execute(text("INSERT INTO auth.users (id, email) VALUES (:u, :e)"),
                  {"u": uid, "e": f"{uid[:8]}@rls.test"})
        fid = c.execute(
            text("INSERT INTO founders (user_id, full_name, email, plan_type) "
                 "VALUES (:u, 'Telemetry RLS', :e, 'free') RETURNING founder_id"),
            {"u": uid, "e": f"{uid[:8]}@rls.test"},
        ).scalar_one()
    return fid, uid


def _rows(engine, task: str) -> list[tuple]:
    """Read as the OWNER, so what landed is read without the policy's help."""
    with engine.connect() as c:
        return c.execute(
            text("SELECT founder_id, status FROM llm_call_log WHERE task = :t"),
            {"t": task},
        ).all()


@dataclass
class _Provider:
    """Stands in for the vendor adapter. The call itself is not what is under
    test here -- the row it leaves behind is."""

    name = "fake"

    async def generate(self, request):
        return LLMResponse(text="ok", model=MODEL, provider="anthropic",
                           usage=LLMUsage(input_tokens=10, output_tokens=5))


def _chat_reply() -> AIResponse:
    return AIResponse(
        ok=True, content="hello", response_type=ResponseType.ANSWER.value,
        confidence=Decimal("0.8"), citations=(), token_usage=TokenUsage.of(10, 5),
        metadata=ExecutionMetadata(provider="anthropic", model=MODEL,
                                   temperature=Decimal("0.7"), max_tokens=800,
                                   attempts=1, succeeded=True),
    )


def _log_one(AppSession, *, task, founder_id=None, founder_uuid=None):
    wrapped = LoggingLLMProvider(
        _Provider(), task=task, provider="anthropic", model_id=MODEL,
        founder_id=founder_id, founder_uuid=founder_uuid,
        session_factory=AppSession,
    )
    asyncio.run(wrapped.generate(REQUEST))


# --- the calls that belong to nobody ------------------------------------------

def test_a_call_with_no_founder_is_recorded(engine, AppSession):
    """THE BUG. The nightly quote sweep has no founder identity -- it runs
    across every founder to find out whose quotes are missing. Its rows were
    being refused, so the spend report showed the whole feature as costing
    nothing."""
    _log_one(AppSession, task="daily_quote_selection")

    assert _rows(engine, "daily_quote_selection") == [(None, "ok")]


def test_a_failed_call_with_no_founder_is_recorded_too(engine, AppSession):
    """The error row takes the same path, and is the one you most want when a
    nightly job has been quietly failing."""

    class _Failing:
        name = "fake"

        async def generate(self, request):
            raise RuntimeError("provider down")

    wrapped = LoggingLLMProvider(
        _Failing(), task="support_answer", provider="anthropic", model_id=MODEL,
        session_factory=AppSession,
    )
    with pytest.raises(RuntimeError):
        asyncio.run(wrapped.generate(REQUEST))

    assert _rows(engine, "support_answer") == [(None, "error")]


# --- the trap ------------------------------------------------------------------

def test_a_founder_id_alone_is_not_enough_to_store_the_row(engine, AppSession):
    """Named for what it protects against: passing founder_id and nothing else
    is the obvious fix for attribution, and on its own the policy still refuses
    the insert (`7 = NULL` is NULL, not true). If this ever starts passing with
    the uuid removed from the writers, the context is coming from somewhere it
    should not be."""
    fid, uuid = _founder(engine)

    _log_one(AppSession, task="archetype_assignment", founder_id=fid,
             founder_uuid=uuid)

    assert _rows(engine, "archetype_assignment") == [(fid, "ok")]


def test_a_founders_own_call_is_recorded_against_them(engine, AppSession):
    fid, uuid = _founder(engine)

    _log_one(AppSession, task="diagnosis_reasoning", founder_id=fid,
             founder_uuid=uuid)

    assert _rows(engine, "diagnosis_reasoning") == [(fid, "ok")]


def test_one_founders_context_cannot_file_a_call_against_another(engine, AppSession):
    """Isolation still holds. The fix must not have widened anything: a row
    claiming founder B while carrying founder A's context is still refused --
    and refused is the right answer here, unlike the no-founder case."""
    a_fid, a_uuid = _founder(engine)
    b_fid, _ = _founder(engine)

    _log_one(AppSession, task="answer_consistency", founder_id=b_fid,
             founder_uuid=a_uuid)

    assert _rows(engine, "answer_consistency") == []


# --- the voice writer, which is a third implementation -------------------------

def test_a_transcription_is_recorded_against_the_founder(engine, AppSession):
    """Voice is billed per minute, so it has its own writer -- and therefore
    its own chance to be refused by the same policy."""
    from app.services.voice.telemetry import VOICE_TASK, record_transcription_call

    fid, uuid = _founder(engine)

    record_transcription_call(
        provider="openai", model_id="whisper-1", status="ok",
        founder_id=fid, founder_uuid=uuid, latency_ms=800,
        audio_seconds=12.5, session_factory=AppSession,
    )

    assert _rows(engine, VOICE_TASK) == [(fid, "ok")]
    with engine.connect() as c:
        seconds = c.execute(text(
            "SELECT audio_seconds FROM llm_call_log WHERE task = :t"
        ), {"t": VOICE_TASK}).scalar_one()
    assert float(seconds) == 12.5


def test_a_transcription_with_no_founder_context_is_still_recorded(engine, AppSession):
    from app.services.voice.telemetry import record_transcription_call

    fid, _ = _founder(engine)

    record_transcription_call(
        provider="openai", model_id="whisper-1", status="error",
        founder_id=fid, founder_uuid=None, latency_ms=120,
        error="openai: HTTP 500", session_factory=AppSession,
    )

    from app.services.voice.telemetry import VOICE_TASK

    assert (fid, "error") in _rows(engine, VOICE_TASK)


# --- the chat writer, which is a second implementation -------------------------

def test_a_chat_turn_is_recorded_against_the_founder(engine, AppSession):
    fid, uuid = _founder(engine)

    record_chat_llm_call(
        _chat_reply(),
        founder_id=fid, founder_uuid=uuid, session_id=None, latency_ms=12,
        task="ally_chat", session_factory=AppSession,
    )

    assert _rows(engine, "ally_chat") == [(fid, "ok")]


def test_a_chat_turn_with_no_founder_context_is_still_recorded(engine, AppSession):
    """A chat turn always has a founder_id, but `founder_uuid` comes from the
    request session's RLS context and can be absent. Before the fix that
    combination was refused -- the turn happened, cost real money, and left no
    row."""
    fid, _ = _founder(engine)

    record_chat_llm_call(
        _chat_reply(),
        founder_id=fid, founder_uuid=None, session_id=None, latency_ms=12,
        task="ally_chat_no_context", session_factory=AppSession,
    )

    assert _rows(engine, "ally_chat_no_context") == [(fid, "ok")]
