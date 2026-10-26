"""SQL-backed ConversationRepository -- persists to `conversations` / `messages`.

Fixes the resume gap: the process-level InMemoryConversationRepository loses every
founder's chat history on restart/redeploy and cannot be shared across worker
processes. This repository is request-scoped (built per-request with the request's
DB session, mirroring the founder-memory fix) and durable.

Identity mapping: the domain (ConversationService) mints and works with STRING ids
(uuid hex) for both conversations and messages; the DB uses integer PKs internally.
  - conversations.external_id (added by migration c3e5f7a9b1d2) holds the domain
    conversation_id. The integer conversation_id stays the internal PK/FK target.
  - messages reuses its existing `id` (uuid) column as the domain message_id --
    no new column needed.

Fields the domain round-trips that the original table didn't carry (unread_count,
token_stats, metadata on conversations; `important` and the token-usage split on
messages) are persisted via the migration's new JSONB columns, or -- for message-
level `important`/token split, where a new column was not worth adding -- packed
into the existing `messages.metadata` JSONB under internal `_` keys and stripped
back out on read so callers never see them.

`sequence` (0-based, deterministic order within a conversation) has no column:
messages.message_id is a strictly-increasing integer per row, so ordering by it
and enumerating on read reproduces the same deterministic sequence the in-memory
repository produced by construction.

Summaries stay non-durable (kept in a small process-local dict here). They are an
explicitly-marked placeholder in the domain ("NOT an AI summary... a later
milestone can replace this") and fully regenerable from message history on demand
-- unlike conversations/messages, losing one on restart loses nothing a founder
would notice, so persisting them is deliberately out of scope for this fix.

FAILS LOUD, not resilient-degrade: unlike founder memory (an enhancement layered
on top of diagnosis), this repository IS the founder's message storage. A silent
degrade-and-continue here would mean "your message was sent" while it was
actually discarded -- exactly the class of bug this fix exists to close. DB
errors propagate.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai_chat.repositories.conversation import ConversationRepository
from app.ai_chat.schemas.conversation import (
    Conversation,
    ConversationMessage,
    ConversationStatus,
    ConversationSummary,
    MessageRole,
    MessageTokenUsage,
    TokenStats,
)
from app.models.partitioned import Message as MessageRow
from app.models.schema import Conversations as ConversationRow

_CONVERSATION_TYPE = "chat"
_META_IMPORTANT = "_important"
_META_TOKEN_USAGE = "_token_usage"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SqlConversationRepository(ConversationRepository):
    def __init__(self, db: Session):
        self.db = db
        # Summaries are intentionally non-durable -- see module docstring. Shared
        # across instances within the process so a summarize-then-read within the
        # same request (or process) still works; lost on restart, by design.
        self._summaries = _SUMMARY_STORE

    def _persist(self) -> None:
        """Write, and mean it.

        Every mutating method here used to end at `flush()`. Flush sends the
        INSERT so the row gets its id -- which is why creating a conversation
        returned a perfectly real conversation_id -- but it does not commit, and
        `get_db` closes the session without committing either. So the row was
        rolled back the moment the request finished, and the next request looked
        up an id that no longer existed anywhere: every POST /chat/message came
        back 404 ConversationNotFound, and the conversations table stayed empty.

        This repository is the founder's message storage; a write that silently
        disappears is the one failure mode it must not have.
        """
        self.db.flush()
        self.db.commit()

    # --- conversations -----------------------------------------------------

    def add_conversation(self, conversation: Conversation) -> None:
        row = ConversationRow(
            founder_id=conversation.founder_id,
            conversation_type=_CONVERSATION_TYPE,
            status=conversation.status.value,
            external_id=conversation.conversation_id,
            title=conversation.title,
            message_count=conversation.message_count,
            unread_count=conversation.unread_count,
            token_stats=self._token_stats_to_dict(conversation.token_stats),
            meta_data=dict(conversation.metadata),
            last_message_at=conversation.last_message_at,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
        )
        self.db.add(row)
        self._persist()

    def get_conversation(self, conversation_id: str) -> Conversation | None:
        row = self._get_row(conversation_id)
        return self._to_domain(row) if row is not None else None

    def replace_conversation(self, conversation: Conversation) -> None:
        row = self._get_row(conversation.conversation_id)
        if row is None:
            # Defensive: the service always calls add_conversation first, but a
            # replace on a row that has vanished (e.g. hard-purged concurrently)
            # must not silently no-op and hide the loss.
            raise LookupError(f"conversation {conversation.conversation_id!r} not found")
        row.status = conversation.status.value
        row.title = conversation.title
        row.message_count = conversation.message_count
        row.unread_count = conversation.unread_count
        row.token_stats = self._token_stats_to_dict(conversation.token_stats)
        row.meta_data = dict(conversation.metadata)
        row.last_message_at = conversation.last_message_at
        row.updated_at = conversation.updated_at
        self._persist()

    def _conversation_scope(self, founder_id: int, statuses: tuple[ConversationStatus, ...]):
        return (
            ConversationRow.founder_id == founder_id,
            ConversationRow.conversation_type == _CONVERSATION_TYPE,
            ConversationRow.status.in_([s.value for s in statuses]),
        )

    def list_conversations(
        self, founder_id: int, *, statuses: tuple[ConversationStatus, ...],
        limit: int | None = None, offset: int = 0,
    ) -> tuple[Conversation, ...]:
        stmt = select(ConversationRow).where(*self._conversation_scope(founder_id, statuses))
        # Ordering moved into SQL. It used to be a Python sort over every row the
        # founder had, which is only correct without paging -- a LIMIT applied
        # before the sort would page over an arbitrary order. Same key as before:
        # newest activity first, conversation_id as the stable tiebreak.
        #
        # COALESCE, not `or`: last_message_at is NULL for a conversation created
        # but never sent to, and NULL sorts unpredictably across backends.
        stmt = stmt.order_by(
            func.coalesce(ConversationRow.last_message_at, ConversationRow.created_at).desc(),
            ConversationRow.conversation_id.desc(),
        )
        if offset:
            stmt = stmt.offset(max(0, offset))
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = self.db.execute(stmt).scalars().all()
        return tuple(self._to_domain(r) for r in rows)

    def count_conversations(
        self, founder_id: int, *, statuses: tuple[ConversationStatus, ...]
    ) -> int:
        stmt = select(func.count()).select_from(ConversationRow).where(
            *self._conversation_scope(founder_id, statuses))
        return int(self.db.execute(stmt).scalar_one())

    def purge_conversation(self, conversation_id: str) -> bool:
        """Hard delete through app/lifecycle/raw_chat.py: messages, attachments
        (rows + stored objects, via the pending_object_deletions queue),
        suggestions and retrieval-log rows, in one transaction. A plain ORM
        delete could not do this: file_uploads -> conversations has no
        ondelete, so any conversation with an attachment failed to delete."""
        row = self._get_row(conversation_id)
        if row is None:
            return False
        from app.lifecycle.raw_chat import hard_delete_conversation
        hard_delete_conversation(self.db, founder_id=row.founder_id, external_id=conversation_id)
        return True

    # --- messages ------------------------------------------------------

    def add_message(self, message: ConversationMessage) -> str | None:
        conv_row = self._get_row(message.conversation_id)
        if conv_row is None:
            raise LookupError(f"conversation {message.conversation_id!r} not found")
        meta = dict(message.metadata)
        if message.important:
            meta[_META_IMPORTANT] = True
        if message.token_usage is not None:
            meta[_META_TOKEN_USAGE] = {
                "prompt_tokens": message.token_usage.prompt_tokens,
                "completion_tokens": message.token_usage.completion_tokens,
            }
        row = MessageRow(
            conversation_id=conv_row.conversation_id,
            founder_id=message.founder_id,
            role=message.role.value,
            content=message.content,
            token_count=(message.token_usage.total_tokens if message.token_usage else None),
            meta_data=meta,
            created_at=message.created_at,
        )
        self.db.add(row)
        self._persist()
        # The service mints a uuid, but this table's key is the integer
        # message_id -- and that is what _message_to_domain reports on every
        # later read. Without handing it back, a message had one id when
        # written and a different one when read, so nothing could correlate
        # across a reload (found via chat attachments, which need to record
        # the message they were sent with).
        return str(row.message_id)

    def list_messages(
        self, conversation_id: str, *, limit: int | None = None, offset: int | None = None,
    ) -> tuple[ConversationMessage, ...]:
        conv_row = self._get_row(conversation_id)
        if conv_row is None:
            return ()
        stmt = (
            select(MessageRow)
            .where(MessageRow.conversation_id == conv_row.conversation_id)
            .order_by(MessageRow.message_id.asc())
        )

        # `sequence` is position-in-conversation and is derived from position in
        # this result set, so paging has to know where the page actually starts
        # in the whole transcript -- otherwise message 400 comes back claiming to
        # be message 0, and anything correlating on sequence lands on the wrong
        # turn. `start` below is that absolute position, and it is what the
        # enumerate is offset by.
        start = 0
        if limit is not None:
            if offset is None:
                # No offset means the newest page: count first, then walk back.
                total = self.count_messages(conversation_id)
                start = max(0, total - limit)
            else:
                start = max(0, offset)
            stmt = stmt.offset(start).limit(limit)
        elif offset:
            start = max(0, offset)
            stmt = stmt.offset(start)

        rows = self.db.execute(stmt).scalars().all()
        return tuple(
            self._message_to_domain(r, conversation_id, start + position)
            for position, r in enumerate(rows)
        )

    def count_messages(self, conversation_id: str) -> int:
        conv_row = self._get_row(conversation_id)
        if conv_row is None:
            return 0
        stmt = select(func.count()).select_from(MessageRow).where(
            MessageRow.conversation_id == conv_row.conversation_id)
        return int(self.db.execute(stmt).scalar_one())

    def find_messages_by_request_id(
        self, conversation_id: str, request_id: str,
    ) -> tuple[ConversationMessage, ...]:
        # Filters the already-sequenced list rather than querying metadata
        # directly -- request_id lookups are rare (only the idempotent-retry
        # path) and small per-conversation, so reusing list_messages keeps
        # `sequence` correct (it is position-in-conversation, not
        # position-in-this-filtered-set) without a second query shape to
        # keep in sync with the JSONB metadata layout.
        return tuple(
            m for m in self.list_messages(conversation_id)
            if (m.metadata or {}).get("request_id") == request_id
        )

    # --- summaries (non-durable -- see module docstring) --------------------

    def save_summary(self, summary: ConversationSummary) -> None:
        with _SUMMARY_LOCK:
            self._summaries[summary.conversation_id] = summary

    def get_summary(self, conversation_id: str) -> ConversationSummary | None:
        with _SUMMARY_LOCK:
            return self._summaries.get(conversation_id)

    # --- mapping helpers -----------------------------------------------

    def _get_row(self, conversation_id: str) -> ConversationRow | None:
        """The founder's CHAT conversation by external id, or None.

        BOTH PREDICATES MATTER. `conversations` is shared with the diagnosis
        through the conversation_type CHECK constraint ('chat' | 'diagnosis'),
        and this repository is the 'chat' half -- add_conversation forces
        _CONVERSATION_TYPE on write, and _conversation_scope filters it on the
        list and count paths. This lookup used to match on external_id alone,
        so it was the one read path that would hand back a 'diagnosis' row:
        get_conversation(), and through it purge_conversation() and
        add_message(), which resolve a conversation the same way.

        Nothing writes such a row today -- the diagnosis owns its own
        `sessions` model -- so this was unreachable rather than a live leak.
        The type column exists precisely so that one day something might, and
        on that day the chat API must not start serving assessment transcripts
        because of a missing predicate here.

        Ownership is a separate question and is NOT answered here: a founder
        may not read another founder's conversation, which the API enforces in
        api/v1/chat/errors.py::owned_conversation and, for the send paths, in
        execution/chat_execution.py::_resolve_conversation. Both report a
        foreign conversation as NotFound rather than disclosing it.
        """
        return self.db.execute(
            select(ConversationRow).where(
                ConversationRow.external_id == conversation_id,
                ConversationRow.conversation_type == _CONVERSATION_TYPE,
            )
        ).scalar_one_or_none()

    @staticmethod
    def _token_stats_to_dict(stats: TokenStats) -> dict:
        return {
            "prompt_tokens": stats.prompt_tokens,
            "completion_tokens": stats.completion_tokens,
            "total_tokens": stats.total_tokens,
        }

    @staticmethod
    def _token_stats_from_dict(data: dict | None) -> TokenStats:
        data = data or {}
        return TokenStats(
            prompt_tokens=int(data.get("prompt_tokens", 0)),
            completion_tokens=int(data.get("completion_tokens", 0)),
            total_tokens=int(data.get("total_tokens", 0)),
        )

    def _to_domain(self, row: ConversationRow) -> Conversation:
        return Conversation(
            conversation_id=row.external_id,
            founder_id=row.founder_id,
            title=row.title or "",
            status=ConversationStatus(row.status),
            created_at=row.created_at,
            updated_at=row.updated_at,
            last_message_at=row.last_message_at,
            message_count=row.message_count,
            unread_count=row.unread_count,
            token_stats=self._token_stats_from_dict(row.token_stats),
            metadata=dict(row.meta_data or {}),
        )

    @staticmethod
    def _message_to_domain(row: MessageRow, conversation_id: str, sequence: int) -> ConversationMessage:
        meta = dict(row.meta_data or {})
        important = bool(meta.pop(_META_IMPORTANT, False))
        usage_raw = meta.pop(_META_TOKEN_USAGE, None)
        token_usage = (
            MessageTokenUsage(
                prompt_tokens=int(usage_raw.get("prompt_tokens", 0)),
                completion_tokens=int(usage_raw.get("completion_tokens", 0)),
            )
            if usage_raw is not None
            else None
        )
        return ConversationMessage(
            message_id=str(row.message_id),
            conversation_id=conversation_id,
            founder_id=row.founder_id,
            role=MessageRole(row.role),
            content=row.content,
            created_at=row.created_at,
            sequence=sequence,
            token_usage=token_usage,
            important=important,
            metadata=meta,
        )


# Process-local, not request-scoped: summaries are a regenerable cache (see module
# docstring), so sharing across requests within the process is harmless and lets a
# summarize-then-read round-trip within the same process without a DB table.
_SUMMARY_STORE: dict[str, ConversationSummary] = {}
_SUMMARY_LOCK = threading.RLock()
