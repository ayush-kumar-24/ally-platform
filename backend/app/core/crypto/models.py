"""ORM model for `founder_data_keys` -- see migration c4e7a2d91f30.

One row per (founder, data domain, key version). `wrapped_dek` is the data key
encrypted under a master key (KMS CMK, or the local master in development); the
plaintext data key is never stored anywhere.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

STATUS_ACTIVE = "active"
STATUS_DECRYPT_ONLY = "decrypt_only"
STATUS_DESTROYED = "destroyed"


class FounderDataKeyRow(Base):
    __tablename__ = "founder_data_keys"
    __table_args__ = (
        CheckConstraint("key_version >= 1", name="ck_founder_data_keys_version"),
        CheckConstraint(
            "domain IN ('profile','chat','memory','diagnosis','report',"
            "'workspace','support','integration')",
            name="ck_founder_data_keys_domain"),
        CheckConstraint("provider IN ('kms','local')", name="ck_founder_data_keys_provider"),
        CheckConstraint("status IN ('active','decrypt_only','destroyed')",
                        name="ck_founder_data_keys_status"),
        # Destroyed <=> no key material. A destroyed row that still held a
        # wrapped key would make "destroyed" a label rather than a fact.
        CheckConstraint("(status = 'destroyed') = (wrapped_dek IS NULL)",
                        name="ck_founder_data_keys_destroyed_material"),
        CheckConstraint("status <> 'destroyed' OR destroyed_at IS NOT NULL",
                        name="ck_founder_data_keys_destroyed_at"),
        # At most one key a founder's domain may ENCRYPT with.
        Index("uq_founder_data_keys_one_active", "founder_id", "domain", unique=True,
              postgresql_where=text("status = 'active'")),
    )

    # No ON DELETE: erasure removes or destroys these rows explicitly, and a
    # cascade from `founders` would never fire anyway -- erasure anonymises that
    # row rather than deleting it (RETENTION_AND_ERASURE_POLICY.md §1).
    founder_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("founders.founder_id"), primary_key=True)
    domain: Mapped[str] = mapped_column(String(32), primary_key=True)
    key_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    key_ref: Mapped[str] = mapped_column(Text, nullable=False)
    wrapped_dek: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False,
                                        server_default=STATUS_ACTIVE)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                 server_default=func.now())
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    destroyed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    destroyed_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    destroy_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)

    def __repr__(self) -> str:  # never show the wrapped key
        return (f"FounderDataKeyRow(founder_id={self.founder_id}, domain={self.domain}, "
                f"key_version={self.key_version}, status={self.status})")
