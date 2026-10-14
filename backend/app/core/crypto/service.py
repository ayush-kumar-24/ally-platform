"""CryptoService: authenticated encryption of founder data under per-founder,
per-domain data keys.

Construction: AES-256-GCM (`cryptography`'s AESGCM), 96-bit random nonce per
value, AAD binding each ciphertext to its environment, domain, table, column and
founder (envelope.associated_data). Nothing here is home-made cryptography: the
AEAD, HKDF and HMAC primitives are the library's; this module only decides which
key to use and how the result is labelled.

Key lifecycle per (founder, domain):

    (none) --first encrypt--> v1 active
    v1 active --rotate--> v1 decrypt_only + v2 active
    any --destroy_founder_keys--> destroyed (wrapped key wiped; data unreadable)

Encryption always uses the single `active` version; decryption uses whatever
version the envelope names, provided it is not destroyed. Nothing re-encrypts
existing values on its own: `reencrypt` converts ONE value and is the primitive a
later migration job will call.

Logging: only key-lifecycle events (create, rotate, destroy), carrying
founder_id, domain and version -- all on the allowlist in
DAY1_SECURITY_DECISIONS.md section H. Never plaintext, ciphertext, keys or
provider responses.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.crypto.cache import DataKeyCache
from app.core.crypto.domains import DataDomain
from app.core.crypto.envelope import (
    NONCE_BYTES,
    CiphertextEnvelope,
    associated_data,
)
from app.core.crypto.envelope import (
    is_envelope as _is_envelope,
)
from app.core.crypto.errors import (
    DecryptionError,
    EncryptionUnavailableError,
    KeyDestroyedError,
    KeyNotFoundError,
)
from app.core.crypto.models import STATUS_ACTIVE, STATUS_DESTROYED
from app.core.crypto.providers import KeyProvider, encryption_context
from app.core.crypto.repository import (
    ConcurrentKeyChangeError,
    FounderDataKeyRecord,
    FounderDataKeyRepository,
)
from app.core.logger import logger

HASH_PREFIX = "h1"
_LABEL_RE = re.compile(r"^[a-z][a-z0-9_.]{0,62}$")
# "<kind>:<id>", e.g. "system:erasure" or "admin:42". Deliberately excludes "@"
# so an email address can never be recorded or logged as an actor.
_ACTOR_RE = re.compile(r"^[a-z_]{1,20}:[A-Za-z0-9_.-]{1,100}$")


class CryptoMetrics:
    """Counters only -- never values. Readable by a health/metrics endpoint later."""

    def __init__(self) -> None:
        self._counts: dict[str, int] = {}

    def incr(self, name: str) -> None:
        self._counts[name] = self._counts.get(name, 0) + 1

    def snapshot(self) -> dict[str, int]:
        return dict(self._counts)


@dataclass(frozen=True)
class KeyDestructionReceipt:
    founder_id: int
    keys_destroyed: int
    actor: str
    reason: str
    destroyed_at: datetime


def _check_founder_id(founder_id: Any) -> int:
    if isinstance(founder_id, bool) or not isinstance(founder_id, int) or founder_id <= 0:
        raise ValueError("founder_id must be a positive int")
    return founder_id


def _check_label(value: str, what: str) -> str:
    if not isinstance(value, str) or not _LABEL_RE.match(value):
        raise ValueError(f"{what} must match {_LABEL_RE.pattern}")
    return value


def _check_actor(actor: str) -> str:
    if not isinstance(actor, str) or not _ACTOR_RE.match(actor):
        raise ValueError("actor must look like 'system:erasure' or 'admin:<founder_id>'")
    return actor


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class CryptoService:
    def __init__(self, *, provider: KeyProvider, repository: FounderDataKeyRepository,
                 cache: DataKeyCache, env: str, metrics: CryptoMetrics | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        env = (env or "").strip().lower()
        if not re.match(r"^[a-z][a-z0-9_-]{0,31}$", env):
            raise EncryptionUnavailableError("crypto environment name is invalid")
        self._provider = provider
        self._repo = repository
        self._cache = cache
        self._env = env
        self.metrics = metrics or CryptoMetrics()
        self._now = now

    def __repr__(self) -> str:
        return f"CryptoService(env={self._env}, provider={self._provider.name})"

    # =====================================================================
    # Field encryption
    # =====================================================================

    def encrypt(self, domain: DataDomain | str, founder_id: int, plaintext: str, *,
                table: str, column: str) -> str:
        """Encrypt a text value for a database column. Returns the text envelope.

        NULL handling belongs to the caller: pass only real strings. The empty
        string IS encrypted -- an empty answer is still the founder's answer,
        and storing it bare would reveal that it was empty.
        """
        if not isinstance(plaintext, str):
            raise TypeError("plaintext must be str; use encrypt_bytes for bytes")
        return self._seal(domain, founder_id, plaintext.encode("utf-8"),
                          table=table, column=column).to_text()

    def decrypt(self, domain: DataDomain | str, founder_id: int, envelope: str, *,
                table: str, column: str) -> str:
        raw = self._open(domain, founder_id, CiphertextEnvelope.from_text(envelope),
                         table=table, column=column)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            raise DecryptionError("decrypted value is not text") from None

    def encrypt_bytes(self, domain: DataDomain | str, founder_id: int, data: bytes, *,
                      table: str, column: str) -> bytes:
        """Binary envelope, for S3 object bodies and BYTEA columns. `table` and
        `column` name the logical location (e.g. table="file_uploads",
        column="content") so the AAD still binds the object to its owner."""
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("data must be bytes")
        return self._seal(domain, founder_id, bytes(data), table=table, column=column).to_bytes()

    def decrypt_bytes(self, domain: DataDomain | str, founder_id: int, blob: bytes, *,
                      table: str, column: str) -> bytes:
        return self._open(domain, founder_id, CiphertextEnvelope.from_bytes(blob),
                          table=table, column=column)

    def encrypt_json(self, domain: DataDomain | str, founder_id: int, value: Any, *,
                     table: str, column: str) -> str:
        """Structured (JSONB) values are serialised deterministically and
        encrypted whole. Keys needed in SQL must live in a separate plaintext
        projection column (ENCRYPTION_BOUNDARY.md D-14), never inside this."""
        text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return self.encrypt(domain, founder_id, text, table=table, column=column)

    def decrypt_json(self, domain: DataDomain | str, founder_id: int, envelope: str, *,
                     table: str, column: str) -> Any:
        text = self.decrypt(domain, founder_id, envelope, table=table, column=column)
        try:
            return json.loads(text)
        except ValueError:
            raise DecryptionError("decrypted value is not JSON") from None

    @staticmethod
    def is_envelope(value: object) -> bool:
        return _is_envelope(value)

    def reencrypt(self, domain: DataDomain | str, founder_id: int, envelope: str, *,
                  table: str, column: str) -> str:
        """Re-encrypt ONE value under the founder's current active key version.
        Returns the input unchanged if it is already on that version. This is
        the primitive a future re-encryption job calls row by row; nothing calls
        it in bulk today."""
        domain = DataDomain.parse(domain)
        parsed = CiphertextEnvelope.from_text(envelope)
        version, _ = self._active_key(domain, _check_founder_id(founder_id))
        if parsed.key_version == version:
            return envelope
        plaintext = self._open(domain, founder_id, parsed, table=table, column=column)
        self.metrics.incr("reencrypt")
        return self._seal(domain, founder_id, plaintext, table=table, column=column).to_text()

    # =====================================================================
    # Token hashes and blind indexes (HASH / BLIND-INDEX classes)
    # =====================================================================

    def token_hash(self, purpose: str, token: str) -> str:
        """Keyed one-way hash of a credential that is looked up by value (a
        report share token, for example). `h1.<index_version>.<b64url>`.
        Deterministic, so `WHERE share_token_hash = :h` works; keyed, so a
        database leak does not let anyone test guesses offline."""
        version = self._provider.current_index_version()
        return self._hmac_value("tok", _check_label(purpose, "purpose"), token, version)

    def verify_token_hash(self, purpose: str, token: str, stored: str) -> bool:
        """Constant-time check of a token against a stored hash, under whichever
        index version the stored value names."""
        try:
            prefix, version_s, _ = stored.split(".", 2)
            version = int(version_s)
        except (AttributeError, ValueError):
            return False
        if prefix != HASH_PREFIX:
            return False
        try:
            candidate = self._hmac_value("tok", _check_label(purpose, "purpose"), token, version)
        except EncryptionUnavailableError:
            return False
        return hmac.compare_digest(candidate.encode("ascii"), stored.encode("ascii"))

    def blind_index(self, field: str, value: str) -> str:
        """Equality-lookup index for an encrypted field. The CALLER normalises
        (e.g. lower(trim(email))) -- this method hashes exactly what it is given,
        so normalisation rules stay visible next to the field they apply to."""
        version = self._provider.current_index_version()
        return self._hmac_value("bidx", _check_label(field, "field"), value, version)

    def blind_index_candidates(self, field: str, value: str) -> list[str]:
        """The index value under EVERY available index-key version, newest first:
        what a lookup must match while an index-key rotation is in progress."""
        _check_label(field, "field")
        return [self._hmac_value("bidx", field, value, v)
                for v in sorted(self._provider.index_keys(), reverse=True)]

    def _hmac_value(self, kind: str, label: str, value: str, version: int) -> str:
        if not isinstance(value, str):
            raise TypeError("value must be str")
        keys = self._provider.index_keys()
        key = keys.get(version)
        if key is None:
            raise EncryptionUnavailableError(f"index key v{version} is not available")
        message = b"|".join([b"ally1", kind.encode(), self._env.encode(),
                             label.encode(), value.encode("utf-8")])
        digest = hmac.new(key, message, hashlib.sha256).digest()
        self.metrics.incr(f"{kind}_hash")
        return f"{HASH_PREFIX}.{version}.{_b64(digest)}"

    # =====================================================================
    # Key lifecycle
    # =====================================================================

    def current_key_version(self, domain: DataDomain | str, founder_id: int) -> int | None:
        record = self._repo.get_active(_check_founder_id(founder_id), DataDomain.parse(domain).value)
        return record.key_version if record else None

    def list_keys(self, founder_id: int) -> list[FounderDataKeyRecord]:
        """Key METADATA for a founder (never wrapped material)."""
        return self._repo.list_for_founder(_check_founder_id(founder_id))

    def rotate_founder_key(self, domain: DataDomain | str, founder_id: int, *,
                           actor: str, reason: str) -> int:
        """Start a new key version for one founder's domain.

        The previous version becomes decrypt_only: existing ciphertext keeps
        decrypting, new writes use the new version. Existing values are NOT
        re-encrypted here. The caller owns the transaction and must commit.
        Returns the new version.
        """
        domain = DataDomain.parse(domain)
        founder_id = _check_founder_id(founder_id)
        _check_actor(actor)
        if not reason or not reason.strip():
            raise ValueError("rotation requires a reason")
        current = self._repo.get_active(founder_id, domain.value)
        if current is None:
            raise KeyNotFoundError("no active key to rotate")
        new_version = current.key_version + 1
        generated = self._provider.generate_data_key(
            domain.master, encryption_context(self._env, domain.value, founder_id, new_version))
        record = FounderDataKeyRecord(
            founder_id=founder_id, domain=domain.value, key_version=new_version,
            provider=self._provider.name, key_ref=generated.key_ref,
            wrapped_dek=generated.wrapped)
        self._repo.rotate(founder_id, domain.value, current.key_version, record)
        self._cache.evict_founder(founder_id, domain.value)
        dek = generated.plaintext

        def _publish() -> None:
            self._cache.put(founder_id, domain.value, new_version, dek)
            self._cache.put_active_version(founder_id, domain.value, new_version)

        self._repo.after_commit(_publish)
        self.metrics.incr("key_rotated")
        logger.info("founder_data_key_rotated",
                    extra={"founder_id": founder_id, "domain": domain.value,
                           "key_version": new_version, "actor": actor})
        return new_version

    def destroy_founder_keys(self, founder_id: int, *, actor: str, reason: str,
                             confirm: bool = False) -> KeyDestructionReceipt:
        """Crypto-shred every data key a founder has, in every domain.

        IRREVERSIBLE once committed: every value encrypted for this founder
        becomes permanently unreadable, wherever a copy of it survives. Requires
        `confirm=True`, an actor and a reason, which are stored on each key row
        (`destroyed_by`, `destroy_reason`, `destroyed_at`) and logged.

        The caller owns the transaction and must commit. Nothing in the app calls
        this yet; founder erasure will (Day 4).
        """
        founder_id = _check_founder_id(founder_id)
        if confirm is not True:
            raise ValueError("destroy_founder_keys requires confirm=True")
        _check_actor(actor)
        if not reason or not reason.strip():
            raise ValueError("key destruction requires a reason")
        at = self._now()
        count = self._repo.destroy_all(founder_id, actor=actor, reason=reason, at=at)
        self._cache.evict_founder(founder_id)
        self.metrics.incr("keys_destroyed")
        logger.warning("founder_data_keys_destroyed",
                       extra={"founder_id": founder_id, "count": count, "actor": actor})
        return KeyDestructionReceipt(founder_id=founder_id, keys_destroyed=count,
                                     actor=actor, reason=reason, destroyed_at=at)

    # =====================================================================
    # Internals
    # =====================================================================

    def _seal(self, domain: DataDomain | str, founder_id: int, data: bytes, *,
              table: str, column: str) -> CiphertextEnvelope:
        domain = DataDomain.parse(domain)
        founder_id = _check_founder_id(founder_id)
        aad = associated_data(self._env, domain, table, column, founder_id)
        version, dek = self._active_key(domain, founder_id)
        nonce = os.urandom(NONCE_BYTES)
        sealed = AESGCM(dek).encrypt(nonce, data, aad)
        self.metrics.incr("encrypt")
        return CiphertextEnvelope(domain=domain, key_version=version, nonce=nonce, sealed=sealed)

    def _open(self, domain: DataDomain | str, founder_id: int, envelope: CiphertextEnvelope, *,
              table: str, column: str) -> bytes:
        domain = DataDomain.parse(domain)
        founder_id = _check_founder_id(founder_id)
        if envelope.domain is not domain:
            self.metrics.incr("decrypt_failed")
            raise DecryptionError("envelope belongs to a different domain")
        aad = associated_data(self._env, domain, table, column, founder_id)
        dek = self._key_for_version(domain, founder_id, envelope.key_version)
        try:
            data = AESGCM(dek).decrypt(envelope.nonce, envelope.sealed, aad)
        except InvalidTag:
            self.metrics.incr("decrypt_failed")
            raise DecryptionError(
                f"ciphertext failed authentication ({domain.value} v{envelope.key_version})") from None
        self.metrics.incr("decrypt")
        return data

    def _unwrap(self, domain: DataDomain, record: FounderDataKeyRecord) -> bytes:
        if record.status == STATUS_DESTROYED or record.wrapped_dek is None:
            raise KeyDestroyedError(f"{domain.value} key v{record.key_version} was destroyed")
        self.metrics.incr("key_unwrap")
        return self._provider.unwrap(
            domain.master, record.wrapped_dek,
            encryption_context(self._env, domain.value, record.founder_id, record.key_version),
            record.key_ref)

    def _cache_if_durable(self, record: FounderDataKeyRecord, dek: bytes,
                          *, active: bool) -> None:
        if self._repo.is_uncommitted(record.founder_id, record.domain, record.key_version):
            return  # its own after_commit hook publishes it once durable
        self._cache.put(record.founder_id, record.domain, record.key_version, dek)
        if active:
            self._cache.put_active_version(record.founder_id, record.domain, record.key_version)

    def _key_for_version(self, domain: DataDomain, founder_id: int, version: int) -> bytes:
        dek = self._cache.get(founder_id, domain.value, version)
        if dek is not None:
            self.metrics.incr("cache_hit")
            return dek
        self.metrics.incr("cache_miss")
        record = self._repo.get(founder_id, domain.value, version)
        if record is None:
            self.metrics.incr("decrypt_failed")
            raise KeyNotFoundError(f"{domain.value} key v{version} does not exist")
        dek = self._unwrap(domain, record)
        self._cache_if_durable(record, dek, active=record.status == STATUS_ACTIVE)
        return dek

    def _active_key(self, domain: DataDomain, founder_id: int) -> tuple[int, bytes]:
        version = self._cache.get_active_version(founder_id, domain.value)
        if version is not None:
            dek = self._cache.get(founder_id, domain.value, version)
            if dek is not None:
                self.metrics.incr("cache_hit")
                return version, dek
        self.metrics.incr("cache_miss")

        record = self._repo.get_active(founder_id, domain.value)
        if record is None:
            return self._create_first_key(domain, founder_id)
        dek = self._unwrap(domain, record)
        self._cache_if_durable(record, dek, active=True)
        return record.key_version, dek

    def _create_first_key(self, domain: DataDomain, founder_id: int) -> tuple[int, bytes]:
        if self._repo.get(founder_id, domain.value, 1) is not None:
            # Keys existed and none is active: destroyed (or all demoted, which
            # rotation never leaves behind). Never silently start a new key
            # family for a founder whose keys were shredded.
            raise KeyDestroyedError(f"{domain.value} keys for this founder were destroyed")
        if any(k.status == STATUS_DESTROYED for k in self._repo.list_for_founder(founder_id)):
            # Erasure destroyed this founder's keys in other domains. A founder
            # who has been crypto-shredded gets no new keys anywhere.
            raise KeyDestroyedError("this founder's keys were destroyed")
        generated = self._provider.generate_data_key(
            domain.master, encryption_context(self._env, domain.value, founder_id, 1))
        record = FounderDataKeyRecord(
            founder_id=founder_id, domain=domain.value, key_version=1,
            provider=self._provider.name, key_ref=generated.key_ref,
            wrapped_dek=generated.wrapped, status=STATUS_ACTIVE)
        if not self._repo.insert_first(record):
            # Another writer created it first. Use theirs; discard ours.
            winner = self._repo.get_active(founder_id, domain.value)
            if winner is None:
                raise ConcurrentKeyChangeError("data key creation raced and no active key exists")
            dek = self._unwrap(domain, winner)
            self._cache_if_durable(winner, dek, active=True)
            return winner.key_version, dek

        dek = generated.plaintext

        def _publish() -> None:
            self._cache.put(founder_id, domain.value, 1, dek)
            self._cache.put_active_version(founder_id, domain.value, 1)

        self._repo.after_commit(_publish)
        self.metrics.incr("key_created")
        logger.info("founder_data_key_created",
                    extra={"founder_id": founder_id, "domain": domain.value, "key_version": 1})
        return 1, dek
