"""Key providers: where data keys come from and how they are wrapped.

A KeyProvider does three things and nothing else:

  * generate a fresh 256-bit data key and return it together with its wrapped
    (encrypted) form, which is what gets stored in `founder_data_keys`;
  * unwrap a stored data key;
  * hand out the environment-wide index keys used for token hashes and blind
    indexes.

It never encrypts founder data itself -- that is CryptoService's job -- and it
never logs key material or provider responses.

Two implementations:

  KMSKeyProvider    AWS KMS envelope encryption. Production and staging.
  LocalKeyProvider  A static master key from configuration. Local development,
                    tests and CI only; refused in production by the factory.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.crypto.errors import EncryptionUnavailableError, KeyUnwrapError

DEK_BYTES = 32
PROVIDER_KMS = "kms"
PROVIDER_LOCAL = "local"


@dataclass(frozen=True)
class GeneratedDataKey:
    plaintext: bytes = field(repr=False)
    wrapped: bytes = field(repr=False)
    key_ref: str  # which master key wrapped it: a KMS key ARN, or a local fingerprint


def encryption_context(env: str, domain: str, founder_id: int, key_version: int) -> dict[str, str]:
    """The context a data key is wrapped under. KMS requires the exact same
    context to unwrap, so a wrapped DEK copied to another founder's row, domain,
    version or environment cannot be unwrapped there. IAM policy can also key
    off `env` and `domain` (KEY_MANAGEMENT_DESIGN.md §6)."""
    return {
        "app": "ally",
        "env": env,
        "domain": domain,
        "founder_id": str(int(founder_id)),
        "key_version": str(int(key_version)),
    }


class KeyProvider(ABC):
    name: str

    @abstractmethod
    def generate_data_key(self, master: str, context: Mapping[str, str]) -> GeneratedDataKey:
        """A new random DEK, wrapped under the `master` key family."""

    @abstractmethod
    def unwrap(self, master: str, wrapped: bytes, context: Mapping[str, str],
               key_ref: str) -> bytes:
        """The plaintext DEK. Raises KeyUnwrapError on any refusal."""

    @abstractmethod
    def index_keys(self) -> dict[int, bytes]:
        """Every available index-key version -> 32-byte HMAC key."""

    @abstractmethod
    def current_index_version(self) -> int:
        """The index-key version new hashes are computed under."""


# --- local ------------------------------------------------------------------

def _hkdf(master: bytes, info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(master)


def _canonical(context: Mapping[str, str]) -> bytes:
    return json.dumps(dict(context), sort_keys=True, separators=(",", ":")).encode("utf-8")


def decode_master_key(value: str) -> bytes:
    """A 32-byte key from base64 (url-safe or standard, padding optional)."""
    text = (value or "").strip()
    if not text:
        raise EncryptionUnavailableError("local master key is not set")
    try:
        raw = base64.urlsafe_b64decode(text.replace("+", "-").replace("/", "_")
                                       + "=" * (-len(text) % 4))
    except (ValueError, TypeError):
        raise EncryptionUnavailableError("local master key is not base64") from None
    if len(raw) != 32:
        raise EncryptionUnavailableError("local master key must decode to 32 bytes")
    return raw


class LocalKeyProvider(KeyProvider):
    """Wraps DEKs with AES-256-GCM under a key derived from a configured master
    key. Every master-key family and every index version gets its own derived
    key (HKDF), so the local provider has the same separation as KMS.

    Not for production. It exists so development, tests and CI exercise the
    exact same envelope, AAD and key-hierarchy code paths as production without
    an AWS dependency.
    """

    name = PROVIDER_LOCAL

    def __init__(self, master_key: bytes, *, index_version: int = 1):
        if len(master_key) != 32:
            raise EncryptionUnavailableError("local master key must be 32 bytes")
        if index_version < 1:
            raise EncryptionUnavailableError("index key version must be >= 1")
        self._master = master_key
        self._index_version = index_version
        # Identifies WHICH local master wrapped a key without revealing it, so a
        # key wrapped under a different local master is reported as such.
        self._fingerprint = hmac.new(master_key, b"ally-local-fingerprint",
                                     hashlib.sha256).hexdigest()[:16]

    def __repr__(self) -> str:  # never show the master key
        return f"LocalKeyProvider(fingerprint={self._fingerprint})"

    def _kek(self, master: str) -> bytes:
        return _hkdf(self._master, b"ally-local-kek-v1|" + master.encode("ascii"))

    def generate_data_key(self, master: str, context: Mapping[str, str]) -> GeneratedDataKey:
        dek = os.urandom(DEK_BYTES)
        nonce = os.urandom(12)
        wrapped = nonce + AESGCM(self._kek(master)).encrypt(nonce, dek, _canonical(context))
        return GeneratedDataKey(plaintext=dek, wrapped=wrapped,
                                key_ref=f"local:{master}:{self._fingerprint}")

    def unwrap(self, master: str, wrapped: bytes, context: Mapping[str, str],
               key_ref: str) -> bytes:
        if not key_ref.endswith(":" + self._fingerprint):
            raise KeyUnwrapError("data key was wrapped under a different local master key")
        if len(wrapped) < 12 + 16:
            raise KeyUnwrapError("wrapped data key is malformed")
        try:
            dek = AESGCM(self._kek(master)).decrypt(wrapped[:12], wrapped[12:], _canonical(context))
        except InvalidTag:
            raise KeyUnwrapError("wrapped data key failed authentication") from None
        if len(dek) != DEK_BYTES:
            raise KeyUnwrapError("unwrapped data key has the wrong length")
        return dek

    def index_keys(self) -> dict[int, bytes]:
        return {v: _hkdf(self._master, f"ally-local-index-v{v}".encode("ascii"))
                for v in range(1, self._index_version + 1)}

    def current_index_version(self) -> int:
        return self._index_version


# --- AWS KMS ----------------------------------------------------------------

def parse_wrapped_index_keys(value: str) -> dict[int, bytes]:
    """`ALLY_INDEX_KEYS_WRAPPED`: "1:<base64 CiphertextBlob>,2:<...>".

    Each blob is a 32-byte secret encrypted under the index CMK with encryption
    context {app, env, purpose=blind-index, version}. See the runbook in
    docs/security/KEY_MANAGEMENT_DESIGN.md §10.
    """
    out: dict[int, bytes] = {}
    for part in (value or "").split(","):
        part = part.strip()
        if not part:
            continue
        version_s, sep, blob = part.partition(":")
        if not sep or not version_s.isdigit() or int(version_s) < 1:
            raise EncryptionUnavailableError("ALLY_INDEX_KEYS_WRAPPED is malformed")
        try:
            out[int(version_s)] = base64.b64decode(blob, validate=True)
        except (ValueError, TypeError):
            raise EncryptionUnavailableError("ALLY_INDEX_KEYS_WRAPPED is not base64") from None
    return out


def _aws_error_code(exc: Exception) -> str:
    """The AWS error code only -- never the message, which can echo request data."""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        code = (response.get("Error") or {}).get("Code")
        if code:
            return str(code)
    return type(exc).__name__


class KMSKeyProvider(KeyProvider):
    """AWS KMS envelope encryption.

    GenerateDataKey/Decrypt with an encryption context bound to the founder,
    domain, version and environment. The plaintext DEK returned by KMS is held
    in memory only (CryptoService's cache) and never logged; the KMS response
    object is discarded immediately.

    Credentials come from the standard AWS chain (the ECS task role), never from
    this application's settings -- same rule as app/services/object_storage.py.
    """

    name = PROVIDER_KMS

    def __init__(self, *, env: str, master_key_ids: Mapping[str, str],
                 index_key_id: str = "", wrapped_index_keys: str = "",
                 index_version: int | None = None, region: str = "",
                 client: Any = None):
        missing = [m for m, arn in master_key_ids.items() if not arn]
        if missing:
            raise EncryptionUnavailableError(
                f"KMS key id not configured for master key(s): {', '.join(sorted(missing))}")
        self._env = env
        self._master_key_ids = dict(master_key_ids)
        self._index_key_id = index_key_id
        self._wrapped_index = parse_wrapped_index_keys(wrapped_index_keys)
        self._index_version = index_version
        self._index_cache: dict[int, bytes] | None = None
        if client is None:
            try:
                import boto3
            except ImportError as exc:
                raise EncryptionUnavailableError("boto3 is not installed") from exc
            client = boto3.client("kms", region_name=region or None)
        self._client = client

    def __repr__(self) -> str:
        return f"KMSKeyProvider(env={self._env})"

    def _key_id(self, master: str) -> str:
        try:
            return self._master_key_ids[master]
        except KeyError:
            raise EncryptionUnavailableError(f"no KMS key configured for '{master}'") from None

    def generate_data_key(self, master: str, context: Mapping[str, str]) -> GeneratedDataKey:
        try:
            resp = self._client.generate_data_key(
                KeyId=self._key_id(master), KeySpec="AES_256",
                EncryptionContext=dict(context))
        except EncryptionUnavailableError:
            raise
        except Exception as exc:  # noqa: BLE001 -- boto raises many shapes
            raise EncryptionUnavailableError(
                f"kms GenerateDataKey failed: {_aws_error_code(exc)}") from None
        plaintext, wrapped, key_ref = resp.get("Plaintext"), resp.get("CiphertextBlob"), resp.get("KeyId")
        del resp
        if not isinstance(plaintext, bytes) or len(plaintext) != DEK_BYTES or not wrapped:
            raise EncryptionUnavailableError("kms GenerateDataKey returned an unusable key")
        return GeneratedDataKey(plaintext=plaintext, wrapped=bytes(wrapped),
                                key_ref=str(key_ref or self._key_id(master)))

    def unwrap(self, master: str, wrapped: bytes, context: Mapping[str, str],
               key_ref: str) -> bytes:
        try:
            resp = self._client.decrypt(
                CiphertextBlob=bytes(wrapped), EncryptionContext=dict(context),
                # Pin the key: never let KMS choose any key that happens to fit.
                KeyId=key_ref or self._key_id(master))
        except Exception as exc:  # noqa: BLE001
            code = _aws_error_code(exc)
            if code in {"InvalidCiphertextException", "IncorrectKeyException",
                        "AccessDeniedException", "KMSInvalidStateException",
                        "DisabledException"}:
                raise KeyUnwrapError(f"kms Decrypt refused: {code}") from None
            raise EncryptionUnavailableError(f"kms Decrypt failed: {code}") from None
        plaintext = resp.get("Plaintext")
        del resp
        if not isinstance(plaintext, bytes) or len(plaintext) != DEK_BYTES:
            raise KeyUnwrapError("kms Decrypt returned an unusable key")
        return plaintext

    def index_keys(self) -> dict[int, bytes]:
        if self._index_cache is not None:
            return self._index_cache
        if not self._wrapped_index:
            raise EncryptionUnavailableError("index keys are not configured (ALLY_INDEX_KEYS_WRAPPED)")
        if not self._index_key_id:
            raise EncryptionUnavailableError("index KMS key id is not configured (ALLY_KMS_INDEX_KEY_ARN)")
        keys: dict[int, bytes] = {}
        for version, blob in self._wrapped_index.items():
            context = {"app": "ally", "env": self._env, "purpose": "blind-index",
                       "version": str(version)}
            try:
                resp = self._client.decrypt(CiphertextBlob=blob, EncryptionContext=context,
                                            KeyId=self._index_key_id)
            except Exception as exc:  # noqa: BLE001
                raise EncryptionUnavailableError(
                    f"kms Decrypt of index key v{version} failed: {_aws_error_code(exc)}") from None
            secret = resp.get("Plaintext")
            del resp
            if not isinstance(secret, bytes) or len(secret) != 32:
                raise EncryptionUnavailableError(f"index key v{version} is not 32 bytes")
            keys[version] = secret
        self._index_cache = keys
        return keys

    def current_index_version(self) -> int:
        versions = sorted(self._wrapped_index)
        if not versions:
            raise EncryptionUnavailableError("index keys are not configured (ALLY_INDEX_KEYS_WRAPPED)")
        if self._index_version is None:
            return versions[-1]
        if self._index_version not in self._wrapped_index:
            raise EncryptionUnavailableError("ALLY_INDEX_KEY_VERSION has no wrapped key")
        return self._index_version
