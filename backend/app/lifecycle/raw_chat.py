"""Raw chat hard delete (DATA_LIFECYCLE.md RC-2, RC-4, RC-6; D-21, D-23, D-25).

A founder's "Delete" on a conversation or an attachment removes it: rows gone
in one transaction, stored objects queued in that same transaction and deleted
right after commit (and retried by the drain until they are). Nothing about the
deleted chat can reach a prompt afterwards because nothing of it is left.

Used by:
  * DELETE /chat/conversations/{id}?mode=delete
  * DELETE /chat/attachments/{id}?mode=delete
  * the purge-raw-chat retention job (app/lifecycle/retention.py), with
    reason="retention"

Every statement is scoped by founder_id in SQL as well as by RLS (D-103), so a
caller that passes the wrong founder deletes nothing.

What is removed for a conversation:
  messages, file_uploads (and their objects), suggestions (+ feedback, by FK
  cascade), rag_retrieval_log rows for it (their FK is SET NULL, which would
  leave the founder's query text behind), and the conversation row.

Not touched, because nothing in today's schema links it to a conversation:
founder_memory. The Day 3 memory boundary stopped chat from writing memory, and
legacy WORKING/SESSION copies of chat text are removed by the M1 purge
(retention.purge_legacy_memory). When memory gains source_conversation_id (M2),
proposed memories from the conversation are deleted here too.

Audit: one audit_logs row per delete, ids and counts only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from app.core.logger import logger
from app.lifecycle import object_deletions as odq
from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class ChatDeleteResult:
    conversation_id: int | None
    messages: int = 0
    attachments: int = 0
    objects_queued: int = 0
    objects_remaining: int = 0


def _audit(db: Session, founder_id: int, action: str, entity_id: int, details: dict) -> None:
    db.execute(text(
        "INSERT INTO audit_logs (founder_id, action, entity_type, entity_id, action_details, "
        "ip_address) VALUES (:f, :a, :t, :e, CAST(:d AS jsonb), '0.0.0.0')"),
        {"f": founder_id, "a": action, "t": action.split("_")[0], "e": entity_id,
         "d": json.dumps(details)})


def _drain_after_commit(db: Session, founder_id: int, storage) -> int:
    """Best effort: a storage failure leaves the object queued for the drain
    job and never fails the founder's delete, which has already committed."""
    try:
        result = odq.drain(db, storage, founder_id=founder_id, limit=200)
        db.commit()
        return result.remaining
    except Exception as exc:  # noqa: BLE001 -- the delete already committed
        db.rollback()
        logger.warning("object deletion after chat delete failed; left queued",
                       extra={"founder_id": founder_id, "error_type": type(exc).__name__})
        return -1


def _storage(storage):
    if storage is ...:
        from app.services.object_storage import build_object_storage
        return build_object_storage()
    return storage


def delete_conversation_rows(db: Session, *, founder_id: int, conversation_id: int,
                             external_id: str, reason: str) -> tuple[int, int, int]:
    """The row deletes for one conversation, inside the caller's transaction.
    Returns (messages, attachments, objects_queued)."""
    p = {"f": founder_id, "c": conversation_id, "x": external_id}
    refs = [ref for (path,) in db.execute(text(
        "SELECT storage_path FROM file_uploads WHERE founder_id = :f AND conversation_id = :c "
        "AND storage_path IS NOT NULL"), p).all()
        if (ref := odq.from_storage_path(path)) is not None]
    queued = odq.enqueue(db, refs, founder_id=founder_id, reason=reason)
    db.execute(text("DELETE FROM rag_retrieval_log WHERE founder_id = :f AND conversation_id = :c"),
               p)
    db.execute(text("DELETE FROM suggestions WHERE founder_id = :f AND conversation_id = :x"), p)
    attachments = odq.rowcount(db.execute(text(
        "DELETE FROM file_uploads WHERE founder_id = :f AND conversation_id = :c"), p))
    messages = odq.rowcount(db.execute(text(
        "DELETE FROM messages WHERE founder_id = :f AND conversation_id = :c"), p))
    db.execute(text("DELETE FROM conversations WHERE founder_id = :f AND conversation_id = :c"), p)
    return messages, attachments, queued


def hard_delete_conversation(db: Session, *, founder_id: int, external_id: str,
                             storage=...) -> ChatDeleteResult | None:
    """Delete one of the founder's conversations for good. None if the founder
    has no such conversation. Commits."""
    row = db.execute(text(
        "SELECT conversation_id FROM conversations WHERE founder_id = :f AND external_id = :x "
        "FOR UPDATE"), {"f": founder_id, "x": external_id}).first()
    if row is None:
        return None
    cid = int(row[0])
    try:
        messages, attachments, queued = delete_conversation_rows(
            db, founder_id=founder_id, conversation_id=cid, external_id=external_id,
            reason="conversation_delete")
        _audit(db, founder_id, "conversation_deleted", cid,
               {"messages_count": messages, "attachments_count": attachments})
        db.commit()
    except Exception:
        db.rollback()
        raise
    _forget_summary(external_id)
    remaining = _drain_after_commit(db, founder_id, _storage(storage)) if queued else 0
    return ChatDeleteResult(conversation_id=cid, messages=messages, attachments=attachments,
                            objects_queued=queued, objects_remaining=remaining)


def hard_delete_attachment(db: Session, *, founder_id: int, external_id: str,
                           storage=...) -> ChatDeleteResult | None:
    """Delete one of the founder's attachments (row + stored object). Commits."""
    row = db.execute(text(
        "SELECT upload_id, storage_path FROM file_uploads WHERE founder_id = :f "
        "AND external_id = :x FOR UPDATE"), {"f": founder_id, "x": external_id}).first()
    if row is None:
        return None
    upload_id, path = int(row[0]), row[1]
    try:
        ref = odq.from_storage_path(path)
        queued = odq.enqueue(db, [ref] if ref else [], founder_id=founder_id,
                             reason="attachment_delete")
        db.execute(text("DELETE FROM file_uploads WHERE founder_id = :f AND upload_id = :u"),
                   {"f": founder_id, "u": upload_id})
        _audit(db, founder_id, "attachment_deleted", upload_id, {"objects_count": queued})
        db.commit()
    except Exception:
        db.rollback()
        raise
    remaining = _drain_after_commit(db, founder_id, _storage(storage)) if queued else 0
    return ChatDeleteResult(conversation_id=None, attachments=1, objects_queued=queued,
                            objects_remaining=remaining)


def _forget_summary(external_id: str) -> None:
    """The conversation repository keeps an in-process summary cache; a deleted
    conversation's summary must not outlive it."""
    from app.ai_chat.repositories import sql_conversation
    with sql_conversation._SUMMARY_LOCK:
        sql_conversation._SUMMARY_STORE.pop(external_id, None)
