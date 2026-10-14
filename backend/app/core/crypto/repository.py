"""Storage for wrapped founder data keys.

FounderDataKeyRepository is the only code that reads or writes
`founder_data_keys`. It stores and returns WRAPPED keys only; it never sees a
plaintext data key and never calls the key provider.

Transactions belong to the caller. The repository flushes but never commits, so
a key created while encrypting a value commits (or rolls back) together with
that value. `after_commit` lets CryptoService defer caching a freshly created
key until its row is durable: caching a key whose row is then rolled back would
let later writes use a key that does not exist, producing ciphertext nobody can
ever decrypt.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Protocol

from sqlalchemy import event, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.crypto.errors import CryptoError
from app.core.crypto.models import (
    STATUS_ACTIVE,
    STATUS_DECRYPT_ONLY,
    STATUS_DESTROYED,
    FounderDataKeyRow,
)


class ConcurrentKeyChangeError(CryptoError):
    """Another writer created or rotated the same founder/domain key first."""


@dataclass(frozen=True)
class FounderDataKeyRecord:
    founder_id: int
    domain: str
    key_version: int
    provider: str
    key_ref: str
    wrapped_dek: bytes | None = field(repr=False)
    status: str = STATUS_ACTIVE
    created_at: datetime | None = None
    rotated_at: datetime | None = None
    destroyed_at: datetime | None = None
    destroyed_by: str | None = None
    destroy_reason: str | None = None


class FounderDataKeyRepository(Protocol):
    def get_active(self, founder_id: int, domain: str) -> FounderDataKeyRecord | None: ...
    def get(self, founder_id: int, domain: str, key_version: int) -> FounderDataKeyRecord | None: ...
    def insert_first(self, record: FounderDataKeyRecord) -> bool: ...
    def rotate(self, founder_id: int, domain: str, current_version: int,
               new_record: FounderDataKeyRecord) -> None: ...
    def destroy_all(self, founder_id: int, *, actor: str, reason: str,
                    at: datetime) -> int: ...
    def list_for_founder(self, founder_id: int) -> list[FounderDataKeyRecord]: ...
    def after_commit(self, callback: Callable[[], None]) -> None: ...
    def is_uncommitted(self, founder_id: int, domain: str, key_version: int) -> bool: ...


def _rowcount(result: Any) -> int:
    """UPDATE results are CursorResults; the generic Result type hides rowcount."""
    return int(getattr(result, "rowcount", 0) or 0)


_KEY_COLUMNS = tuple(FounderDataKeyRow.__table__.c)


def _mapping_to_record(row) -> FounderDataKeyRecord:
    wrapped = row["wrapped_dek"]
    return FounderDataKeyRecord(
        founder_id=row["founder_id"], domain=row["domain"], key_version=row["key_version"],
        provider=row["provider"], key_ref=row["key_ref"],
        wrapped_dek=bytes(wrapped) if wrapped is not None else None,
        status=row["status"], created_at=row["created_at"], rotated_at=row["rotated_at"],
        destroyed_at=row["destroyed_at"], destroyed_by=row["destroyed_by"],
        destroy_reason=row["destroy_reason"])


def _to_record(row: FounderDataKeyRow) -> FounderDataKeyRecord:
    return FounderDataKeyRecord(
        founder_id=row.founder_id, domain=row.domain, key_version=row.key_version,
        provider=row.provider, key_ref=row.key_ref,
        wrapped_dek=bytes(row.wrapped_dek) if row.wrapped_dek is not None else None,
        status=row.status, created_at=row.created_at, rotated_at=row.rotated_at,
        destroyed_at=row.destroyed_at, destroyed_by=row.destroyed_by,
        destroy_reason=row.destroy_reason)


# --- SQL ---------------------------------------------------------------------

_PENDING = "ally_crypto_after_commit"
_UNCOMMITTED = "ally_crypto_uncommitted_keys"
_HOOKED = "ally_crypto_hooks_installed"


def _install_session_hooks(db: Session) -> None:
    if db.info.get(_HOOKED):
        return
    db.info[_HOOKED] = True

    def _after_commit(session: Session) -> None:
        callbacks = session.info.pop(_PENDING, [])
        session.info.pop(_UNCOMMITTED, None)
        for callback in callbacks:
            callback()

    def _after_transaction_end(session: Session, transaction) -> None:
        # A savepoint ending changes nothing; only the outermost transaction
        # decides whether new keys became durable. If it ends without
        # after_commit having consumed the queue, it rolled back.
        if transaction.nested or transaction.parent is not None:
            return
        session.info.pop(_PENDING, None)
        session.info.pop(_UNCOMMITTED, None)

    event.listen(db, "after_commit", _after_commit)
    event.listen(db, "after_transaction_end", _after_transaction_end)


class SqlFounderDataKeyRepository:
    def __init__(self, db: Session):
        self.db = db
        _install_session_hooks(db)

    # Reads use Core and run with autoflush off: they can be reached from
    # inside a flush (encryption in before_flush), where an autoflush would
    # recurse, and a Core row can never go stale in the identity map.

    def get_active(self, founder_id: int, domain: str) -> FounderDataKeyRecord | None:
        with self.db.no_autoflush:
            row = self.db.execute(
                select(*_KEY_COLUMNS).where(
                    FounderDataKeyRow.founder_id == founder_id,
                    FounderDataKeyRow.domain == domain,
                    FounderDataKeyRow.status == STATUS_ACTIVE)
            ).mappings().one_or_none()
        return _mapping_to_record(row) if row is not None else None

    def get(self, founder_id: int, domain: str, key_version: int) -> FounderDataKeyRecord | None:
        with self.db.no_autoflush:
            row = self.db.execute(
                select(*_KEY_COLUMNS).where(
                    FounderDataKeyRow.founder_id == founder_id,
                    FounderDataKeyRow.domain == domain,
                    FounderDataKeyRow.key_version == key_version)
            ).mappings().one_or_none()
        return _mapping_to_record(row) if row is not None else None

    def _mark_uncommitted(self, record: FounderDataKeyRecord) -> None:
        self.db.info.setdefault(_UNCOMMITTED, set()).add(
            (record.founder_id, record.domain, record.key_version))

    def insert_first(self, record: FounderDataKeyRecord) -> bool:
        """Insert the first key for a founder/domain. False if another writer won
        the race (the caller re-reads).

        Core INSERT inside a CONNECTION-level savepoint rather than
        session.add + session.begin_nested(): encryption runs inside the ORM
        `before_flush` hook (app/core/crypto/orm.py), where a session-level
        savepoint would start a nested flush, which SQLAlchemy forbids. The
        savepoint still keeps the caller's own transaction intact on a race.
        """
        conn = self.db.connection()
        savepoint = conn.begin_nested()
        try:
            conn.execute(insert(FounderDataKeyRow.__table__).values(
                founder_id=record.founder_id, domain=record.domain,
                key_version=record.key_version, provider=record.provider,
                key_ref=record.key_ref, wrapped_dek=record.wrapped_dek,
                status=STATUS_ACTIVE))
            savepoint.commit()
        except IntegrityError:
            savepoint.rollback()
            return False
        self._mark_uncommitted(record)
        return True

    def rotate(self, founder_id: int, domain: str, current_version: int,
               new_record: FounderDataKeyRecord) -> None:
        now = datetime.now(timezone.utc)
        try:
            with self.db.begin_nested():
                demoted = _rowcount(self.db.execute(
                    update(FounderDataKeyRow)
                    .where(FounderDataKeyRow.founder_id == founder_id,
                           FounderDataKeyRow.domain == domain,
                           FounderDataKeyRow.key_version == current_version,
                           FounderDataKeyRow.status == STATUS_ACTIVE)
                    .values(status=STATUS_DECRYPT_ONLY, rotated_at=now)
                    .execution_options(synchronize_session=False)))
                if demoted != 1:
                    raise ConcurrentKeyChangeError("active key changed during rotation")
                self.db.add(FounderDataKeyRow(
                    founder_id=new_record.founder_id, domain=new_record.domain,
                    key_version=new_record.key_version, provider=new_record.provider,
                    key_ref=new_record.key_ref, wrapped_dek=new_record.wrapped_dek,
                    status=STATUS_ACTIVE))
                self.db.flush()
        except IntegrityError:
            raise ConcurrentKeyChangeError("key version already exists") from None
        self._mark_uncommitted(new_record)

    def destroy_all(self, founder_id: int, *, actor: str, reason: str,
                    at: datetime) -> int:
        result = self.db.execute(
            update(FounderDataKeyRow)
            .where(FounderDataKeyRow.founder_id == founder_id,
                   FounderDataKeyRow.status != STATUS_DESTROYED)
            .values(status=STATUS_DESTROYED, wrapped_dek=None, destroyed_at=at,
                    destroyed_by=actor[:200], destroy_reason=reason[:500])
            .execution_options(synchronize_session=False))
        self.db.flush()
        # Rows already loaded in this session must not keep serving the old
        # wrapped key out of the identity map.
        for obj in list(self.db.identity_map.values()):
            if isinstance(obj, FounderDataKeyRow) and obj.founder_id == founder_id:
                self.db.expire(obj)
        return _rowcount(result)

    def list_for_founder(self, founder_id: int) -> list[FounderDataKeyRecord]:
        rows = self.db.execute(
            select(FounderDataKeyRow)
            .where(FounderDataKeyRow.founder_id == founder_id)
            .order_by(FounderDataKeyRow.domain, FounderDataKeyRow.key_version)
        ).scalars().all()
        # Metadata only: callers listing keys never need the wrapped material.
        return [replace(_to_record(r), wrapped_dek=None) for r in rows]

    def after_commit(self, callback: Callable[[], None]) -> None:
        self.db.info.setdefault(_PENDING, []).append(callback)

    def is_uncommitted(self, founder_id: int, domain: str, key_version: int) -> bool:
        return (founder_id, domain, key_version) in self.db.info.get(_UNCOMMITTED, set())


# --- in-memory ---------------------------------------------------------------

class InMemoryFounderDataKeyRepository:
    """Process-local repository for unit tests and DB-less tooling.

    Every write is immediately "committed", so after_commit callbacks run at
    once. Never wired into the application: the factory always builds the SQL
    repository.
    """

    def __init__(self) -> None:
        self._rows: dict[tuple[int, str, int], FounderDataKeyRecord] = {}

    def get_active(self, founder_id: int, domain: str) -> FounderDataKeyRecord | None:
        for (fid, dom, _v), rec in self._rows.items():
            if fid == founder_id and dom == domain and rec.status == STATUS_ACTIVE:
                return rec
        return None

    def get(self, founder_id: int, domain: str, key_version: int) -> FounderDataKeyRecord | None:
        return self._rows.get((founder_id, domain, key_version))

    def insert_first(self, record: FounderDataKeyRecord) -> bool:
        key = (record.founder_id, record.domain, record.key_version)
        if key in self._rows or self.get_active(record.founder_id, record.domain):
            return False
        self._rows[key] = replace(record, status=STATUS_ACTIVE,
                                  created_at=datetime.now(timezone.utc))
        return True

    def rotate(self, founder_id: int, domain: str, current_version: int,
               new_record: FounderDataKeyRecord) -> None:
        current = self._rows.get((founder_id, domain, current_version))
        if current is None or current.status != STATUS_ACTIVE:
            raise ConcurrentKeyChangeError("active key changed during rotation")
        new_key = (new_record.founder_id, new_record.domain, new_record.key_version)
        if new_key in self._rows:
            raise ConcurrentKeyChangeError("key version already exists")
        now = datetime.now(timezone.utc)
        self._rows[(founder_id, domain, current_version)] = replace(
            current, status=STATUS_DECRYPT_ONLY, rotated_at=now)
        self._rows[new_key] = replace(new_record, status=STATUS_ACTIVE, created_at=now)

    def destroy_all(self, founder_id: int, *, actor: str, reason: str,
                    at: datetime) -> int:
        count = 0
        for key, rec in list(self._rows.items()):
            if rec.founder_id == founder_id and rec.status != STATUS_DESTROYED:
                self._rows[key] = replace(rec, status=STATUS_DESTROYED, wrapped_dek=None,
                                          destroyed_at=at, destroyed_by=actor[:200],
                                          destroy_reason=reason[:500])
                count += 1
        return count

    def list_for_founder(self, founder_id: int) -> list[FounderDataKeyRecord]:
        return [replace(r, wrapped_dek=None) for k, r in sorted(self._rows.items())
                if r.founder_id == founder_id]

    def after_commit(self, callback: Callable[[], None]) -> None:
        callback()

    def is_uncommitted(self, founder_id: int, domain: str, key_version: int) -> bool:
        return False
