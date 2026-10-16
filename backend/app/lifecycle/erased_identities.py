"""Tombstones for erased identities (D-91). See models.ErasedIdentityRow."""

from __future__ import annotations

import hashlib

from sqlalchemy import text
from sqlalchemy.orm import Session

_DOMAIN = b"ally-erased-identity|"


def identity_hash(subject: str) -> str:
    return hashlib.sha256(_DOMAIN + str(subject).strip().lower().encode()).hexdigest()


def record(db: Session, *subjects: str | None) -> int:
    """Tombstone each non-empty subject inside the caller's transaction."""
    count = 0
    for subject in subjects:
        if not subject:
            continue
        db.execute(text("INSERT INTO erased_identities (identity_hash) VALUES (:h) "
                        "ON CONFLICT (identity_hash) DO NOTHING"), {"h": identity_hash(subject)})
        count += 1
    return count


def is_erased(db: Session, subject: str | None) -> bool:
    if not subject:
        return False
    return bool(db.execute(text("SELECT 1 FROM erased_identities WHERE identity_hash = :h"),
                           {"h": identity_hash(subject)}).scalar())
