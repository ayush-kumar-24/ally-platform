"""Typed failures for the crypto service.

Every one of these FAILS CLOSED: nothing in app/core/crypto ever returns
plaintext, a partial value or an empty string in place of raising one of these,
and nothing falls back to storing plaintext.

Messages carry only the domain, the key version and the kind of failure. They
never carry plaintext, ciphertext, key material, KMS response bodies or the
founder id -- callers that need to correlate a failure to a founder already
have the founder id in hand and can log it under the logging contract
(docs/security/DAY1_SECURITY_DECISIONS.md section H).
"""

from __future__ import annotations


class CryptoError(Exception):
    """Base class for every crypto failure."""


class EncryptionUnavailableError(CryptoError):
    """No usable key provider: unconfigured, misconfigured, or KMS unreachable.

    Raised at the point of use, not at import, so a deploy without crypto
    configuration keeps serving everything that does not need it.
    """


class UnknownDomainError(CryptoError, ValueError):
    """A data domain that is not one of the domains in KEY_MANAGEMENT_DESIGN.md §3."""


class DecryptionError(CryptoError):
    """A value could not be decrypted. Tampering, the wrong key, the wrong
    founder/table/column binding, or a corrupted value all land here."""


class EnvelopeFormatError(DecryptionError):
    """The stored value is not a well-formed ciphertext envelope."""


class KeyNotFoundError(DecryptionError):
    """The envelope names a key version that does not exist for this founder."""


class KeyDestroyedError(DecryptionError):
    """The key version exists but was destroyed (crypto-shredded).

    The data it protected is permanently unreadable. This is the intended
    outcome of founder erasure, not an outage.
    """


class KeyUnwrapError(DecryptionError):
    """The key provider refused to unwrap a stored data key.

    Usually the wrong master key / CMK for this environment, or an encryption
    context that does not match the one the key was wrapped under.
    """
