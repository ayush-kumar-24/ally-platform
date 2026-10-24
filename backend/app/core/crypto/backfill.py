"""Step 9: convert existing rows between plaintext and the Day 3 encrypted form.

    encrypt   legacy plaintext row  -> `<column>_enc` envelope + placeholder
    decrypt   `<column>_enc` row    -> plaintext column, `_enc` cleared (ROLLBACK)
    verify    count what is left in each form; sample-decrypt encrypted rows

Plan, rollback procedure and operating limits: docs/security/STEP9_BACKFILL_PLAN.md.

Everything here reuses the Day 3 machinery instead of re-implementing it:

  * WHICH fields, and their placeholders, come from the ORM's EncryptedAttribute
    declarations (models/*.py) and therefore from catalog.py. `field_specs()`
    fails if the two ever disagree, so a field added to the catalog cannot be
    silently skipped by the backfill.
  * HOW values are sealed is CryptoService (factory.get_crypto_service), with the
    same (domain, table, column) AAD binding as every live write. Founder data
    keys are created in founder_data_keys on first use, inside the batch's own
    transaction, exactly as for a live write.
  * The founder_reports projections come from crypto/projections.py, the same
    function the report writer uses.

Safety properties:

  * One runner at a time: a session-level Postgres advisory lock, held on its
    own connection for the whole run. A second runner exits immediately.
  * Each batch is ONE transaction: rows locked FOR UPDATE (bounded by
    lock_timeout so a busy row cannot stall the job), converted, and the
    progress cursor advanced, all committed together. A crash loses at most the
    uncommitted batch, which simply runs again.
  * Idempotent: rows are selected by their current form, never by memory of
    previous runs. A converted row no longer matches; re-running is a no-op.
  * A failing batch is rolled back and retried one row per transaction, so one
    bad row (destroyed key, oversize value, lock timeout) is recorded in
    crypto_backfill_failures and skipped, and the rest proceed. A SYSTEMIC
    failure (provider unavailable, database gone, storage not configured)
    aborts the run instead of recording thousands of identical row failures.
  * Nothing here ever logs, prints or stores a value, a ciphertext or a
    founder_id -- only field names, counts, primary keys and error classes.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Integer, text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import factory
from app.core.crypto.catalog import ATTACHMENT_CONTENT, BY_TABLE
from app.core.crypto.errors import EncryptionUnavailableError
from app.core.crypto.fields import EncryptedField, json_text
from app.core.crypto.projections import business_dna_projections
from app.core.logger import logger

MODE_ENCRYPT = "encrypt"
MODE_DECRYPT = "decrypt"
MODES = (MODE_ENCRYPT, MODE_DECRYPT)

#: pg advisory lock id for "a crypto backfill is running" (any constant bigint).
ADVISORY_LOCK_ID = 7_301_091_009

ATTACHMENTS_KEY = "file_uploads.content"
ATTACHMENT_MARKER = "ally1.chat"  # == sql_repository.ATTACHMENT_ENCRYPTION_MARKER

DEFAULT_BATCH_SIZE = 200
DEFAULT_ATTACHMENT_BATCH_SIZE = 20
MAX_BATCH_SIZE = 2000
DEFAULT_MAX_FAILURES = 100
DEFAULT_LOCK_TIMEOUT_MS = 5000
DEFAULT_STATEMENT_TIMEOUT_MS = 60000


class BackfillRefused(RuntimeError):
    """A precondition is not met; nothing was changed."""


class BackfillLocked(BackfillRefused):
    """Another backfill holds the advisory lock."""


class BackfillAborted(RuntimeError):
    """A systemic failure stopped the run. Committed batches stay committed."""


class _SystemicError(RuntimeError):
    """Raised inside a row conversion when retrying other rows is pointless."""


# =============================================================================
# what to convert
# =============================================================================

@dataclass(frozen=True)
class FieldSpec:
    key: str                 # "<table>.<column>", the progress/failure key
    field: EncryptedField
    pk: str
    pk_is_int: bool
    is_json: bool
    placeholder: Any
    projections: bool = False  # founder_reports.business_dna feeds two projections

    @property
    def table(self) -> str:
        return self.field.table

    @property
    def plain(self) -> str:
        return self.field.column

    @property
    def enc(self) -> str:
        return self.field.enc_column


def field_specs() -> tuple[FieldSpec, ...]:
    """Every text/JSON field the ORM encrypts, in catalog order.

    Built from the models' EncryptedAttribute declarations so placeholders are
    the ones live writes use. Raises if the ORM and catalog.BY_TABLE disagree.
    """
    import app.models  # noqa: F401 -- registers every mapped class
    from app.core.crypto.orm import encrypted_attributes
    from app.db.session import Base

    found: dict[str, FieldSpec] = {}
    for mapper in Base.registry.mappers:
        cls = mapper.class_
        table = mapper.local_table
        for attr in encrypted_attributes(cls):
            f = attr.field
            key = f"{f.table}.{f.column}"
            if key in found:
                continue
            if f.table != table.name or f.column not in table.c or f.enc_column not in table.c:
                raise RuntimeError(f"{cls.__name__}: {key} does not match its mapped table")
            pk_cols = list(mapper.primary_key)
            if len(pk_cols) != 1:
                raise RuntimeError(f"{table.name}: backfill needs a single-column primary key")
            pk = pk_cols[0]
            found[key] = FieldSpec(
                key=key, field=f, pk=pk.name, pk_is_int=isinstance(pk.type, Integer),
                is_json=attr.json, placeholder=attr.placeholder,
                projections=(key == "founder_reports.business_dna"))

    ordered: list[FieldSpec] = []
    for table, specs in BY_TABLE.items():
        for f, is_json in specs:
            key = f"{f.table}.{f.column}"
            spec = found.pop(key, None)
            if spec is None:
                raise RuntimeError(f"catalog field {key} has no EncryptedAttribute on any model")
            if spec.is_json != is_json:
                raise RuntimeError(f"{key}: catalog and ORM disagree on JSON")
            ordered.append(spec)
    if found:
        raise RuntimeError(f"EncryptedAttribute(s) missing from catalog.BY_TABLE: {sorted(found)}")
    return tuple(ordered)


def all_field_keys() -> tuple[str, ...]:
    return tuple(s.key for s in field_specs()) + (ATTACHMENTS_KEY,)


# =============================================================================
# results
# =============================================================================

@dataclass
class FieldResult:
    key: str
    mode: str
    converted: int = 0
    failed: int = 0
    batches: int = 0
    finished: bool = False
    error_types: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"field": self.key, "mode": self.mode, "converted": self.converted,
                "failed": self.failed, "batches": self.batches, "finished": self.finished,
                "error_types": dict(self.error_types)}


# =============================================================================
# the runner
# =============================================================================

def _error_type(exc: BaseException) -> str:
    if isinstance(exc, _SystemicError):
        return str(exc)
    orig = getattr(exc, "orig", None)
    return type(orig).__name__ if orig is not None else type(exc).__name__


def _is_row_level_db_error(exc: BaseException) -> bool:
    """Lock / statement timeouts and data errors are about ONE row; anything else
    from the database (connection lost, server shutting down) is systemic."""
    if not isinstance(exc, DBAPIError):
        return True
    name = _error_type(exc)
    if name in ("LockNotAvailable", "QueryCanceled", "StringDataRightTruncation",
                "NumericValueOutOfRange", "InvalidTextRepresentation", "DataError",
                "CheckViolation", "NotNullViolation"):
        return True
    return not isinstance(exc, OperationalError) and not exc.connection_invalidated


class Backfill:
    """Runs one mode over a set of fields. Not thread-safe; one per process."""

    def __init__(self, session_factory: Callable[[], Session], *, mode: str,
                 batch_size: int = DEFAULT_BATCH_SIZE,
                 attachment_batch_size: int = DEFAULT_ATTACHMENT_BATCH_SIZE,
                 max_rows: int | None = None, sleep_seconds: float = 0.0,
                 max_failures: int = DEFAULT_MAX_FAILURES,
                 lock_timeout_ms: int = DEFAULT_LOCK_TIMEOUT_MS,
                 statement_timeout_ms: int = DEFAULT_STATEMENT_TIMEOUT_MS,
                 retry_failures: bool = False, restart: bool = False,
                 storage=None, storage_factory: Callable[[], Any] | None = None):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        for name, value in (("batch_size", batch_size),
                            ("attachment_batch_size", attachment_batch_size)):
            if not 1 <= value <= MAX_BATCH_SIZE:
                raise ValueError(f"{name} must be between 1 and {MAX_BATCH_SIZE}")
        if max_rows is not None and max_rows < 1:
            raise ValueError("max_rows must be positive")
        self.session_factory = session_factory
        self.mode = mode
        self.batch_size = batch_size
        self.attachment_batch_size = attachment_batch_size
        self.max_rows = max_rows
        self.sleep_seconds = max(0.0, sleep_seconds)
        self.max_failures = max(0, max_failures)
        self.lock_timeout_ms = lock_timeout_ms
        self.statement_timeout_ms = statement_timeout_ms
        self.retry_failures = retry_failures
        self.restart = restart
        self._storage = storage
        self._storage_factory = storage_factory
        self._rows_this_run = 0
        self._failures_this_run = 0

    # --- entry point ------------------------------------------------------------

    def run(self, fields: Iterable[str] | None = None) -> list[FieldResult]:
        check_preconditions(self.mode)
        specs = {s.key: s for s in field_specs()}
        wanted = list(fields) if fields else list(specs) + [ATTACHMENTS_KEY]
        unknown = [k for k in wanted if k not in specs and k != ATTACHMENTS_KEY]
        if unknown:
            raise ValueError(f"unknown field(s): {unknown}")

        db = self.session_factory()
        from app.db.session import set_admin_rls_context
        set_admin_rls_context(db)  # every later transaction re-applies it (after_begin)
        lock_conn = db.get_bind().connect()
        try:
            if not lock_conn.execute(text("SELECT pg_try_advisory_lock(:k)"),
                                     {"k": ADVISORY_LOCK_ID}).scalar():
                raise BackfillLocked("another crypto backfill is running")
            lock_conn.commit()  # the lock is session-level; hold no transaction open
            self._service = factory.get_crypto_service(db)
            results = []
            for key in wanted:
                if self.max_rows is not None and self._rows_this_run >= self.max_rows:
                    break
                spec = specs.get(key)
                result = self._run_field(db, spec, key)
                results.append(result)
                logger.info("crypto backfill field", extra={"path": json.dumps(result.as_dict())})
            return results
        finally:
            try:
                db.rollback()
                db.close()
            finally:
                try:
                    lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"),
                                      {"k": ADVISORY_LOCK_ID})
                    lock_conn.commit()
                finally:
                    lock_conn.close()

    # --- one field ----------------------------------------------------------------

    def _run_field(self, db: Session, spec: FieldSpec | None, key: str) -> FieldResult:
        result = FieldResult(key=key, mode=self.mode)
        is_int = spec.pk_is_int if spec is not None else True
        cursor = self._start_progress(db, key, is_int)
        limit = self.attachment_batch_size if spec is None else self.batch_size
        retry_pks = self._open_failures(db, key, is_int) if self.retry_failures else None
        try:
            while True:
                if self.max_rows is not None:
                    remaining = self.max_rows - self._rows_this_run
                    if remaining <= 0:
                        self._set_status(db, key, "stopped")
                        return result
                    limit = min(limit, remaining)
                if retry_pks is not None:
                    batch_pks, retry_pks = retry_pks[:limit], retry_pks[limit:]
                    if not batch_pks:
                        break
                    last = self._batch(db, spec, key, cursor, limit, result, only=batch_pks)
                else:
                    last = self._batch(db, spec, key, cursor, limit, result)
                    if last is None:
                        break
                    cursor = last
                result.batches += 1
                if self.sleep_seconds:
                    time.sleep(self.sleep_seconds)
        except BackfillAborted as exc:
            self._set_status(db, key, "aborted", error_type=str(exc))
            raise
        result.finished = True
        self._set_status(db, key, "done")
        return result

    def _batch(self, db: Session, spec: FieldSpec | None, key: str, cursor: Any,
               limit: int, result: FieldResult, *, only: list | None = None) -> Any:
        """Convert one batch. Returns the last primary key seen, or None when the
        field has nothing left after `cursor`."""
        rows = self._select_batch(db, spec, cursor, limit, only)
        if not rows:
            if only:
                # Retry mode: these rows no longer need converting (fixed or
                # deleted since they failed), so their failures are resolved.
                self._timeouts(db)
                self._resolve(db, key, only)
                db.commit()
            else:
                db.rollback()
            return None
        last_pk = rows[-1]["pk"]
        written: list[str] = []   # storage keys put in this transaction
        try:
            for row in rows:
                self._convert(db, spec, row, written)
            self._advance(db, key, last_pk if only is None else None, len(rows), 0)
            self._resolve(db, key, list(only) if only else [r["pk"] for r in rows])
            db.commit()
        except Exception as exc:  # noqa: BLE001 -- classified below
            db.rollback()
            self._discard_objects(written)
            if self._systemic(exc):
                raise BackfillAborted(_error_type(exc)) from None
            # Isolate the bad row(s): one row per transaction.
            converted = failed = 0
            for row in rows:
                ok = self._one_row(db, spec, key, row["pk"], result)
                converted += ok
                failed += (not ok)
            self._timeouts(db)
            self._advance(db, key, last_pk if only is None else None, 0, 0)
            db.commit()
            result.converted += converted
            self._rows_this_run += len(rows)
            return last_pk
        result.converted += len(rows)
        self._rows_this_run += len(rows)
        return last_pk

    def _select_batch(self, db: Session, spec, cursor: Any, limit: int, only) -> list:
        """The batch's rows, locked. A lock timeout here means a live request
        holds one of them: back off and try again a few times, then stop the
        run rather than skip rows silently."""
        for attempt in range(4):
            try:
                self._timeouts(db)
                return self._select(db, spec, cursor, limit, only=only)
            except DBAPIError as exc:
                db.rollback()
                if _error_type(exc) not in ("LockNotAvailable", "QueryCanceled") or attempt == 3:
                    raise BackfillAborted(_error_type(exc)) from None
                time.sleep(0.5 * (2 ** attempt))
        raise AssertionError("unreachable")

    def _one_row(self, db: Session, spec, key: str, pk: Any, result: FieldResult) -> bool:
        written: list[str] = []
        try:
            self._timeouts(db)
            rows = self._select(db, spec, None, 1, only=[pk])
            if rows:
                self._convert(db, spec, rows[0], written)
                self._advance(db, key, None, 1, 0)
            self._resolve(db, key, [pk])
            db.commit()
            return True
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            self._discard_objects(written)
            if self._systemic(exc):
                raise BackfillAborted(_error_type(exc)) from None
            etype = _error_type(exc)
            result.failed += 1
            result.error_types[etype] = result.error_types.get(etype, 0) + 1
            self._record_failure(db, key, pk, etype)
            self._failures_this_run += 1
            logger.warning("crypto backfill row failed",
                           extra={"path": f"{key} pk={pk} {self.mode}", "error_type": etype})
            if self._failures_this_run > self.max_failures:
                raise BackfillAborted(f"more than {self.max_failures} row failures") from None
            return False

    def _systemic(self, exc: BaseException) -> bool:
        if isinstance(exc, (_SystemicError, EncryptionUnavailableError)):
            return True
        if isinstance(exc, DBAPIError):
            return not _is_row_level_db_error(exc)
        return False

    def _timeouts(self, db: Session) -> None:
        db.execute(text(f"SET LOCAL lock_timeout = {int(self.lock_timeout_ms)}"))
        db.execute(text(f"SET LOCAL statement_timeout = {int(self.statement_timeout_ms)}"))

    # --- select -------------------------------------------------------------------

    def _select(self, db: Session, spec: FieldSpec | None, cursor: Any, limit: int, *,
                only: list | None = None) -> list:
        if spec is None:
            return self._select_attachments(db, cursor, limit, only)
        pk, plain, enc, table = spec.pk, spec.plain, spec.enc, spec.table
        if self.mode == MODE_ENCRYPT:
            # "No ciphertext" is the same rule as fields.has_ciphertext ('' = none).
            # A JSON null (jsonb_typeof = 'null') is a placeholder / no value,
            # exactly like SQL NULL: there is nothing to encrypt.
            where = f'("{enc}" IS NULL OR "{enc}" = \'\') AND "{plain}" IS NOT NULL'
            if spec.is_json:
                where += f" AND jsonb_typeof(\"{plain}\") <> 'null'"
            cols = f'"{plain}" AS value'
            if spec.projections:
                cols += ", business_health_band AS band, has_red_flags AS flags"
        else:
            where = f'"{enc}" IS NOT NULL AND "{enc}" <> \'\''
            cols = f'"{enc}" AS value'
        params: dict[str, Any] = {"lim": limit}
        if only is not None:
            where += f' AND "{pk}" = ANY(:only)'
            params["only"] = list(only)
        elif cursor is not None:
            where += f' AND "{pk}" > :after'
            params["after"] = cursor
        return db.execute(text(
            f'SELECT "{pk}" AS pk, founder_id, {cols} FROM public."{table}" '
            f'WHERE {where} ORDER BY "{pk}" LIMIT :lim FOR UPDATE'), params).mappings().all()

    def _select_attachments(self, db: Session, cursor: Any, limit: int, only) -> list:
        if self.mode == MODE_ENCRYPT:
            where = ("content_encryption IS NULL AND "
                     "(content IS NOT NULL OR storage_path IS NOT NULL)")
        else:
            where = "content_encryption IS NOT NULL"
        params: dict[str, Any] = {"lim": limit}
        if only is not None:
            where += " AND upload_id = ANY(:only)"
            params["only"] = [int(p) for p in only]
        elif cursor is not None:
            where += " AND upload_id > :after"
            params["after"] = cursor
        return db.execute(text(
            "SELECT upload_id AS pk, founder_id, external_id, file_name, file_type, content, "
            f"storage_path, content_encryption FROM public.file_uploads WHERE {where} "
            "ORDER BY upload_id LIMIT :lim FOR UPDATE"), params).mappings().all()

    # --- convert one row ---------------------------------------------------------

    def _convert(self, db: Session, spec: FieldSpec | None, row, written: list[str]) -> None:
        if spec is None:
            self._convert_attachment(db, row, written)
            return
        svc, f, fid = self._service, spec.field, int(row["founder_id"])
        params: dict[str, Any] = {"pk": row["pk"]}
        sets: list[str] = []
        if self.mode == MODE_ENCRYPT:
            value = row["value"]
            if spec.is_json:
                params["env"] = svc.encrypt_json(f.domain, fid, value, table=f.table,
                                                 column=f.column)
                params["ph"] = None if spec.placeholder is None else json_text(spec.placeholder)
                sets.append(f'"{spec.plain}" = CAST(:ph AS jsonb)')
            else:
                params["env"] = svc.encrypt(f.domain, fid, value, table=f.table, column=f.column)
                params["ph"] = spec.placeholder
                sets.append(f'"{spec.plain}" = :ph')
            sets.append(f'"{spec.enc}" = :env')
            if spec.projections and row["flags"] is None:
                # A row written before the projection columns existed: derive them
                # from the plaintext NOW, before it is replaced by the placeholder,
                # with the writer's own function. Rows that already carry
                # projections keep them (they were computed from this same value).
                band, flags = business_dna_projections(value)
                params["band"], params["flags"] = band, flags
                sets.append("business_health_band = :band")
                sets.append("has_red_flags = :flags")
        else:
            if spec.is_json:
                value = svc.decrypt_json(f.domain, fid, row["value"], table=f.table,
                                         column=f.column)
                params["v"] = None if value is None else json_text(value)
                sets.append(f'"{spec.plain}" = CAST(:v AS jsonb)')
            else:
                params["v"] = svc.decrypt(f.domain, fid, row["value"], table=f.table,
                                          column=f.column)
                sets.append(f'"{spec.plain}" = :v')
            sets.append(f'"{spec.enc}" = NULL')
        db.execute(text(f'UPDATE public."{spec.table}" SET {", ".join(sets)} '
                        f'WHERE "{spec.pk}" = :pk'), params)

    def _convert_attachment(self, db: Session, row, written: list[str]) -> None:
        from app.ai_chat.attachments.metadata import extension_of
        from app.lifecycle import object_deletions as odq

        svc, f, fid = self._service, ATTACHMENT_CONTENT, int(row["founder_id"])
        old_path = row["storage_path"]
        if self.mode == MODE_DECRYPT and row["content_encryption"] != ATTACHMENT_MARKER:
            raise ValueError("unknown attachment encryption marker")
        if old_path:
            storage = self._get_storage()
            data = storage.get(old_path)
            if data is None:
                raise LookupError("attachment object missing from storage")
        else:
            data = row["content"]
            if data is None:
                raise LookupError("attachment has no bytes")
        data = bytes(data)
        if self.mode == MODE_ENCRYPT:
            body = svc.encrypt_bytes(f.domain, fid, data, table=f.table, column=f.column)
            marker, put_type = ATTACHMENT_MARKER, "application/octet-stream"
            # Random suffix: a key is never reused, so a deletion still queued for
            # an earlier key can never hit this object. No plaintext extension.
            new_key = f"attachments/{fid}/{row['external_id']}.{uuid.uuid4().hex[:12]}.ally1"
        else:
            body = svc.decrypt_bytes(f.domain, fid, data, table=f.table, column=f.column)
            marker, put_type = None, row["file_type"] or "application/octet-stream"
            ext = extension_of(row["file_name"] or "")
            new_key = (f"attachments/{fid}/{row['external_id']}.{uuid.uuid4().hex[:12]}"
                       + (f".{ext}" if ext else ""))
        if old_path:
            # Write the new object first; the row points at it only once the
            # transaction commits, and the old object is deleted only through the
            # queue entry committed in that same transaction. A rollback leaves
            # an unreferenced new object, which _discard_objects removes.
            storage.put(new_key, body, content_type=put_type)
            written.append(new_key)
            db.execute(text(
                "UPDATE public.file_uploads SET storage_path = :p, content = NULL, "
                "content_encryption = :m, updated_at = now() WHERE upload_id = :pk"),
                {"p": new_key, "m": marker, "pk": row["pk"]})
            odq.enqueue(db, [odq.s3_object(old_path)], founder_id=fid,
                        reason="attachment_delete")
        else:
            db.execute(text(
                "UPDATE public.file_uploads SET content = :c, content_encryption = :m, "
                "updated_at = now() WHERE upload_id = :pk"),
                {"c": body, "m": marker, "pk": row["pk"]})

    def _get_storage(self):
        if self._storage is None and self._storage_factory is not None:
            self._storage = self._storage_factory()
        if self._storage is None:
            raise _SystemicError("StorageNotConfigured")
        return self._storage

    def _discard_objects(self, keys: list[str]) -> None:
        for key in keys:
            try:
                self._storage.delete(key)
            except Exception as exc:  # noqa: BLE001 -- unreferenced object; log, go on
                logger.warning("crypto backfill could not remove an orphan object",
                               extra={"path": key, "error_type": type(exc).__name__})

    # --- progress / failures -----------------------------------------------------

    def _start_progress(self, db: Session, key: str, is_int: bool) -> Any:
        self._timeouts(db)
        row = db.execute(text(
            "SELECT cursor FROM crypto_backfill_progress WHERE field = :f AND mode = :m"),
            {"f": key, "m": self.mode}).first()
        if row is None:
            db.execute(text(
                "INSERT INTO crypto_backfill_progress (field, mode) VALUES (:f, :m)"),
                {"f": key, "m": self.mode})
            cursor = None
        elif self.restart:
            db.execute(text(
                "UPDATE crypto_backfill_progress SET cursor = NULL, status = 'running', "
                "started_at = now(), updated_at = now(), finished_at = NULL, "
                "last_error_type = NULL WHERE field = :f AND mode = :m"),
                {"f": key, "m": self.mode})
            cursor = None
        else:
            db.execute(text(
                "UPDATE crypto_backfill_progress SET status = 'running', updated_at = now(), "
                "finished_at = NULL WHERE field = :f AND mode = :m"), {"f": key, "m": self.mode})
            cursor = row[0]
            if cursor is not None and is_int:
                cursor = int(cursor)
        db.commit()
        return cursor

    def _advance(self, db: Session, key: str, cursor: Any, converted: int, failed: int) -> None:
        sets = ["rows_converted = rows_converted + :c", "rows_failed = rows_failed + :x",
                "updated_at = now()"]
        params: dict[str, Any] = {"f": key, "m": self.mode, "c": converted, "x": failed}
        if cursor is not None:
            sets.append("cursor = :cur")
            params["cur"] = str(cursor)
        db.execute(text(f"UPDATE crypto_backfill_progress SET {', '.join(sets)} "
                        "WHERE field = :f AND mode = :m"), params)

    def _set_status(self, db: Session, key: str, status: str, *,
                    error_type: str | None = None) -> None:
        db.rollback()
        self._timeouts(db)
        db.execute(text(
            "UPDATE crypto_backfill_progress SET status = :s, updated_at = now(), "
            "finished_at = CASE WHEN :done THEN now() ELSE finished_at END, "
            "last_error_type = COALESCE(CAST(:e AS varchar), last_error_type) "
            "WHERE field = :f AND mode = :m"),
            {"s": status, "done": status == "done", "e": error_type, "f": key, "m": self.mode})
        db.commit()

    def _record_failure(self, db: Session, key: str, pk: Any, etype: str) -> None:
        self._timeouts(db)
        db.execute(text(
            "INSERT INTO crypto_backfill_failures (field, mode, row_pk, error_type) "
            "VALUES (:f, :m, :pk, :e) ON CONFLICT (field, mode, row_pk) DO UPDATE SET "
            "error_type = EXCLUDED.error_type, attempts = crypto_backfill_failures.attempts + 1, "
            "last_seen_at = now(), resolved_at = NULL"),
            {"f": key, "m": self.mode, "pk": str(pk), "e": etype})
        self._advance(db, key, None, 0, 1)
        db.commit()

    def _resolve(self, db: Session, key: str, pks: list) -> None:
        db.execute(text(
            "UPDATE crypto_backfill_failures SET resolved_at = now() "
            "WHERE field = :f AND mode = :m AND row_pk = ANY(:pks) AND resolved_at IS NULL"),
            {"f": key, "m": self.mode, "pks": [str(p) for p in pks]})

    def _open_failures(self, db: Session, key: str, is_int: bool) -> list:
        rows = db.execute(text(
            "SELECT row_pk FROM crypto_backfill_failures WHERE field = :f AND mode = :m "
            "AND resolved_at IS NULL ORDER BY row_pk"), {"f": key, "m": self.mode}).scalars().all()
        db.commit()
        return sorted(int(p) if is_int else p for p in rows)


# =============================================================================
# preconditions
# =============================================================================

def check_preconditions(mode: str) -> None:
    """Refuse to start when the run could not converge or would lose data.

    encrypt  needs a provider AND ALLY_ENCRYPT_NEW_WRITES on: otherwise the app
             is (or is about to be) writing plaintext, and the backfill would
             chase it forever.
    decrypt  needs a provider (to read the ciphertext) AND ALLY_ENCRYPT_NEW_WRITES
             off: otherwise the app keeps producing new ciphertext behind the
             rollback. The job reads the SAME env file as the app.
    """
    if not factory.is_configured():
        raise BackfillRefused("ALLY_KEY_PROVIDER is not configured; the backfill needs the "
                              "key provider in both directions")
    writes_on = bool(getattr(settings, "ALLY_ENCRYPT_NEW_WRITES", True))
    if mode == MODE_ENCRYPT and not writes_on:
        raise BackfillRefused("ALLY_ENCRYPT_NEW_WRITES is false: the app is writing plaintext "
                              "(a rollback is in progress?); refusing to encrypt")
    if mode == MODE_DECRYPT and writes_on:
        raise BackfillRefused("set ALLY_ENCRYPT_NEW_WRITES=false in the app AND this job "
                              "before decrypting, or new writes keep producing ciphertext")


# =============================================================================
# verify / status
# =============================================================================

@dataclass
class FieldVerification:
    key: str
    plaintext_rows: int = 0      # still need encrypting
    encrypted_rows: int = 0      # still need decrypting (for a rollback)
    empty_rows: int = 0          # SQL NULL / JSON null / no bytes: nothing to convert
    json_null_placeholders: int = 0
    sampled: int = 0
    sample_failures: int = 0
    sample_error_types: dict[str, int] = field(default_factory=dict)
    open_failures: int = 0
    projection_gaps: int = 0     # founder_reports only; see verify()

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def verify(db: Session, *, sample: int = 20, fields: Iterable[str] | None = None
           ) -> list[FieldVerification]:
    """Counts per field, plus a sample decrypt of encrypted rows. Read-only.

    The sample proves the ciphertext is readable with the CURRENT provider and
    keys -- the check to run before deleting a backup or clearing plaintext.
    Needs a configured provider only when `sample` > 0 and ciphertext exists.
    """
    from app.db.session import set_admin_rls_context
    set_admin_rls_context(db)
    specs = field_specs()
    wanted = set(fields) if fields else None
    out: list[FieldVerification] = []
    svc = factory.get_crypto_service(db) if sample and factory.is_configured() else None
    for spec in specs:
        if wanted is not None and spec.key not in wanted:
            continue
        v = FieldVerification(key=spec.key)
        plain, enc, t = spec.plain, spec.enc, spec.table
        has_enc = f'("{enc}" IS NOT NULL AND "{enc}" <> \'\')'
        has_value = f'"{plain}" IS NOT NULL'
        if spec.is_json:
            has_value += f" AND jsonb_typeof(\"{plain}\") <> 'null'"
        jnull = (f"count(*) FILTER (WHERE jsonb_typeof(\"{plain}\") = 'null')"
                 if spec.is_json else "0")
        r = db.execute(text(
            f"SELECT count(*) FILTER (WHERE NOT {has_enc} AND {has_value}) AS p, "
            f"count(*) FILTER (WHERE {has_enc}) AS e, "
            f"count(*) FILTER (WHERE NOT {has_enc} AND NOT ({has_value})) AS z, "
            f"{jnull} AS j FROM public.\"{t}\"")).mappings().one()
        v.plaintext_rows, v.encrypted_rows, v.empty_rows = int(r["p"]), int(r["e"]), int(r["z"])
        v.json_null_placeholders = int(r["j"])
        if spec.projections:
            # Rows whose red-flag test would read wrong: business_dna is no longer
            # readable by SQL (encrypted) yet has_red_flags was never set from a dict.
            v.projection_gaps = int(db.execute(text(
                f"SELECT count(*) FROM public.founder_reports WHERE {has_enc} "
                "AND has_red_flags IS NULL")).scalar())
        if svc is not None and v.encrypted_rows and sample:
            rows = db.execute(text(
                f'SELECT founder_id, "{enc}" AS value FROM public."{t}" WHERE {has_enc} '
                "ORDER BY random() LIMIT :n"), {"n": sample}).mappings().all()
            for row in rows:
                v.sampled += 1
                try:
                    opener = svc.decrypt_json if spec.is_json else svc.decrypt
                    opener(spec.field.domain, int(row["founder_id"]), row["value"],
                           table=t, column=plain)
                except Exception as exc:  # noqa: BLE001
                    v.sample_failures += 1
                    name = type(exc).__name__
                    v.sample_error_types[name] = v.sample_error_types.get(name, 0) + 1
        v.open_failures = _open_failure_count(db, spec.key)
        out.append(v)

    if wanted is None or ATTACHMENTS_KEY in wanted:
        v = FieldVerification(key=ATTACHMENTS_KEY)
        r = db.execute(text(
            "SELECT count(*) FILTER (WHERE content_encryption IS NULL AND "
            "  (content IS NOT NULL OR storage_path IS NOT NULL)) AS p, "
            "count(*) FILTER (WHERE content_encryption IS NOT NULL) AS e, "
            "count(*) FILTER (WHERE content IS NULL AND storage_path IS NULL) AS z "
            "FROM public.file_uploads")).mappings().one()
        v.plaintext_rows, v.encrypted_rows, v.empty_rows = int(r["p"]), int(r["e"]), int(r["z"])
        if svc is not None and v.encrypted_rows and sample:
            rows = db.execute(text(
                "SELECT founder_id, content FROM public.file_uploads "
                "WHERE content_encryption IS NOT NULL AND content IS NOT NULL "
                "ORDER BY random() LIMIT :n"), {"n": sample}).mappings().all()
            for row in rows:  # inline only; S3 bodies are sampled by the app's own reads
                v.sampled += 1
                try:
                    svc.decrypt_bytes(ATTACHMENT_CONTENT.domain, int(row["founder_id"]),
                                      bytes(row["content"]), table="file_uploads",
                                      column="content")
                except Exception as exc:  # noqa: BLE001
                    v.sample_failures += 1
                    name = type(exc).__name__
                    v.sample_error_types[name] = v.sample_error_types.get(name, 0) + 1
        v.open_failures = _open_failure_count(db, ATTACHMENTS_KEY)
        out.append(v)
    db.rollback()
    return out


def _open_failure_count(db: Session, key: str) -> int:
    return int(db.execute(text(
        "SELECT count(*) FROM crypto_backfill_failures WHERE field = :f "
        "AND resolved_at IS NULL"), {"f": key}).scalar())


def status(db: Session) -> list[dict]:
    from app.db.session import set_admin_rls_context
    set_admin_rls_context(db)
    rows = db.execute(text(
        "SELECT field, mode, cursor, rows_converted, rows_failed, status, last_error_type, "
        "started_at, updated_at, finished_at FROM crypto_backfill_progress "
        "ORDER BY mode, field")).mappings().all()
    db.rollback()
    return [dict(r) for r in rows]
