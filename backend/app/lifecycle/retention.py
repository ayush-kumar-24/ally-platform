"""Retention purge jobs (RETENTION_AND_ERASURE_POLICY.md §2, DATA_LIFECYCLE.md
RC-1, MEMORY_CONTRACT.md §8 M1).

Each job is called by POST /api/v1/internal/jobs/<name> (shared-secret auth,
admin RLS context) and is safe to run at any frequency: it deletes only rows
past their period, in bounded batches, and reports counts.

PERIODS ARE NOT DECIDED HERE. Every period that is a [PRODUCT/LEGAL DECISION]
(P-1, P-3) comes from settings and has no default; an unset period makes its
job a no-op that says `not_configured`. 0 means "never purge" and is refused
for raw chat in production (RC-1).

ONE-OFF BACKFILLS ARE OPT-IN. Purging conversations that were soft-deleted
before hard delete existed (RC-4) and the legacy WORKING/SESSION memory rows
(M1) are destructive bulk operations on existing production data, so neither
runs unless the caller asks explicitly (`include_legacy_deleted=true`,
`confirm=true`). Scheduling a job never triggers them.

Logging and audit carry counts only -- never content, never identifiers of
what was deleted beyond the job name.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.core.config import settings
from app.core.logger import logger
from app.lifecycle import object_deletions as odq
from app.lifecycle.raw_chat import delete_conversation_rows
from sqlalchemy import text
from sqlalchemy.orm import Session


class RetentionConfigError(RuntimeError):
    """A retention period is set to a value this environment refuses."""


@dataclass(frozen=True)
class Period:
    days: int | None
    status: str  # "configured" | "not_configured" | "never"


def period(setting: str, *, refuse_never_in_production: bool = False) -> Period:
    value = getattr(settings, setting, None)
    if value is None:
        return Period(None, "not_configured")
    value = int(value)
    if value < 0:
        raise RetentionConfigError(f"{setting} must be >= 0")
    if value == 0:
        if refuse_never_in_production and settings.ENVIRONMENT == "production":
            raise RetentionConfigError(f"{setting}=0 (never purge) is refused in production")
        return Period(None, "never")
    return Period(value, "configured")


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def _audit(db: Session, action: str, details: dict) -> None:
    db.execute(text(
        "INSERT INTO audit_logs (founder_id, action, entity_type, action_details, ip_address) "
        "VALUES (NULL, :a, 'retention', CAST(:d AS jsonb), '0.0.0.0')"),
        {"a": action, "d": json.dumps(details)})


def _heartbeat(job: str, result: dict) -> dict:
    counts = {k: v for k, v in result.items() if k.endswith("_count") and isinstance(v, int)}
    logger.info("retention job completed", extra={"job": job, **counts})
    return result


def _storage(storage):
    if storage is ...:
        from app.services.object_storage import build_object_storage
        return build_object_storage()
    return storage


# =============================================================================
# raw chat (RC-1, RC-4)
# =============================================================================

def purge_raw_chat(db: Session, *, now: datetime | None = None, batch: int = 200,
                   include_legacy_deleted: bool = False, storage=...) -> dict:
    """Hard-delete conversations idle past RAW_CHAT_RETENTION_DAYS (since their
    last message), and -- only when asked -- conversations and attachments that
    were soft-deleted before hard delete existed. Then drains the object queue.

    One batch per call; `more` says whether to call again.
    """
    p = period("RAW_CHAT_RETENTION_DAYS", refuse_never_in_production=True)
    if p.days is None and not include_legacy_deleted:
        return _heartbeat("purge-raw-chat", {"status": p.status, "conversations_count": 0})

    conditions: list[str] = []
    params: dict[str, object] = {"lim": int(batch)}
    if p.days is not None:
        conditions.append("coalesce(last_message_at, updated_at, created_at) < :cutoff")
        params["cutoff"] = _now(now) - timedelta(days=p.days)
    if include_legacy_deleted:
        conditions.append("status = 'deleted'")
    rows = db.execute(text(
        "SELECT conversation_id, founder_id, external_id FROM conversations "
        f"WHERE {' OR '.join(conditions)} ORDER BY conversation_id LIMIT :lim "
        "FOR UPDATE SKIP LOCKED"), params).all()

    conversations = messages = attachments = queued = 0
    try:
        for cid, fid, external_id in rows:
            m, a, q = delete_conversation_rows(db, founder_id=fid, conversation_id=cid,
                                               external_id=external_id, reason="retention")
            conversations += 1
            messages += m
            attachments += a
            queued += q
        if include_legacy_deleted:
            legacy = db.execute(text(
                "SELECT upload_id, founder_id, storage_path FROM file_uploads "
                "WHERE status = 'deleted' ORDER BY upload_id LIMIT :lim FOR UPDATE SKIP LOCKED"),
                {"lim": int(batch)}).all()
            for upload_id, fid, path in legacy:
                ref = odq.from_storage_path(path)
                queued += odq.enqueue(db, [ref] if ref else [], founder_id=fid, reason="retention")
                db.execute(text("DELETE FROM file_uploads WHERE upload_id = :u"), {"u": upload_id})
                attachments += 1
        if conversations or attachments:
            _audit(db, "retention_purge_raw_chat",
                   {"conversations_count": conversations, "messages_count": messages,
                    "attachments_count": attachments})
        db.commit()
    except Exception:
        db.rollback()
        raise

    drained = odq.drain(db, _storage(storage))
    db.commit()
    return _heartbeat("purge-raw-chat", {
        "status": p.status if p.days is not None else "legacy_only",
        "conversations_count": conversations, "messages_count": messages,
        "attachments_count": attachments, "objects_queued_count": queued,
        "objects_deleted_count": drained.deleted,
        "objects_remaining_count": drained.remaining,
        "more": len(rows) >= batch,
    })


def drain_object_deletions(db: Session, *, storage=..., limit: int = 500) -> dict:
    drained = odq.drain(db, _storage(storage), limit=limit)
    db.commit()
    return _heartbeat("drain-object-deletions", {**drained.as_dict(), "status": "ok"})


# =============================================================================
# memory (MEMORY_CONTRACT.md)
# =============================================================================

def _delete_memories(db: Session, where: str, params: dict) -> tuple[int, int]:
    events = odq.rowcount(db.execute(text(
        "DELETE FROM founder_memory_events WHERE memory_id IN "
        f"(SELECT memory_id FROM founder_memory WHERE {where})"), params))
    rows = odq.rowcount(db.execute(text(f"DELETE FROM founder_memory WHERE {where}"), params))
    return rows, events


def purge_memory(db: Session, *, now: datetime | None = None) -> dict:
    """Expired memories, and archived ones past MEMORY_ARCHIVED_RETENTION_DAYS.

    An expired or long-archived memory never reaches a prompt (the context
    filter excludes both), so keeping it only keeps founder content around.
    `proposed` / rejected-fingerprint expiry (MEMORY_CONTRACT §5) arrives with
    the M2 schema, which adds those states.
    """
    at = _now(now)
    days = int(settings.MEMORY_ARCHIVED_RETENTION_DAYS)
    try:
        expired, expired_events = _delete_memories(
            db, "expires_at IS NOT NULL AND expires_at < :at", {"at": at})
        archived, archived_events = _delete_memories(
            db, "status = 'archived' AND coalesce(archived_at, updated_at) < :cutoff",
            {"cutoff": at - timedelta(days=days)})
        if expired or archived:
            _audit(db, "retention_purge_memory",
                   {"expired_count": expired, "archived_count": archived})
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _heartbeat("purge-memory", {
        "status": "ok", "expired_count": expired, "archived_count": archived,
        "events_count": expired_events + archived_events})


def purge_legacy_memory(db: Session, *, confirm: bool) -> dict:
    """M1 (MEMORY_CONTRACT.md §8): remove every WORKING / SESSION memory row --
    the raw chat copies the pre-Day-3 chat path wrote -- and their events.

    One-off and destructive, so it does nothing without `confirm=True`. Reports
    what it would delete either way.
    """
    where = "memory_type IN ('working', 'session')"
    pending = int(db.execute(text(f"SELECT count(*) FROM founder_memory WHERE {where}")
                             ).scalar() or 0)
    if not confirm:
        return _heartbeat("purge-legacy-memory", {"status": "dry_run",
                                                  "would_delete_count": pending})
    try:
        rows, events = _delete_memories(db, where, {})
        remaining = int(db.execute(text(f"SELECT count(*) FROM founder_memory WHERE {where}")
                                   ).scalar() or 0)
        _audit(db, "retention_purge_legacy_memory",
               {"memories_count": rows, "events_count": events})
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _heartbeat("purge-legacy-memory", {"status": "ok", "memories_count": rows,
                                              "events_count": events,
                                              "remaining_count": remaining})


# =============================================================================
# telemetry and webhook logs (P-3)
# =============================================================================

# (table, date column, key used to bound each batch). ctid only on tables that
# are never partitioned; partitioned tables use their id plus the date filter.
_TELEMETRY = (("llm_call_log", "created_at", "call_id"),
              ("rag_retrieval_log", "created_at", "log_id"),
              ("analytics_events", "created_at", "event_id"))
_USAGE = (("daily_token_usage", "usage_date", "ctid"),
          ("plan_call_usage", "updated_at", "ctid"),
          ("user_token_usage", "usage_date", "usage_id"))
_WEBHOOK = (("webhook_logs", "created_at", "log_id"),)


def _purge_tables(db: Session, tables, cutoff: datetime, *, batch: int,
                  max_batches: int) -> dict[str, int]:
    out: dict[str, int] = {}
    for table, column, key in tables:
        if not db.execute(text("SELECT to_regclass(:t) IS NOT NULL"),
                          {"t": f"public.{table}"}).scalar():
            continue
        total = 0
        for _ in range(max_batches):
            n = odq.rowcount(db.execute(text(
                f'DELETE FROM "{table}" WHERE {column} < :cutoff AND {key} IN '
                f'(SELECT {key} FROM "{table}" WHERE {column} < :cutoff LIMIT :lim)'),
                {"cutoff": cutoff, "lim": batch}))
            db.commit()
            total += n
            if n < batch:
                break
        out[f"{table}_count"] = total
    return out


def purge_telemetry(db: Session, *, now: datetime | None = None, batch: int = 5000,
                    max_batches: int = 20) -> dict:
    at = _now(now)
    result: dict = {}
    for setting, tables, label in (("TELEMETRY_RETENTION_DAYS", _TELEMETRY, "telemetry"),
                                   ("USAGE_COUNTER_RETENTION_DAYS", _USAGE, "usage")):
        p = period(setting)
        result[f"{label}_status"] = p.status
        if p.days is not None:
            result.update(_purge_tables(db, tables, at - timedelta(days=p.days),
                                        batch=batch, max_batches=max_batches))
    return _heartbeat("purge-telemetry", result)


def purge_webhook_logs(db: Session, *, now: datetime | None = None, batch: int = 5000,
                       max_batches: int = 20) -> dict:
    p = period("WEBHOOK_LOG_RETENTION_DAYS")
    result: dict = {"status": p.status}
    if p.days is not None:
        result.update(_purge_tables(db, _WEBHOOK, _now(now) - timedelta(days=p.days),
                                    batch=batch, max_batches=max_batches))
    return _heartbeat("purge-webhook-logs", result)
