"""ORM model for `pending_object_deletions` -- see migration e2b7c4d9a161.

A durable to-do list of stored objects (S3 keys, S3 prefixes, local upload
files) that must be deleted because the database rows that referenced them were
deleted: account erasure, conversation hard delete, attachment hard delete and
raw-chat retention ([RETENTION_AND_ERASURE_POLICY.md] §1 step 3, [DATA_LIFECYCLE.md]
RC-2 / RC-6).

The row is written in the SAME transaction as the database delete, so the
object's location is never lost: either the rows are still there (and still name
their object), or this queue names it. Draining the queue happens after commit
and only removes a row once the object is really gone.

Holds locations only -- storage keys built from ids (founder id, attachment
external id, report id, a random uuid filename). Never a filename the founder
chose, never content.
"""

from __future__ import annotations

from datetime import datetime

from app.db.session import Base
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

KIND_S3_OBJECT = "s3_object"
KIND_S3_PREFIX = "s3_prefix"
KIND_LOCAL_FILE = "local_file"
KIND_LOCAL_GLOB = "local_glob"
KINDS = (KIND_S3_OBJECT, KIND_S3_PREFIX, KIND_LOCAL_FILE, KIND_LOCAL_GLOB)


class PendingObjectDeletionRow(Base):
    __tablename__ = "pending_object_deletions"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('s3_object','s3_prefix','local_file','local_glob')",
            name="ck_pending_object_deletions_kind"),
        CheckConstraint(
            "reason IN ('erasure','conversation_delete','attachment_delete','retention')",
            name="ck_pending_object_deletions_reason"),
        Index("uq_pending_object_deletions_ref", "kind", "ref", unique=True),
        Index("idx_pending_object_deletions_founder", "founder_id"),
    )

    deletion_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # Deliberately no FK: a founder row is anonymised, never deleted, but the
    # queue must outlive any future change to that.
    founder_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    ref: Mapped[str] = mapped_column(String(600), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # type(exc).__name__ only -- an S3 error string can echo the request.
    last_error_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                 server_default=func.now())
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),
                                                             nullable=True)


class ErasedIdentityRow(Base):
    """A one-way tombstone for an erased founder's identity-provider subject.

    Erasure replaces founders.user_id with a fresh random uuid, so afterwards
    nothing links the old subject to any row -- which also means a still-valid
    Ally refresh token, or an upstream token minted before the IdP user was
    deleted, would look like "a founder we have not provisioned yet". This
    table lets auth tell the two apart (D-91) without keeping the identifier:
    it holds SHA-256 of the subject (a random uuid, so the hash cannot be
    reversed by guessing), and nothing else about the founder.
    """

    __tablename__ = "erased_identities"

    identity_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    erased_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                server_default=func.now())
