"""The `pending_object_deletions` queue: enqueue in the delete transaction,
drain after commit.

Why a queue and not "delete the S3 object, then the row": the two cannot be
made atomic. Deleting the object first and then failing the DB transaction
loses a founder's attachment while the row still claims it exists; deleting the
row first and then failing the S3 call leaves an object nothing points to, and
nobody will ever find it again. Writing the object's location into this table in
the SAME transaction as the row delete closes that gap: after commit the
location is durable, and the drain retries it until the object is gone.

Contract:
  * enqueue() never commits; the caller's transaction owns it.
  * drain() deletes objects and removes a queue row only after the object is
    confirmed gone (S3 delete of a missing key is a success, so re-runs are
    idempotent). It never commits either.
  * Logged as counts and error TYPES only. Keys are ids, but an S3 error string
    can echo the full request, so it is never logged or stored.

Local refs are confined to the two local-fallback image directories under
`backend/uploads/` and validated by pattern, so a queue row can never name a
path outside them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from app.core.logger import logger
from app.lifecycle.models import (
    KIND_LOCAL_FILE,
    KIND_LOCAL_GLOB,
    KIND_S3_OBJECT,
    KIND_S3_PREFIX,
    KINDS,
)
from sqlalchemy import text
from sqlalchemy.orm import Session

UPLOADS_ROOT = Path(__file__).resolve().parents[2] / "uploads"

_LOCAL_FILE = re.compile(r"^(avatars|vision)/[A-Za-z0-9][A-Za-z0-9._-]{0,250}$")
_LOCAL_GLOB = re.compile(r"^(avatars|vision)/[0-9]{1,12}\.\*$")
_S3_PREFIX = re.compile(r"^(attachments/(avatars/|vision/)?[0-9]{1,12}/|reports/[0-9]{1,12}/)$")


def rowcount(result) -> int:
    """Rows a DML statement touched. `Session.execute` is typed as returning a
    generic Result, which hides the CursorResult's rowcount."""
    return int(getattr(result, "rowcount", 0) or 0)


class InvalidObjectRef(ValueError):
    pass


@dataclass(frozen=True)
class ObjectRef:
    kind: str
    ref: str

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise InvalidObjectRef(f"unknown kind {self.kind!r}")
        if not self.ref or len(self.ref) > 600 or ".." in self.ref or self.ref.startswith("/"):
            raise InvalidObjectRef("object ref must be a relative key with no '..'")
        if self.kind == KIND_LOCAL_FILE and not _LOCAL_FILE.match(self.ref):
            raise InvalidObjectRef("local file ref outside the upload allowlist")
        if self.kind == KIND_LOCAL_GLOB and not _LOCAL_GLOB.match(self.ref):
            raise InvalidObjectRef("local glob ref must be '<dir>/<founder_id>.*'")
        if self.kind == KIND_S3_PREFIX and not _S3_PREFIX.match(self.ref):
            raise InvalidObjectRef("s3 prefix outside the founder-scoped allowlist")


def s3_object(key: str) -> ObjectRef:
    return ObjectRef(KIND_S3_OBJECT, key)


def from_storage_path(path: str | None) -> ObjectRef | None:
    """A stored-object reference as the app records it, or None.

    Vision records `s3:<key>` / `local:<filename>`; avatars and attachments
    record the bare S3 key. An unrecognised value raises rather than being
    skipped: a location we cannot parse is an object we cannot prove we deleted.
    """
    if not path:
        return None
    if path.startswith("s3:"):
        return s3_object(path[3:])
    if path.startswith("local:"):
        return ObjectRef(KIND_LOCAL_FILE, f"vision/{path[6:]}")
    return s3_object(path)


def enqueue(db: Session, refs: Iterable[ObjectRef], *, founder_id: int | None,
            reason: str) -> int:
    """Add refs to the queue inside the caller's transaction. Duplicates are
    ignored (the same object queued twice is deleted once)."""
    count = 0
    for r in refs:
        db.execute(text(
            "INSERT INTO pending_object_deletions (founder_id, kind, ref, reason) "
            "VALUES (:fid, :kind, :ref, :reason) ON CONFLICT (kind, ref) DO NOTHING"),
            {"fid": founder_id, "kind": r.kind, "ref": r.ref, "reason": reason})
        count += 1
    return count


@dataclass
class DrainResult:
    deleted: int = 0
    failed: int = 0
    remaining: int = 0
    error_types: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"deleted_count": self.deleted, "failed_count": self.failed,
                "remaining_count": self.remaining, "error_types": dict(self.error_types)}


class StorageNotConfigured(Exception):
    """An S3 ref is queued but this process has no bucket configured."""


class PrefixListingUnsupported(Exception):
    """The configured store cannot list a prefix."""


def _delete_one(kind: str, ref: str, storage, uploads_root: Path) -> None:
    ObjectRef(kind, ref)  # re-validate whatever the row says
    if kind == KIND_S3_OBJECT:
        if storage is None:
            raise StorageNotConfigured()
        permanent_delete = getattr(storage, "delete_all_versions", None)
        if permanent_delete is not None:
            permanent_delete(ref)
        else:
            storage.delete(ref)
    elif kind == KIND_S3_PREFIX:
        if storage is None:
            raise StorageNotConfigured()
        permanent_prefix_delete = getattr(storage, "delete_prefix_all_versions", None)
        if permanent_prefix_delete is not None:
            permanent_prefix_delete(ref)
            return
        lister = getattr(storage, "list_keys", None)
        if lister is None:
            raise PrefixListingUnsupported()
        for key in lister(ref):
            if not key.startswith(ref):
                raise InvalidObjectRef("listing returned a key outside its prefix")
            storage.delete(key)
    elif kind == KIND_LOCAL_FILE:
        (uploads_root / ref).unlink(missing_ok=True)
    elif kind == KIND_LOCAL_GLOB:
        directory, pattern = ref.split("/", 1)
        for p in (uploads_root / directory).glob(pattern):
            p.unlink(missing_ok=True)


def drain(db: Session, storage, *, founder_id: int | None = None, limit: int = 500,
          uploads_root: Path | None = None) -> DrainResult:
    """Try every queued deletion (for one founder, or all). Never commits."""
    root = uploads_root or UPLOADS_ROOT
    scope = "WHERE founder_id = :fid" if founder_id is not None else ""
    params: dict = {"fid": founder_id, "lim": int(limit)}
    rows = db.execute(text(
        f"SELECT deletion_id, kind, ref FROM pending_object_deletions {scope} "
        "ORDER BY deletion_id LIMIT :lim FOR UPDATE SKIP LOCKED"), params).all()
    result = DrainResult()
    now = datetime.now(timezone.utc)
    for deletion_id, kind, ref in rows:
        try:
            _delete_one(kind, ref, storage, root)
        except Exception as exc:  # noqa: BLE001 -- recorded and retried, never lost
            name = type(exc).__name__
            result.failed += 1
            result.error_types[name] = result.error_types.get(name, 0) + 1
            db.execute(text(
                "UPDATE pending_object_deletions SET attempts = attempts + 1, "
                "last_error_type = :e, last_attempt_at = :at WHERE deletion_id = :id"),
                {"e": name[:100], "at": now, "id": deletion_id})
            continue
        db.execute(text("DELETE FROM pending_object_deletions WHERE deletion_id = :id"),
                   {"id": deletion_id})
        result.deleted += 1
    result.remaining = int(db.execute(
        text(f"SELECT count(*) FROM pending_object_deletions {scope}"), params).scalar() or 0)
    if rows:
        logger.info("object deletion queue drained",
                    extra={"deleted_count": result.deleted, "failed_count": result.failed,
                           "remaining_count": result.remaining})
    return result
