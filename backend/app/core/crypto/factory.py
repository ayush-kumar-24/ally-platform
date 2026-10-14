"""Wiring: choose the key provider from configuration and build CryptoService.

Selection is explicit (`ALLY_KEY_PROVIDER`) and fails closed:

  ""      unconfigured. `is_configured()` is False and any attempt to use the
          service raises EncryptionUnavailableError. This is the default, so a
          deploy that has not been given keys keeps working exactly as before
          for everything that does not encrypt.
  "local" LocalKeyProvider with `ALLY_LOCAL_MASTER_KEY`. REFUSED when
          ENVIRONMENT is production.
  "kms"   KMSKeyProvider with `ALLY_KMS_DATA_KEY_ARN` and
          `ALLY_KMS_INTEGRATION_KEY_ARN` (index keys via `ALLY_KMS_INDEX_KEY_ARN`
          + `ALLY_INDEX_KEYS_WRAPPED`, needed only for hashing).

Anything else is refused. There is no implicit fallback from kms to local, and
no auto-generated development key: data encrypted under a key that vanished on
restart is data lost.

Refusal happens at the point of use, not at boot. KEY_MANAGEMENT_DESIGN.md D-77
asks production to refuse to boot without KMS; that is deferred until the KMS
keys exist (Day 5), because a boot failure today would take down a production
that does not encrypt anything yet. See the Day 2 notes in that document.
"""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto.cache import DataKeyCache
from app.core.crypto.domains import MASTER_DATA, MASTER_INTEGRATION
from app.core.crypto.errors import EncryptionUnavailableError
from app.core.crypto.providers import (
    PROVIDER_KMS,
    PROVIDER_LOCAL,
    KeyProvider,
    KMSKeyProvider,
    LocalKeyProvider,
    decode_master_key,
)
from app.core.crypto.repository import (
    FounderDataKeyRepository,
    SqlFounderDataKeyRepository,
)
from app.core.crypto.service import CryptoMetrics, CryptoService


def crypto_env() -> str:
    """The environment name bound into every AAD and KMS encryption context.
    Changing it makes existing ciphertext undecryptable -- treat ENVIRONMENT as
    immutable once data is encrypted in an environment."""
    return (settings.ENVIRONMENT or "").strip().lower()


def configured_provider_name() -> str:
    return (settings.ALLY_KEY_PROVIDER or "").strip().lower()


@lru_cache(maxsize=1)
def get_key_provider() -> KeyProvider:
    name = configured_provider_name()
    if name == "":
        raise EncryptionUnavailableError("ALLY_KEY_PROVIDER is not set")
    if name == PROVIDER_LOCAL:
        if settings.is_production:
            raise EncryptionUnavailableError("the local key provider is refused in production")
        return LocalKeyProvider(decode_master_key(settings.ALLY_LOCAL_MASTER_KEY),
                                index_version=max(1, settings.ALLY_INDEX_KEY_VERSION))
    if name == PROVIDER_KMS:
        return KMSKeyProvider(
            env=crypto_env(),
            master_key_ids={MASTER_DATA: settings.ALLY_KMS_DATA_KEY_ARN.strip(),
                            MASTER_INTEGRATION: settings.ALLY_KMS_INTEGRATION_KEY_ARN.strip()},
            index_key_id=settings.ALLY_KMS_INDEX_KEY_ARN.strip(),
            wrapped_index_keys=settings.ALLY_INDEX_KEYS_WRAPPED,
            index_version=settings.ALLY_INDEX_KEY_VERSION or None,
            region=settings.ALLY_KMS_REGION.strip())
    raise EncryptionUnavailableError("ALLY_KEY_PROVIDER must be 'kms' or 'local'")


def is_configured() -> bool:
    """Can data be encrypted right now? Never raises."""
    try:
        get_key_provider()
        return True
    except EncryptionUnavailableError:
        return False


# One cache and one metrics registry per process, shared by every per-request
# CryptoService so a data key unwrapped in one request serves the next.
_cache: DataKeyCache | None = None
_metrics = CryptoMetrics()


def _shared_cache() -> DataKeyCache:
    global _cache
    if _cache is None:
        _cache = DataKeyCache(ttl_seconds=settings.ALLY_DEK_CACHE_TTL_SECONDS,
                              max_entries=settings.ALLY_DEK_CACHE_MAX)
    return _cache


def get_crypto_service(db: Session,
                       repository: FounderDataKeyRepository | None = None) -> CryptoService:
    """A CryptoService bound to this database session's transaction.

    Raises EncryptionUnavailableError when no provider is configured. Callers
    that must keep working without crypto check `is_configured()` first.
    """
    return CryptoService(provider=get_key_provider(),
                         repository=repository or SqlFounderDataKeyRepository(db),
                         cache=_shared_cache(), env=crypto_env(), metrics=_metrics)


def crypto_metrics() -> dict[str, int]:
    return _metrics.snapshot()


def reset_for_tests() -> None:
    """Forget the cached provider and data keys. Tests that change crypto
    settings call this before and after."""
    global _cache
    get_key_provider.cache_clear()
    if _cache is not None:
        _cache.clear()
    _cache = None
