"""Encryption for stored OAuth tokens.

A Google refresh token is a long-lived, silent grant to read and write someone's
personal calendar. Unlike a password it is not hashed-and-compared -- we have to
be able to read it back -- so the protection has to be encryption at rest, and
the key has to live somewhere the database does not.

Two stored formats, read side by side during the migration to the central
crypto service (docs/security/KEY_MANAGEMENT_DESIGN.md §8):

  ally1.integration.<v>.<...>   the central service (app/core/crypto):
                                AES-256-GCM under this founder's `integration`
                                data key, bound to the table, column and founder.
  anything else                 LEGACY Fernet (AES-128-CBC + HMAC-SHA256) under
                                CALENDAR_TOKEN_KEY, as written before Day 2.

WRITES use the central service whenever ALLY_KEY_PROVIDER is configured, and
Fernet otherwise -- so a deploy that has not been given KMS keys behaves exactly
as it did before, and enabling the provider is what switches new writes over.
Nothing is bulk re-encrypted: a legacy refresh token is upgraded only when its
connection is next refreshed (connections.access_token).

READS never depend on which mode is active: an ally1 value goes to the central
service, a Fernet value to CALENDAR_TOKEN_KEY. CALENDAR_TOKEN_KEY therefore has
to stay set until no legacy row remains (`is_legacy`), or those connections
become unreadable -- they are reported as `error`, never silently dropped.

There is deliberately NO default key and no fallback to plaintext in either
mode: a misconfigured deploy must fail closed at the point of use.
"""

from __future__ import annotations

from functools import lru_cache

from app.core.config import settings
from app.core.crypto import DataDomain, EncryptionUnavailableError, is_envelope
from app.core.crypto import factory as crypto_factory
from app.core.logger import logger

TABLE = "calendar_connections"
ACCESS_TOKEN_COLUMN = "access_token_encrypted"
REFRESH_TOKEN_COLUMN = "refresh_token_encrypted"

FORMAT_CENTRAL = "ally1"
FORMAT_LEGACY_FERNET = "fernet"


class TokenEncryptionUnavailableError(RuntimeError):
    """Tokens cannot be encrypted or decrypted with the configuration present.

    Raised at the point a token would be written or read, not at import: the
    rest of the app -- and Plan Your Day itself -- must keep working on a deploy
    that has no calendar key set. Only the calendar feature is unavailable.
    """


@lru_cache(maxsize=1)
def _fernet():
    from cryptography.fernet import Fernet

    key = (settings.CALENDAR_TOKEN_KEY or "").strip()
    if not key:
        raise TokenEncryptionUnavailableError(
            "CALENDAR_TOKEN_KEY is not set, so calendar tokens cannot be stored "
            "safely. Generate one with: "
            "python -c \"from cryptography.fernet import Fernet; "
            "print(Fernet.generate_key().decode())\""
        )
    try:
        return Fernet(key.encode())
    except Exception as exc:  # malformed key -- wrong length, not base64, ...
        raise TokenEncryptionUnavailableError(
            "CALENDAR_TOKEN_KEY is not a valid Fernet key (needs 32 url-safe "
            "base64-encoded bytes)."
        ) from exc


def _legacy_available() -> bool:
    try:
        _fernet()
        return True
    except TokenEncryptionUnavailableError:
        return False


def _central_available() -> bool:
    return crypto_factory.is_configured()


def write_format() -> str | None:
    """Which format a token written now would get: "ally1", "fernet", or None
    when neither is configured."""
    if _central_available():
        return FORMAT_CENTRAL
    if _legacy_available():
        return FORMAT_LEGACY_FERNET
    return None


def is_available() -> bool:
    """Can tokens be encrypted right now?

    Lets the connect endpoint refuse cleanly with "calendar sync isn't
    configured" instead of starting an OAuth flow that can only fail after the
    founder has already granted Google access -- the worst possible moment to
    discover a missing env var.
    """
    return write_format() is not None


def is_legacy(ciphertext: str) -> bool:
    """A stored value still in the pre-Day-2 Fernet format."""
    return bool(ciphertext) and not is_envelope(ciphertext)


_legacy_write_logged = False


def _note_legacy_write() -> None:
    # Once per process: enough to answer "are calendar tokens still being written
    # in the legacy format here?" from the logs, without a line per token.
    global _legacy_write_logged
    if not _legacy_write_logged:
        _legacy_write_logged = True
        logger.warning("calendar_tokens_written_in_legacy_format",
                       extra={"impact": "ALLY_KEY_PROVIDER is not configured; new calendar "
                                        "tokens use CALENDAR_TOKEN_KEY (Fernet)"})


def _require_binding(founder_id: int | None, db) -> int:
    if founder_id is None or db is None:
        # A programming error, not a configuration one: the central format binds
        # every token to its founder, so a caller must say whose token it is.
        raise ValueError("founder_id and db are required to use the central crypto service")
    return founder_id


def encrypt(plaintext: str, *, founder_id: int | None = None, db=None,
            column: str = ACCESS_TOKEN_COLUMN) -> str:
    """Encrypt a token for storage. Empty in, empty out.

    The empty case is real: Google omits refresh_token on re-consent when the
    user has already granted offline access, and storing an encrypted empty
    string would be indistinguishable from a genuine token until it failed.
    """
    if not plaintext:
        return ""
    if _central_available():
        bound_founder = _require_binding(founder_id, db)
        try:
            return crypto_factory.get_crypto_service(db).encrypt(
                DataDomain.INTEGRATION, bound_founder, plaintext, table=TABLE, column=column)
        except EncryptionUnavailableError as exc:
            raise TokenEncryptionUnavailableError(str(exc)) from None
    _note_legacy_write()
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str, *, founder_id: int | None = None, db=None,
            column: str = ACCESS_TOKEN_COLUMN) -> str:
    """Read a stored token back, whichever format it is in.

    Returns "" for an empty column rather than raising, so callers can treat
    "no refresh token stored" as a normal state. A ciphertext that fails to
    authenticate DOES raise -- that means the key changed or the row was
    tampered with, and quietly returning "" would turn a security event into a
    confusing reconnect prompt.
    """
    if not ciphertext:
        return ""
    if is_envelope(ciphertext):
        bound_founder = _require_binding(founder_id, db)
        if not _central_available():
            raise TokenEncryptionUnavailableError(
                "this token was written by the central crypto service, which is "
                "not configured (ALLY_KEY_PROVIDER)")
        try:
            return crypto_factory.get_crypto_service(db).decrypt(
                DataDomain.INTEGRATION, bound_founder, ciphertext, table=TABLE, column=column)
        except EncryptionUnavailableError as exc:
            raise TokenEncryptionUnavailableError(str(exc)) from None
    return _fernet().decrypt(ciphertext.encode()).decode()
