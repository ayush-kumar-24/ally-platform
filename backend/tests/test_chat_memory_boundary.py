"""Day 3 Phase 1: chat never becomes founder memory by itself.

Contract (docs/security/MEMORY_CONTRACT.md D-30, DATA_LIFECYCLE.md RC-8/RC-9/RC-11):

  * a chat message is never copied verbatim into founder_memory;
  * raw chat from one conversation never reaches another conversation's prompt
    -- including through legacy raw WORKING rows written before Day 3;
  * "don't remember this" (per message, or per conversation) keeps a message
    away from memory extraction entirely;
  * only confirmed memory reaches the AI; nothing is auto-confirmed.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.ai_chat import build_conversation_service
from app.ai_chat.memory_gate import (
    MEMORY_OPT_OUT,
    is_ai_context_memory,
    message_may_feed_memory,
)
from app.api.v1.ally.memory.schemas import MemorySearchRequest, MemoryType
from app.api.v1.chat.schemas import ConversationMemoryRequest, MessageRequest
from tests.test_ai_chat_execution import (
    VALID_BODY,
    CapturingExecution,
    ChatWorld,
)
from app.api.v1.ally.execution import MockLLMProvider, build_execution_service

SECRET = "We are three weeks from missing payroll and my co-founder doesn't know."


def _world():
    w = ChatWorld(execution=CapturingExecution(build_execution_service(
        {"mock": MockLLMProvider(content=VALID_BODY)})))
    w.chat.memory = w.memory  # wired exactly as app/core/container.py does
    return w


def _all_memory(w, founder_id=1):
    return w.memory.search(MemorySearchRequest(
        founder_id=founder_id, include_archived=True, include_expired=True)).items


class RecordingExtractor:
    def __init__(self):
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)


# --- 1. no verbatim copy ---------------------------------------------------------

def test_a_normal_chat_message_is_not_copied_into_founder_memory():
    w = _world()
    r = w.send(message=SECRET)
    assert r.ok
    assert _all_memory(w) == ()
    # ...but it IS kept where it belongs: in its own conversation.
    history = w.conversations.get_history(r.conversation_id)
    assert history[0].content == SECRET


def test_streamed_turns_do_not_write_memory_either():
    w = _world()
    w.chat.send_message(
        __import__("app.ai_chat.schemas.chat", fromlist=["ChatRequest"]).ChatRequest(
            founder_id=1, message=SECRET, session_id=42), persist_assistant=False)
    assert _all_memory(w) == ()


# --- 2. conversation scope --------------------------------------------------------

def test_another_conversation_cannot_see_raw_content_from_the_first():
    w = _world()
    first = w.send(message=SECRET)
    w.send(message="Unrelated: how should I price my B2B plan?")  # new conversation
    prompt = w.execution.last_prompt.user_prompt
    assert first.ok
    assert "payroll" not in prompt and SECRET not in prompt


def test_legacy_raw_working_rows_are_never_injected():
    """Rows the pre-Day-3 chat path wrote are migration debt: kept (not deleted
    here), but never supplied to the AI."""
    w = _world()
    w.memory.store(1, MemoryType.WORKING, SECRET, importance=50, actor="founder")
    w.memory.store(1, MemoryType.SESSION, "session-scoped raw text", importance=50, actor="founder")
    r = w.send(message="What should I focus on this week?")
    prompt = w.execution.last_prompt.user_prompt
    assert SECRET not in prompt and "session-scoped raw text" not in prompt
    assert r.metrics.memory_reads == 0
    assert len(_all_memory(w)) == 2  # not silently deleted


def test_confirmed_system_memory_still_reaches_the_ai():
    w = _world()
    w.memory.store(1, MemoryType.STRATEGIC, "Diagnosis: activation is the bottleneck.",
                   importance=90, key="diagnosis_summary", actor="system")
    w.memory.store(1, MemoryType.WORKING, SECRET, importance=50, actor="founder")
    w.send(message="Remind me what the diagnosis said.")
    prompt = w.execution.last_prompt.user_prompt
    assert "activation is the bottleneck" in prompt
    assert SECRET not in prompt


def test_memory_limit_applies_after_the_eligibility_filter():
    """Five raw rows must not crowd the one confirmed memory out of the window."""
    w = _world()
    for i in range(6):
        w.memory.store(1, MemoryType.WORKING, f"raw {i}", importance=99, actor="founder")
    w.memory.store(1, MemoryType.STRATEGIC, "Diagnosis summary text.", importance=90,
                   key="diagnosis_summary", actor="system")
    r = w.send(message="hi")
    assert r.metrics.memory_reads == 1


def test_ai_context_eligibility_by_kind():
    def item(kind, status="active"):
        return SimpleNamespace(memory_type=kind, is_active=(status == "active"))
    assert is_ai_context_memory(item(MemoryType.STRATEGIC))
    assert is_ai_context_memory(item(MemoryType.PREFERENCE))
    assert is_ai_context_memory(item(MemoryType.LONG_TERM))
    assert not is_ai_context_memory(item(MemoryType.WORKING))
    assert not is_ai_context_memory(item(MemoryType.SESSION))
    assert not is_ai_context_memory(item(MemoryType.STRATEGIC, status="archived"))


# --- 3. don't remember this -------------------------------------------------------

def test_extraction_is_offered_by_default_but_never_auto_confirmed():
    w = _world()
    extractor = RecordingExtractor()
    w.chat.memory_extractor = extractor
    r = w.send(message="We decided to focus on enterprise customers.")
    assert len(extractor.calls) == 1
    call = extractor.calls[0]
    assert call["founder_id"] == 1 and call["conversation_id"] == r.conversation_id
    assert call["message_id"]  # provenance: which message it came from
    assert _all_memory(w) == ()  # the gate itself never writes or confirms anything


def test_dont_remember_this_message_suppresses_memory():
    w = _world()
    extractor = RecordingExtractor()
    w.chat.memory_extractor = extractor
    r = w.send(message=SECRET, remember=False)
    assert r.ok
    assert extractor.calls == []
    assert _all_memory(w) == ()
    user_msg = w.conversations.get_history(r.conversation_id)[0]
    assert user_msg.metadata.get(MEMORY_OPT_OUT) is True


def test_dont_remember_this_conversation_suppresses_every_later_message():
    w = _world()
    extractor = RecordingExtractor()
    w.chat.memory_extractor = extractor
    first = w.send(message="first message")
    assert len(extractor.calls) == 1
    w.conversations.set_memory_opt_out(first.conversation_id, True)
    w.send(message=SECRET, conversation_id=first.conversation_id)
    w.send(message="and another", conversation_id=first.conversation_id)
    assert len(extractor.calls) == 1  # nothing after the opt-out
    w.conversations.set_memory_opt_out(first.conversation_id, False)
    w.send(message="opted back in", conversation_id=first.conversation_id)
    assert len(extractor.calls) == 2


def test_a_failing_extractor_never_breaks_the_turn():
    w = _world()

    def boom(**kwargs):
        raise RuntimeError(SECRET)  # an exception carrying founder text

    w.chat.memory_extractor = boom
    assert w.send(message=SECRET).ok


def test_gate_rules():
    assert message_may_feed_memory(conversation_metadata={}, message_metadata={})
    assert not message_may_feed_memory(conversation_metadata={MEMORY_OPT_OUT: True},
                                       message_metadata={})
    assert not message_may_feed_memory(conversation_metadata=None,
                                       message_metadata={MEMORY_OPT_OUT: True})


def test_set_memory_opt_out_persists_on_the_conversation():
    conv = build_conversation_service()
    c = conv.create_conversation(founder_id=1)
    assert conv.set_memory_opt_out(c.conversation_id, True).metadata[MEMORY_OPT_OUT] is True
    assert conv.get_conversation(c.conversation_id).metadata[MEMORY_OPT_OUT] is True


def test_api_defaults_to_remember_and_accepts_opt_out():
    assert MessageRequest(message="hi").remember is True
    assert MessageRequest(message="hi", remember=False).remember is False
    assert ConversationMemoryRequest(remember=False).remember is False
    with pytest.raises(Exception):
        ConversationMemoryRequest()
