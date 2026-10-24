"""Dual-format column access for the Day 3 migration.

Every encrypted field lives beside its legacy plaintext column:

    <column>       legacy plaintext, kept until a verified backfill (Day 4+)
    <column>_enc   ally1 envelope from CryptoService

and moves through:

    plaintext legacy row -> dual-read -> encrypted new writes
                         -> verified backfill (later) -> plaintext dropped (later)

The rules, enforced here so no caller can get them wrong:

  WRITE  When a key provider is configured, the value is encrypted into
         `<column>_enc` and the plaintext column gets only a non-sensitive
         placeholder (NULL, "" or an empty JSON value -- whatever the column's
         NOT NULL constraint needs). No plaintext duplicate is kept. When no
         provider is configured, the value is written to the plaintext column
         exactly as before, so an environment without keys behaves unchanged.

  READ   If `<column>_enc` holds a value it is decrypted, and ANY failure --
         wrong founder, wrong column, missing / destroyed key, bad version,
         corrupted envelope, failed tag, provider unavailable -- raises. The
         plaintext column is NEVER consulted when an encrypted value exists.
         Only a row with no encrypted value falls back to its legacy plaintext.

The AAD column name is the LOGICAL column (`content`, not `content_enc`), so a
ciphertext copied into another field's `_enc` column fails to decrypt.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.core.config import settings
from app.core.crypto import factory
from app.core.crypto.domains import DataDomain
from app.core.crypto.errors import DecryptionError


@dataclass(frozen=True)
class EncryptedField:
    domain: DataDomain
    table: str
    column: str  # the logical (plaintext) column name, used in the AAD

    @property
    def enc_column(self) -> str:
        return f"{self.column}_enc"


def encryption_enabled() -> bool:
    """New writes are encrypted iff a key provider is configured AND the
    rollback switch `ALLY_ENCRYPT_NEW_WRITES` is on (the default).

    The switch only affects WRITES. Reads decrypt whenever ciphertext exists,
    so turning it off is safe while encrypted rows remain; clearing the
    provider is not (STEP9_BACKFILL_PLAN.md section 5)."""
    if not getattr(settings, "ALLY_ENCRYPT_NEW_WRITES", True):
        return False
    return factory.is_configured()


def has_ciphertext(enc_value: Any) -> bool:
    return enc_value is not None and enc_value != ""


def seal_text(db, field: EncryptedField, founder_id: int, value: str | None, *,
              placeholder: str | None = None) -> tuple[str | None, str | None]:
    """(value for the plaintext column, value for the `_enc` column)."""
    if value is None:
        return None, None
    if not encryption_enabled():
        return value, None
    envelope = factory.get_crypto_service(db).encrypt(
        field.domain, founder_id, value, table=field.table, column=field.column)
    return placeholder, envelope


def open_text(db, field: EncryptedField, founder_id: int, plain: str | None,
              enc_value: str | None) -> str | None:
    """The field's value. Encrypted wins; legacy plaintext only when no ciphertext."""
    if enc_value is None or enc_value == "":
        return plain
    # get_crypto_service raises EncryptionUnavailableError when no provider is
    # configured: an encrypted value that cannot be read is an error, never a
    # reason to show the placeholder or a stale plaintext copy.
    return factory.get_crypto_service(db).decrypt(
        field.domain, founder_id, enc_value, table=field.table, column=field.column)


def seal_json(db, field: EncryptedField, founder_id: int, value: Any, *,
              placeholder: Any = None) -> tuple[Any, str | None]:
    if value is None:
        return None, None
    if not encryption_enabled():
        return value, None
    envelope = factory.get_crypto_service(db).encrypt_json(
        field.domain, founder_id, value, table=field.table, column=field.column)
    return placeholder, envelope


def open_json(db, field: EncryptedField, founder_id: int, plain: Any,
              enc_value: str | None) -> Any:
    if enc_value is None or enc_value == "":
        return plain
    return factory.get_crypto_service(db).decrypt_json(
        field.domain, founder_id, enc_value, table=field.table, column=field.column)


def seal_bytes(db, field: EncryptedField, founder_id: int, data: bytes) -> bytes:
    """Binary envelope for object storage / BYTEA. Callers choose whether to
    encrypt (encryption_enabled()) because the storage layout records it."""
    return factory.get_crypto_service(db).encrypt_bytes(
        field.domain, founder_id, data, table=field.table, column=field.column)


def open_bytes(db, field: EncryptedField, founder_id: int, blob: bytes) -> bytes:
    return factory.get_crypto_service(db).decrypt_bytes(
        field.domain, founder_id, blob, table=field.table, column=field.column)


def json_text(value: Any) -> str:
    """Deterministic JSON serialisation (same as CryptoService.encrypt_json)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


__all__ = [
    "DecryptionError",
    "EncryptedField",
    "encryption_enabled",
    "has_ciphertext",
    "json_text",
    "open_bytes",
    "open_json",
    "open_text",
    "seal_bytes",
    "seal_json",
    "seal_text",
]
