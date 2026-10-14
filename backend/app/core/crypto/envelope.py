"""The stored ciphertext format.

Text form (database columns)::

    ally1.<domain>.<key_version>.<b64url(nonce || ciphertext || tag)>

Binary form (S3 object bodies)::

    b"ALLY1" || u8 domain wire id || u32 key_version (big-endian) || nonce || ciphertext || tag

`ally1` pins the construction: AES-256-GCM, 12-byte random nonce, 16-byte tag,
AAD as built by `associated_data`. Changing any of those is a new prefix, never
a silent reinterpretation of `ally1`.

This module only parses and serialises. It never sees a key.
"""

from __future__ import annotations

import base64
import re
import struct
from dataclasses import dataclass

from app.core.crypto.domains import DataDomain
from app.core.crypto.errors import EnvelopeFormatError, UnknownDomainError

PREFIX = "ally1"
BINARY_MAGIC = b"ALLY1"
NONCE_BYTES = 12
TAG_BYTES = 16

_TEXT_RE = re.compile(r"^ally1\.([a-z]+)\.([1-9][0-9]{0,8})\.([A-Za-z0-9_-]+)$")
_BINARY_HEADER = struct.Struct(">BI")  # domain wire id, key version
# An identifier may appear inside the AAD. "|" is the separator, so it and
# anything outside a conservative identifier alphabet is refused rather than
# escaped -- table and column names never need it.
_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


@dataclass(frozen=True)
class CiphertextEnvelope:
    domain: DataDomain
    key_version: int
    nonce: bytes
    sealed: bytes  # ciphertext || tag, exactly as AESGCM returns it

    def __post_init__(self) -> None:
        if self.key_version < 1:
            raise EnvelopeFormatError("key version must be >= 1")
        if len(self.nonce) != NONCE_BYTES:
            raise EnvelopeFormatError("bad nonce length")
        if len(self.sealed) < TAG_BYTES:
            raise EnvelopeFormatError("ciphertext shorter than its tag")

    # Never print the bytes, even though they are ciphertext: the logging
    # contract forbids ciphertext in logs as well as plaintext.
    def __repr__(self) -> str:  # pragma: no cover - trivial
        return f"CiphertextEnvelope(domain={self.domain.value}, key_version={self.key_version})"

    # --- text form --------------------------------------------------------

    def to_text(self) -> str:
        body = base64.urlsafe_b64encode(self.nonce + self.sealed).rstrip(b"=").decode("ascii")
        return f"{PREFIX}.{self.domain.value}.{self.key_version}.{body}"

    @classmethod
    def from_text(cls, value: str) -> CiphertextEnvelope:
        if not isinstance(value, str):
            raise EnvelopeFormatError("envelope must be a string")
        match = _TEXT_RE.match(value)
        if match is None:
            raise EnvelopeFormatError("not an ally1 envelope")
        domain_s, version_s, body = match.groups()
        try:
            domain = DataDomain.parse(domain_s)
        except UnknownDomainError:
            raise EnvelopeFormatError("envelope names an unknown domain") from None
        try:
            raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        except (ValueError, TypeError):
            raise EnvelopeFormatError("envelope body is not base64url") from None
        if len(raw) < NONCE_BYTES + TAG_BYTES:
            raise EnvelopeFormatError("envelope body too short")
        return cls(domain=domain, key_version=int(version_s),
                   nonce=raw[:NONCE_BYTES], sealed=raw[NONCE_BYTES:])

    # --- binary form ------------------------------------------------------

    def to_bytes(self) -> bytes:
        return (BINARY_MAGIC
                + _BINARY_HEADER.pack(self.domain.wire_id, self.key_version)
                + self.nonce + self.sealed)

    @classmethod
    def from_bytes(cls, blob: bytes) -> CiphertextEnvelope:
        if not isinstance(blob, (bytes, bytearray, memoryview)):
            raise EnvelopeFormatError("envelope must be bytes")
        blob = bytes(blob)
        header_end = len(BINARY_MAGIC) + _BINARY_HEADER.size
        if not blob.startswith(BINARY_MAGIC) or len(blob) < header_end + NONCE_BYTES + TAG_BYTES:
            raise EnvelopeFormatError("not an ally1 binary envelope")
        wire_id, version = _BINARY_HEADER.unpack(blob[len(BINARY_MAGIC):header_end])
        try:
            domain = DataDomain.from_wire_id(wire_id)
        except UnknownDomainError:
            raise EnvelopeFormatError("envelope names an unknown domain") from None
        body = blob[header_end:]
        return cls(domain=domain, key_version=version,
                   nonce=body[:NONCE_BYTES], sealed=body[NONCE_BYTES:])


def is_envelope(value: object) -> bool:
    """True for a value in the text OR binary ally1 form.

    A prefix check, not a validation: use it to choose a read path during
    migration (envelope vs legacy plaintext / Fernet), then let `from_text` /
    `from_bytes` reject anything malformed.
    """
    if isinstance(value, str):
        return value.startswith(PREFIX + ".")
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value[:len(BINARY_MAGIC)]) == BINARY_MAGIC
    return False


def check_identifier(value: str, what: str) -> str:
    if not isinstance(value, str) or not _IDENT_RE.match(value):
        raise ValueError(f"{what} must match {_IDENT_RE.pattern}")
    return value


def associated_data(env: str, domain: DataDomain, table: str, column: str,
                    founder_id: int) -> bytes:
    """AAD binding a ciphertext to exactly one environment, domain, column and
    founder. Moving a value to another founder's row, another column or another
    environment makes it fail to decrypt rather than silently read.

    The row primary key is deliberately absent: serial keys are not known
    before INSERT (KEY_MANAGEMENT_DESIGN.md §5).
    """
    check_identifier(table, "table")
    check_identifier(column, "column")
    return f"{PREFIX}|{env}|{domain.value}|{table}.{column}|{int(founder_id)}".encode("ascii")
