"""Data domains: the unit of key separation.

One data encryption key (DEK) exists per (founder, domain, key version). The
domains and the master key that wraps each one come from
docs/security/KEY_MANAGEMENT_DESIGN.md §3. A value encrypted under one domain
can never be decrypted as another: the domain is in the envelope, in the AAD
and in the KMS encryption context.

`wire_id` is the one-byte identifier used by the binary (S3 object) envelope.
It is part of the stored format: never renumber an existing domain.
"""

from __future__ import annotations

from enum import Enum

from app.core.crypto.errors import UnknownDomainError

#: Master-key families. `data` wraps founder content, `integration` wraps
#: third-party credentials (OAuth tokens). Separate CMKs so access to one does
#: not imply access to the other.
MASTER_DATA = "data"
MASTER_INTEGRATION = "integration"


class DataDomain(str, Enum):
    PROFILE = "profile"
    CHAT = "chat"
    MEMORY = "memory"
    DIAGNOSIS = "diagnosis"
    REPORT = "report"
    WORKSPACE = "workspace"
    SUPPORT = "support"
    INTEGRATION = "integration"

    @property
    def master(self) -> str:
        return MASTER_INTEGRATION if self is DataDomain.INTEGRATION else MASTER_DATA

    @property
    def wire_id(self) -> int:
        return _WIRE_IDS[self]

    @classmethod
    def parse(cls, value: DataDomain | str) -> DataDomain:
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value))
        except ValueError:
            raise UnknownDomainError("unknown data domain") from None

    @classmethod
    def from_wire_id(cls, wire_id: int) -> DataDomain:
        for domain, wid in _WIRE_IDS.items():
            if wid == wire_id:
                return domain
        raise UnknownDomainError("unknown data domain id")


# Fixed forever once data exists. Append only.
_WIRE_IDS: dict[DataDomain, int] = {
    DataDomain.PROFILE: 1,
    DataDomain.CHAT: 2,
    DataDomain.MEMORY: 3,
    DataDomain.DIAGNOSIS: 4,
    DataDomain.REPORT: 5,
    DataDomain.WORKSPACE: 6,
    DataDomain.SUPPORT: 7,
    DataDomain.INTEGRATION: 8,
}

# The ninth domain in the design, `index`, is not a DataDomain: it has no
# per-founder DEKs. Token hashes and blind indexes use environment-wide index
# keys held by the KeyProvider (see providers.py).
