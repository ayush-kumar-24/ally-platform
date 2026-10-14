"""Central application-level encryption (Day 2 crypto foundation).

Design contract: docs/security/KEY_MANAGEMENT_DESIGN.md and
docs/security/DAY1_SECURITY_DECISIONS.md section K.

    from app.core.crypto import DataDomain, get_crypto_service, is_configured

    svc = get_crypto_service(db)
    stored = svc.encrypt(DataDomain.CHAT, founder_id, text,
                         table="messages", column="content")
    text = svc.decrypt(DataDomain.CHAT, founder_id, stored,
                       table="messages", column="content")

Responsibilities are split on purpose:

  envelope.py    CiphertextEnvelope: the stored format, parse/serialise only
  providers.py   KeyProvider / KMSKeyProvider / LocalKeyProvider: data keys and
                 index keys, never founder data
  repository.py  FounderDataKeyRepository: wrapped keys in founder_data_keys
  cache.py       DataKeyCache: unwrapped keys, bounded and time-limited
  service.py     CryptoService: AES-256-GCM, hashing, key lifecycle
  factory.py     configuration -> provider -> service
"""

from app.core.crypto.domains import DataDomain
from app.core.crypto.envelope import CiphertextEnvelope, is_envelope
from app.core.crypto.errors import (
    CryptoError,
    DecryptionError,
    EncryptionUnavailableError,
    EnvelopeFormatError,
    KeyDestroyedError,
    KeyNotFoundError,
    KeyUnwrapError,
    UnknownDomainError,
)
from app.core.crypto.factory import get_crypto_service, is_configured
from app.core.crypto.service import CryptoService, KeyDestructionReceipt

__all__ = [
    "CiphertextEnvelope",
    "CryptoError",
    "CryptoService",
    "DataDomain",
    "DecryptionError",
    "EncryptionUnavailableError",
    "EnvelopeFormatError",
    "KeyDestroyedError",
    "KeyDestructionReceipt",
    "KeyNotFoundError",
    "KeyUnwrapError",
    "UnknownDomainError",
    "get_crypto_service",
    "is_configured",
    "is_envelope",
]
