"""Executes a founder's scheduled erasure once its grace window has passed.

Day 4 rewrite to the target flow in docs/security/RETENTION_AND_ERASURE_POLICY.md
§1 (D-90, D-92) and the authoritative per-table policy in §3.

Called by exactly two things, both through PrivacyService.request_account_
deletion() having scheduled the founder first:

  1. The scheduled sweep, POST /internal/jobs/process-deletions.
  2. Indirectly, the Supabase `user.deleted` webhook, which schedules.

ORDER (one founder at a time):

  1. Load the founder. Already stamped -> nothing to do.
  2. External revocation, BEFORE any database change, so a failure leaves the
     founder exactly as they were and the sweep simply retries:
       - delete calendar events Ally created (best effort, see erasure_external)
       - revoke the Google grant
       - delete the Supabase Auth identity
  3. One database transaction:
       - queue every stored object the founder's rows point at, plus the
         founder-scoped S3 prefixes and local upload globs, into
         pending_object_deletions (the location survives the row delete)
       - hard-delete every DELETE table (§3), children before parents
       - tombstone the identity-provider subject(s) (erased_identities, a
         SHA-256 hash) so auth refuses the erased account's tokens (D-91)
       - delete the founder's waitlist registration, matched by the ORIGINAL
         email / identity captured in step 1
       - scrub the RETAIN tables (IPs, browsers, free text, emails, payloads)
       - anonymise `founders`: every column not explicitly kept is nulled (or
         reset to its default when NOT NULL); email, name and user_id replaced
       - crypto-shred: destroy every founder_data_keys key (Day 2)
       - completeness check: every DELETE table counts 0 for the founder, the
         founder row holds no identifying value, no live key remains
     then commit.
  4. Drain the founder's pending_object_deletions (S3 / local) and commit.
  5. Stamp -- deletion_executed_at, data_deletion_requests completed, one
     audit_logs event with counts only -- ONLY when the founder's queue is
     empty. Otherwise the result is "pending_storage": deletion_executed_at
     stays NULL, find_due_for_deletion() returns the founder again, and the
     next sweep re-runs from step 1 (every step is idempotent) and re-drains.

ANY error aborts the founder's run (D-92). The old executor logged and
continued past a non-integrity error, then stamped the founder erased; that
"complete with rows still present" outcome is no longer reachable. A table that
does not exist in this database is skipped (there is nothing in it to delete),
and is reported in the result.

POLICY LISTS ARE EXHAUSTIVE: tests/test_erasure_policy.py fails when a table
with a founder_id column (ORM or RLS migration list) is in none of them, or in
more than one, so a new founder-scoped table cannot silently escape erasure.

Retaining financial and accountability rows is a [PRODUCT/LEGAL DECISION]
(P-3). This module implements the engineering proposal in §3 and does not
decide the retention period.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.logger import logger
from app.lifecycle import erased_identities
from app.lifecycle import object_deletions as odq
from app.lifecycle.models import KIND_LOCAL_GLOB, KIND_S3_PREFIX
from app.privacy.erasure_external import DefaultErasureExternal, ErasureExternal

ERASURE_ACTOR = "system:erasure"

# DELETE (§3). ORDER MATTERS: every table is listed before any table it holds a
# foreign key to (tests/test_erasure_policy.py checks this against the ORM FK
# graph). Two FKs have no ondelete and would otherwise fail outright:
# file_uploads -> conversations and admin_notes -> discovery_calls.
_HARD_DELETE_TABLES: tuple[str, ...] = (
    # telemetry
    "analytics_events", "cookie_preferences", "rag_retrieval_log", "llm_call_log",
    "daily_token_usage", "plan_call_usage", "unbilled_usage", "user_token_usage",
    # suggestions and memory (may point at messages / sessions)
    "suggestion_feedback", "suggestions",
    "founder_memory_events", "founder_memory",
    # raw chat
    "file_uploads", "messages", "conversations",
    # reports and diagnosis
    "founder_feedback", "report_shares", "admin_notes", "discovery_calls",
    "internal_intelligence_reports",
    "detected_root_causes", "stage_assessments", "founder_reports",
    "answers", "founder_dna_answers", "current_problem_answers", "sessions",
    "founder_context", "founder_dimension_profile",
    # workspace
    "planning_reminders", "planning_tasks", "planning_goals", "planning_plans",
    "achievements", "founder_goals", "framework_usage",
    "vision_territories", "vision_summary",
    "daily_actions", "notifications", "founder_visual_choices", "founder_daily_quotes",
    "founder_settings", "feature_flag_overrides", "broadcast_reads",
    "calendar_connections", "support_bot_misses",
)

# RETAIN, with the identifying columns scrubbed (§3). Each statement is scoped to
# the founder. ip_address is NOT NULL on audit_logs / consents / consent_history,
# so it gets an unmistakably-not-real sentinel rather than a plausible fake.
_SCRUB_SQL: dict[str, str] = {
    "audit_logs": (
        "UPDATE audit_logs SET ip_address = '0.0.0.0', browser = NULL, "
        "action_details = action_details - 'email' WHERE founder_id = :fid"),
    "consents": (
        "UPDATE consents SET ip_address = '0.0.0.0', browser = NULL WHERE founder_id = :fid"),
    "consent_history": (
        "UPDATE consent_history SET ip_address = '0.0.0.0', browser = NULL "
        "WHERE founder_id = :fid"),
    "founder_consents": "UPDATE founder_consents SET ip_address = NULL WHERE founder_id = :fid",
    "privacy_requests": (
        "UPDATE privacy_requests SET request_details = NULL, processing_notes = NULL "
        "WHERE founder_id = :fid"),
    "subscriptions": (
        "UPDATE subscriptions SET cancellation_reason = NULL WHERE founder_id = :fid"),
    # Historical column name: credit_transactions.user_id is a founders.founder_id.
    "credit_transactions": (
        "UPDATE credit_transactions SET reason = '[erased]' WHERE user_id = :fid"),
    # Payment reconciliation needs the event id, type and status -- not the body,
    # which for a Supabase identity event carries the founder's email.
    "webhook_logs": (
        "UPDATE webhook_logs SET payload = '{}'::jsonb, error_message = NULL "
        "WHERE founder_id = :fid"),
}

# RETAIN as is: ledger rows keyed by founder_id with no identifying column of
# their own, the proof that erasure ran, and the two lifecycle tables erasure
# itself maintains.
_RETAIN_AS_IS: tuple[str, ...] = (
    "payments", "coupon_redemptions", "data_deletion_requests",
    # An AWS Marketplace licence the founder linked: billing identity (AWS
    # account id + licence ARN), needed to reconcile what AWS bills. Holds no
    # name, email or content.
    "aws_marketplace_customers",
    "founder_data_keys",          # crypto-shredded below (tombstones, no key material)
    "pending_object_deletions",   # drained below
)
# erased_identities holds no founder_id (hashes only) and needs no policy entry.

# founders: kept as-is. Everything else is nulled / reset (anonymised below).
_FOUNDER_KEEP = frozenset({"founder_id", "plan_type", "stage_id", "industry", "status"})
_ANON_EMAIL = "deleted-founder-{founder_id}@erased.ally.local"
_ANON_NAME = "Deleted Founder"


def policy_tables() -> dict[str, str]:
    """table -> action, for the coverage test and the docs."""
    out: dict[str, str] = {t: "delete" for t in _HARD_DELETE_TABLES}
    out.update({t: "scrub" for t in _SCRUB_SQL})
    out.update({t: "retain" for t in _RETAIN_AS_IS})
    out["founders"] = "anonymise"
    out["admin_audit_log"] = "scrub"      # keyed by target_user_id, not founder_id
    out["waitlist_registrations"] = "delete"  # matched by original email / identity
    return out


class ErasureError(RuntimeError):
    """The founder's erasure did not complete; nothing was stamped."""


class ErasureIncomplete(ErasureError):
    def __init__(self, failures: list[str]):
        super().__init__("erasure completeness check failed: " + ", ".join(failures))
        self.failures = failures


@dataclass
class DeletionResult:
    founder_id: int
    status: str  # executed | pending_storage | already_executed
    hard_deleted: dict[str, int] = field(default_factory=dict)
    scrubbed: tuple[str, ...] = ()
    absent_tables: tuple[str, ...] = ()
    keys_destroyed: int = 0
    objects_queued: int = 0
    objects_deleted: int = 0
    objects_remaining: int = 0
    external: dict[str, object] = field(default_factory=dict)
    executed_at: datetime | None = None


@dataclass
class _Snapshot:
    user_id: str
    cognito_sub: str | None
    email: str
    executed_at: datetime | None
    anonymised: bool


class AccountDeletionExecutor:
    """Runs one founder's erasure. `db` is a job-scoped session already under
    the admin RLS context (authorise_internal_job). This class commits: the
    database phase, the storage drain and the stamp are separate commits, so a
    storage outage cannot roll back a completed database erasure."""

    def __init__(self, db: Session, *, clock=None, external: ErasureExternal | None = None,
                 storage=..., uploads_root: Path | None = None):
        self.db = db
        self._now = clock or (lambda: datetime.now(timezone.utc))
        self.external = external or DefaultErasureExternal()
        if storage is ...:
            from app.services.object_storage import build_object_storage
            storage = build_object_storage()
        self.storage = storage
        self.uploads_root = uploads_root

    # ------------------------------------------------------------------ run
    def run(self, founder_id: int) -> DeletionResult:
        founder_id = int(founder_id)
        snap = self._snapshot(founder_id)
        if snap.executed_at is not None:
            return DeletionResult(founder_id=founder_id, status="already_executed",
                                  executed_at=snap.executed_at)
        result = DeletionResult(founder_id=founder_id, status="pending_storage")
        try:
            if not snap.anonymised:
                self._external_phase(founder_id, snap, result)
            self._database_phase(founder_id, snap, result)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

        drained = odq.drain(self.db, self.storage, founder_id=founder_id,
                            uploads_root=self.uploads_root)
        self.db.commit()
        result.objects_deleted = drained.deleted
        result.objects_remaining = drained.remaining
        if drained.remaining:
            logger.warning("founder erasure waiting on object storage",
                           extra={"founder_id": founder_id,
                                  "remaining_count": drained.remaining})
            return result

        result.executed_at = self._stamp(founder_id, result)
        self.db.commit()
        result.status = "executed"
        # The CloudWatch metric filter keys on this exact message (one per
        # founder actually erased); the sweep logs its own heartbeat line.
        logger.info("founder deletion completed",
                    extra={"founder_id": founder_id,
                           "tables_touched": len(result.hard_deleted),
                           "keys_destroyed_count": result.keys_destroyed})
        return result

    # ------------------------------------------------------------- phases
    def _snapshot(self, founder_id: int) -> _Snapshot:
        row = self.db.execute(text(
            "SELECT user_id::text AS user_id, cognito_sub, email, deletion_executed_at "
            "FROM founders WHERE founder_id = :fid"), {"fid": founder_id}).mappings().first()
        if row is None:
            raise ErasureError("founder not found (or not visible under the current RLS context)")
        return _Snapshot(user_id=row["user_id"], cognito_sub=row["cognito_sub"],
                         email=row["email"],
                         executed_at=row["deletion_executed_at"],
                         anonymised=row["email"] == _ANON_EMAIL.format(founder_id=founder_id))

    def _external_phase(self, founder_id: int, snap: _Snapshot, result: DeletionResult) -> None:
        event_ids = [r[0] for r in self.db.execute(text(
            "SELECT calendar_event_id FROM planning_tasks WHERE founder_id = :fid "
            "AND calendar_event_id IS NOT NULL"), {"fid": founder_id}).all()] \
            if self._exists("planning_tasks") else []
        if self._exists("calendar_connections"):
            deleted, failed = self.external.delete_calendar_events(self.db, founder_id, event_ids)
            result.external["calendar_events_deleted"] = deleted
            result.external["calendar_events_failed"] = failed
            result.external["calendar"] = self.external.revoke_calendar(self.db, founder_id)
        result.external["identity"] = self.external.delete_identity(snap.user_id)
        # The event deletes may have refreshed a token and committed; begin the
        # database phase from a clean state.
        self.db.commit()

    def _database_phase(self, founder_id: int, snap: _Snapshot, result: DeletionResult) -> None:
        fid = {"fid": founder_id}
        absent: list[str] = []

        result.objects_queued = odq.enqueue(
            self.db, self._object_refs(founder_id, snap), founder_id=founder_id,
            reason="erasure")

        if self._exists("session_context_facts"):
            self.db.execute(text(
                "DELETE FROM session_context_facts WHERE session_id IN "
                "(SELECT s.session_id::text FROM sessions s WHERE s.founder_id = :fid)"), fid)

        for table in _HARD_DELETE_TABLES:
            if not self._exists(table):
                absent.append(table)
                continue
            res = self.db.execute(text(f'DELETE FROM "{table}" WHERE founder_id = :fid'), fid)
            result.hard_deleted[table] = odq.rowcount(res)

        if self._exists("waitlist_registrations"):
            res = self.db.execute(text(
                "DELETE FROM waitlist_registrations WHERE lower(email) = lower(:email) "
                "OR auth_user_id::text = :uid"), {"email": snap.email, "uid": snap.user_id})
            result.hard_deleted["waitlist_registrations"] = odq.rowcount(res)

        scrubbed: list[str] = []
        for table, sql in _SCRUB_SQL.items():
            if not self._exists(table):
                absent.append(table)
                continue
            self.db.execute(text(sql), fid)
            scrubbed.append(table)
        if self._exists("admin_audit_log") and not snap.anonymised:
            pattern = re.escape(snap.email)
            self.db.execute(text(
                "UPDATE admin_audit_log SET "
                "old_value = regexp_replace(old_value, :p, '[erased]', 'gi'), "
                "new_value = regexp_replace(new_value, :p, '[erased]', 'gi') "
                "WHERE target_user_id = :fid"), {"p": pattern, "fid": founder_id})
            scrubbed.append("admin_audit_log")
        result.scrubbed = tuple(scrubbed)
        result.absent_tables = tuple(absent)

        if not snap.anonymised:
            # Before user_id is replaced: afterwards nothing links a token's
            # subject to this founder, and auth must still refuse it (D-91).
            erased_identities.record(self.db, snap.user_id, snap.cognito_sub)
        self._anonymise_founder(founder_id)
        result.keys_destroyed = self._crypto_shred(founder_id)
        self._check_complete(founder_id, snap)

    # ------------------------------------------------------------ helpers
    def _exists(self, table: str) -> bool:
        return bool(self.db.execute(text("SELECT to_regclass(:t) IS NOT NULL"),
                                    {"t": f'public."{table}"'}).scalar())

    def _object_refs(self, founder_id: int, snap: _Snapshot) -> list[odq.ObjectRef]:
        refs: list[odq.ObjectRef] = []
        fid = {"fid": founder_id}

        def collect(sql: str, table: str) -> None:
            if self._exists(table):
                for (path,) in self.db.execute(text(sql), fid).all():
                    ref = odq.from_storage_path(path)
                    if ref is not None:
                        refs.append(ref)

        collect("SELECT storage_path FROM file_uploads WHERE founder_id = :fid "
                "AND storage_path IS NOT NULL", "file_uploads")
        collect("SELECT avatar_storage_path FROM founders WHERE founder_id = :fid "
                "AND avatar_storage_path IS NOT NULL", "founders")
        collect("SELECT image_storage_path FROM vision_territories WHERE founder_id = :fid "
                "AND image_storage_path IS NOT NULL", "vision_territories")
        collect("SELECT pdf_storage_key FROM founder_reports WHERE founder_id = :fid "
                "AND pdf_storage_key IS NOT NULL", "founder_reports")

        # Local-disk fallbacks: every file named for this founder.
        refs.append(odq.ObjectRef(KIND_LOCAL_GLOB, f"avatars/{founder_id}.*"))
        refs.append(odq.ObjectRef(KIND_LOCAL_GLOB, f"vision/{founder_id}.*"))

        # S3 prefixes catch objects no row names any more (a replaced avatar
        # whose cleanup failed, a PDF rendered but never recorded). Only when a
        # bucket is configured: without one there is nothing to list, and the
        # row-named keys above stay queued and keep the founder unstamped.
        if self.storage is not None:
            for prefix in (f"attachments/{founder_id}/", f"attachments/avatars/{founder_id}/",
                           f"attachments/vision/{founder_id}/"):
                refs.append(odq.ObjectRef(KIND_S3_PREFIX, prefix))
            if self._exists("founder_reports"):
                for (report_id,) in self.db.execute(text(
                        "SELECT report_id FROM founder_reports WHERE founder_id = :fid"),
                        fid).all():
                    refs.append(odq.ObjectRef(KIND_S3_PREFIX, f"reports/{int(report_id)}/"))
        return refs

    def _founder_columns(self) -> list[dict]:
        return [dict(r) for r in self.db.execute(text(
            "SELECT column_name, is_nullable = 'YES' AS nullable, "
            "column_default IS NOT NULL AS has_default "
            "FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = 'founders' "
            "ORDER BY ordinal_position")).mappings().all()]

    @staticmethod
    def _kept(column: str) -> bool:
        return column in _FOUNDER_KEEP or column.endswith("_at") or column.startswith("deletion_")

    def _anonymise_founder(self, founder_id: int) -> None:
        sets = ["email = :email", "full_name = :name", "user_id = gen_random_uuid()"]
        for col in self._founder_columns():
            name = col["column_name"]
            if name in ("email", "full_name", "user_id") or self._kept(name):
                continue
            if col["nullable"]:
                sets.append(f'"{name}" = NULL')
            elif col["has_default"]:
                sets.append(f'"{name}" = DEFAULT')
            else:
                # A NOT NULL column with no default that nobody has classified.
                # Guessing a value could keep personal data; refusing keeps the
                # founder un-stamped until someone decides.
                raise ErasureError(f"founders.{name} is NOT NULL without a default and is "
                                   "not classified for erasure")
        self.db.execute(
            text(f"UPDATE founders SET {', '.join(sets)} WHERE founder_id = :fid"),
            {"email": _ANON_EMAIL.format(founder_id=founder_id), "name": _ANON_NAME,
             "fid": founder_id})

    def _crypto_shred(self, founder_id: int) -> int:
        """Destroy every data key the founder has (KEY_MANAGEMENT_DESIGN D-71).

        Without a configured provider, CryptoService cannot be built -- but no
        key can have been unwrapped in this process either, so there is no
        cache to evict, and the key rows are destroyed through the repository
        directly. Erasure must never depend on encryption being switched on.
        """
        from app.core.crypto import factory
        reason = "account erasure (D-90)"
        if factory.is_configured():
            receipt = factory.get_crypto_service(self.db).destroy_founder_keys(
                founder_id, actor=ERASURE_ACTOR, reason=reason, confirm=True)
            return receipt.keys_destroyed
        from app.core.crypto.repository import SqlFounderDataKeyRepository
        return SqlFounderDataKeyRepository(self.db).destroy_all(
            founder_id, actor=ERASURE_ACTOR, reason=reason, at=self._now())

    def _count(self, sql: str, params: dict) -> int:
        return int(self.db.execute(text(sql), params).scalar() or 0)

    def _check_complete(self, founder_id: int, snap: _Snapshot) -> None:
        fid = {"fid": founder_id}
        failures: list[str] = []
        for table in _HARD_DELETE_TABLES:
            if self._exists(table) and self._count(
                    f'SELECT count(*) FROM "{table}" WHERE founder_id = :fid', fid):
                failures.append(table)
        if self._exists("waitlist_registrations") and self._count(
                "SELECT count(*) FROM waitlist_registrations WHERE lower(email) = lower(:e) "
                "OR auth_user_id::text = :u", {"e": snap.email, "u": snap.user_id}):
            failures.append("waitlist_registrations")
        if self._exists("founder_data_keys") and self._count(
                "SELECT count(*) FROM founder_data_keys WHERE founder_id = :fid "
                "AND wrapped_dek IS NOT NULL", fid):
            failures.append("founder_data_keys")
        if self._exists("webhook_logs") and self._count(
                "SELECT count(*) FROM webhook_logs WHERE founder_id = :fid "
                "AND payload <> '{}'::jsonb", fid):
            failures.append("webhook_logs")
        if self._exists("audit_logs") and self._count(
                "SELECT count(*) FROM audit_logs WHERE founder_id = :fid AND "
                       "(ip_address <> '0.0.0.0' OR browser IS NOT NULL "
                       "OR action_details ? 'email')", fid):
            failures.append("audit_logs")

        leaks = [c["column_name"] for c in self._founder_columns()
                 if c["nullable"] and not self._kept(c["column_name"])
                 and c["column_name"] not in ("email", "full_name", "user_id")]
        checks = " OR ".join(f'"{c}" IS NOT NULL' for c in leaks) or "false"
        row = self.db.execute(text(
            f"SELECT email, full_name, user_id::text AS user_id, ({checks}) AS leaked "
            "FROM founders WHERE founder_id = :fid"), fid).mappings().first()
        if (row is None or row["leaked"] or row["full_name"] != _ANON_NAME
                or row["email"] != _ANON_EMAIL.format(founder_id=founder_id)
                or (not snap.anonymised and row["user_id"] == snap.user_id)):
            failures.append("founders")
        if failures:
            raise ErasureIncomplete(failures)

    def _stamp(self, founder_id: int, result: DeletionResult) -> datetime:
        now = self._now()
        fid = {"fid": founder_id, "at": now}
        self.db.execute(text("UPDATE founders SET deletion_executed_at = :at "
                             "WHERE founder_id = :fid"), fid)
        if self._exists("data_deletion_requests"):
            self.db.execute(text(
                "UPDATE data_deletion_requests SET status = 'completed', "
                "deletion_completed_at = :at WHERE founder_id = :fid "
                "AND status <> 'cancelled'"), fid)
        import json
        details = {"tables_deleted_count": len(result.hard_deleted),
                   "rows_deleted_count": sum(result.hard_deleted.values()),
                   "keys_destroyed_count": result.keys_destroyed,
                   "objects_deleted_count": result.objects_deleted}
        self.db.execute(text(
            "INSERT INTO audit_logs (founder_id, action, entity_type, entity_id, "
            "action_details, ip_address, created_at) VALUES (:fid, 'account_erased', "
            "'founder', :fid, CAST(:details AS jsonb), '0.0.0.0', :at)"),
            {**fid, "details": json.dumps(details)})
        return now
