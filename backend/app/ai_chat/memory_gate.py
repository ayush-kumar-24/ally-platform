"""What chat may contribute to founder memory, and what memory may reach the AI.

Day 1 contract: docs/security/MEMORY_CONTRACT.md and DATA_LIFECYCLE.md (RC-8,
RC-9, RC-11).

  * Chat NEVER writes the founder's raw words into founder_memory. Raw chat
    stays in its conversation (`messages`) and reaches prompts only for that
    same conversation.
  * The only route from chat to memory is a future extraction step that
    proposes short structured memories. It runs only when this gate allows it:
    never for a message or conversation the founder marked "don't remember
    this", and never as an automatic confirmation.
  * Only CONFIRMED memory is supplied to the AI. Until the structured memory
    columns of MEMORY_CONTRACT.md §3 exist (status `confirmed`), "confirmed"
    means the system-confirmed kinds below -- today that is exactly the
    diagnosis summary. Raw WORKING / SESSION rows written by the old chat path
    are migration debt: kept, never injected, purged later (Day 4, M1).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.api.v1.ally.memory.schemas import MemoryItem, MemoryType

#: Key in messages.metadata and conversations.metadata.
MEMORY_OPT_OUT = "memory_opt_out"

#: Memory kinds that may be supplied to the AI. WORKING and SESSION held raw
#: chat text and are excluded.
AI_CONTEXT_MEMORY_TYPES = frozenset({MemoryType.STRATEGIC, MemoryType.LONG_TERM,
                                     MemoryType.PREFERENCE})


def opted_out(metadata: Mapping[str, Any] | None) -> bool:
    return bool((metadata or {}).get(MEMORY_OPT_OUT))


def message_may_feed_memory(*, conversation_metadata: Mapping[str, Any] | None,
                            message_metadata: Mapping[str, Any] | None) -> bool:
    """May anything be extracted into memory from this message? False when the
    founder opted out for this message or for the whole conversation."""
    return not (opted_out(conversation_metadata) or opted_out(message_metadata))


def is_ai_context_memory(item: MemoryItem) -> bool:
    """May this memory item be supplied to the AI?"""
    return item.is_active and item.memory_type in AI_CONTEXT_MEMORY_TYPES
