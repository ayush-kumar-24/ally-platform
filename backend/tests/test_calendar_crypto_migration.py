"""Calendar token encryption: legacy Fernet -> central crypto service.

The contract (docs/security/KEY_MANAGEMENT_DESIGN.md §8):

  * a token written as Fernet before Day 2 stays readable, whether or not the
    central service is configured;
  * once ALLY_KEY_PROVIDER is configured, every NEW write uses the central
    service (ally1 envelope, domain `integration`, bound to founder + column);
  * with no provider configured, writes stay Fernet exactly as before;
  * an existing connection is never silently invalidated: a legacy refresh
    token is upgraded only when the connection is refreshed, and a failed
    upgrade keeps the readable legacy value.

The database is never touched: the central service runs on the in-memory key
repository and the existing calendar test doubles.
"""

from __future__ import annotations

import base64
import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.calendar_sync import connections, crypto, google_oauth
from app.calendar_sync.db_models import STATUS_ACTIVE, STATUS_ERROR
from app.core.config import settings
from app.core.crypto import factory
from app.core.crypto.cache import DataKeyCache
from app.core.crypto.envelope import CiphertextEnvelope
from app.core.crypto.errors import DecryptionError
from app.core.crypto.providers import LocalKeyProvider
from app.core.crypto.repository import InMemoryFounderDataKeyRepository
from app.core.crypto.service import CryptoService
from app.core.logger import JSONFormatter

FERNET_KEY = "8Nq2rW1sT4vX7yZ0aB3cD6eF9gH2iJ5kL8mN1oP4qR0="
MASTER = bytes(range(32))
FOUNDER = 7


class _FakeSession:
    def __init__(self):
        self.committed = 0
        self.deleted = []

    def commit(self):
        self.committed += 1

    def rollback(self):
        pass

    def delete(self, obj):
        self.deleted.append(obj)

    def add(self, obj):
        pass

    def refresh(self, obj):
        pass


def _row(**overrides):
    row = SimpleNamespace(
        connection_id="c1", founder_id=FOUNDER, provider="google", account_email="",
        access_token_encrypted="", refresh_token_encrypted="",
        token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        status=STATUS_ACTIVE, last_error="",
        connected_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc))
    for k, v in overrides.items():
        setattr(row, k, v)
    return row


@pytest.fixture
def legacy_key(monkeypatch):
    monkeypatch.setattr(settings, "CALENDAR_TOKEN_KEY", FERNET_KEY)
    crypto._fernet.cache_clear()
    yield
    crypto._fernet.cache_clear()


@pytest.fixture
def central_off(monkeypatch):
    factory.reset_for_tests()
    monkeypatch.setattr(settings, "ALLY_KEY_PROVIDER", "")
    yield
    factory.reset_for_tests()


@pytest.fixture
def central(monkeypatch):
    """The central service ON (local provider), backed by one in-memory key store
    shared across calls -- what a real deployment's founder_data_keys table is."""
    factory.reset_for_tests()
    monkeypatch.setattr(settings, "ALLY_KEY_PROVIDER", "local")
    monkeypatch.setattr(settings, "ALLY_LOCAL_MASTER_KEY",
                        base64.urlsafe_b64encode(MASTER).decode())
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    repo = InMemoryFounderDataKeyRepository()
    cache = DataKeyCache()

    def _svc(db, repository=None):
        return CryptoService(provider=LocalKeyProvider(MASTER), repository=repo,
                             cache=cache, env="development")

    monkeypatch.setattr(factory, "get_crypto_service", _svc)
    yield repo
    factory.reset_for_tests()


def _legacy(plaintext: str) -> str:
    """A token exactly as the pre-Day-2 code wrote it."""
    return crypto._fernet().encrypt(plaintext.encode()).decode()


# --- with the central service OFF: nothing changes -----------------------------

def test_without_a_provider_new_writes_stay_fernet(legacy_key, central_off):
    token = crypto.encrypt("access-1")
    assert crypto.is_legacy(token)
    assert crypto.write_format() == crypto.FORMAT_LEGACY_FERNET
    assert crypto.decrypt(token) == "access-1"


def test_without_any_key_the_feature_is_unavailable(monkeypatch, central_off):
    monkeypatch.setattr(settings, "CALENDAR_TOKEN_KEY", "")
    crypto._fernet.cache_clear()
    assert crypto.is_available() is False
    with pytest.raises(crypto.TokenEncryptionUnavailableError):
        crypto.encrypt("secret")
    crypto._fernet.cache_clear()


def test_a_central_token_without_a_provider_fails_closed(legacy_key, central, monkeypatch):
    stored = crypto.encrypt("access-1", founder_id=FOUNDER, db=_FakeSession())
    factory.reset_for_tests()
    monkeypatch.setattr(settings, "ALLY_KEY_PROVIDER", "")
    with pytest.raises(crypto.TokenEncryptionUnavailableError):
        crypto.decrypt(stored, founder_id=FOUNDER, db=_FakeSession())


# --- with the central service ON ------------------------------------------------

def test_new_writes_use_the_central_service(legacy_key, central):
    db = _FakeSession()
    stored = crypto.encrypt("access-1", founder_id=FOUNDER, db=db,
                            column=crypto.ACCESS_TOKEN_COLUMN)
    assert stored.startswith("ally1.integration.1.")
    assert not crypto.is_legacy(stored)
    assert "access-1" not in stored
    assert crypto.decrypt(stored, founder_id=FOUNDER, db=db,
                          column=crypto.ACCESS_TOKEN_COLUMN) == "access-1"
    assert central.get_active(FOUNDER, "integration").key_version == 1


def test_legacy_fernet_tokens_stay_readable(legacy_key, central):
    old = _legacy("refresh-from-august")
    assert crypto.decrypt(old, founder_id=FOUNDER, db=_FakeSession(),
                          column=crypto.REFRESH_TOKEN_COLUMN) == "refresh-from-august"
    # ...including through call sites that predate the founder binding.
    assert crypto.decrypt(old) == "refresh-from-august"


def test_tampered_legacy_token_still_fails_loudly(legacy_key, central):
    from cryptography.fernet import InvalidToken

    token = _legacy("refresh-token-abc")
    tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    with pytest.raises(InvalidToken):
        crypto.decrypt(tampered, founder_id=FOUNDER, db=_FakeSession())


def test_central_tokens_are_bound_to_founder_and_column(legacy_key, central):
    db = _FakeSession()
    stored = crypto.encrypt("access-1", founder_id=FOUNDER, db=db,
                            column=crypto.ACCESS_TOKEN_COLUMN)
    crypto.encrypt("x", founder_id=FOUNDER + 1, db=db)  # the other founder has a key too
    with pytest.raises(DecryptionError):
        crypto.decrypt(stored, founder_id=FOUNDER + 1, db=db, column=crypto.ACCESS_TOKEN_COLUMN)
    with pytest.raises(DecryptionError):  # an access token pasted into the refresh column
        crypto.decrypt(stored, founder_id=FOUNDER, db=db, column=crypto.REFRESH_TOKEN_COLUMN)


def test_tampered_central_token_fails_closed(legacy_key, central):
    db = _FakeSession()
    stored = crypto.encrypt("access-1", founder_id=FOUNDER, db=db)
    env = CiphertextEnvelope.from_text(stored)
    sealed = bytearray(env.sealed)
    sealed[0] ^= 1
    tampered = CiphertextEnvelope(domain=env.domain, key_version=env.key_version,
                                  nonce=env.nonce, sealed=bytes(sealed)).to_text()
    with pytest.raises(DecryptionError):
        crypto.decrypt(tampered, founder_id=FOUNDER, db=db)


def test_central_writes_require_the_founder_binding(legacy_key, central):
    with pytest.raises(ValueError):
        crypto.encrypt("access-1")


def test_central_service_works_without_the_legacy_key(monkeypatch, central):
    monkeypatch.setattr(settings, "CALENDAR_TOKEN_KEY", "")
    crypto._fernet.cache_clear()
    assert crypto.is_available() is True
    stored = crypto.encrypt("access-1", founder_id=FOUNDER, db=_FakeSession())
    assert crypto.decrypt(stored, founder_id=FOUNDER, db=_FakeSession()) == "access-1"
    crypto._fernet.cache_clear()


# --- the connection lifecycle -----------------------------------------------------

def test_save_connection_writes_both_tokens_in_the_central_format(legacy_key, central, monkeypatch):
    saved = {}

    class _Row(SimpleNamespace):
        pass

    monkeypatch.setattr(connections, "get_connection", lambda db, fid, provider="google": None)
    monkeypatch.setattr(connections, "CalendarConnectionRow",
                        lambda **kw: saved.setdefault("row", _Row(**kw)))
    bundle = google_oauth.TokenBundle(access_token="access-new", refresh_token="refresh-new",
                                      expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                                      account_email="founder@gmail.com")
    db = _FakeSession()
    row = connections.save_connection(db, FOUNDER, bundle)

    assert row.access_token_encrypted.startswith("ally1.integration.")
    assert row.refresh_token_encrypted.startswith("ally1.integration.")
    assert crypto.decrypt(row.refresh_token_encrypted, founder_id=FOUNDER, db=db,
                          column=crypto.REFRESH_TOKEN_COLUMN) == "refresh-new"
    assert db.committed == 1


def test_a_still_valid_legacy_access_token_is_used_as_is(legacy_key, central):
    row = _row(access_token_encrypted=_legacy("still-good"))
    assert connections.access_token(_FakeSession(), row) == "still-good"
    assert crypto.is_legacy(row.access_token_encrypted)  # read paths never rewrite


def test_refresh_upgrades_a_legacy_connection_to_the_central_format(legacy_key, central, monkeypatch):
    monkeypatch.setattr(google_oauth, "refresh", lambda rt: google_oauth.TokenBundle(
        access_token="fresh", refresh_token="", account_email="",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
    row = _row(access_token_encrypted=_legacy("old"),
               refresh_token_encrypted=_legacy("refresh-1"),
               token_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    db = _FakeSession()

    assert connections.access_token(db, row) == "fresh"
    assert row.status == STATUS_ACTIVE
    assert not crypto.is_legacy(row.access_token_encrypted)
    assert not crypto.is_legacy(row.refresh_token_encrypted)
    assert crypto.decrypt(row.refresh_token_encrypted, founder_id=FOUNDER, db=db,
                          column=crypto.REFRESH_TOKEN_COLUMN) == "refresh-1"
    assert db.committed == 1


def test_a_failed_upgrade_keeps_the_readable_legacy_refresh_token(legacy_key, central, monkeypatch):
    monkeypatch.setattr(google_oauth, "refresh", lambda rt: google_oauth.TokenBundle(
        access_token="fresh", refresh_token="", account_email="",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
    legacy_refresh = _legacy("refresh-1")
    row = _row(access_token_encrypted=_legacy("old"), refresh_token_encrypted=legacy_refresh,
               token_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))

    real_encrypt = crypto.encrypt

    def _encrypt(plaintext, **kw):
        if kw.get("column") == crypto.REFRESH_TOKEN_COLUMN:
            raise crypto.TokenEncryptionUnavailableError("KMS unreachable")
        return real_encrypt(plaintext, **kw)

    monkeypatch.setattr(crypto, "encrypt", _encrypt)
    assert connections.access_token(_FakeSession(), row) == "fresh"
    assert row.refresh_token_encrypted == legacy_refresh
    assert row.status == STATUS_ACTIVE


def test_without_a_provider_refresh_keeps_writing_fernet(legacy_key, central_off, monkeypatch):
    monkeypatch.setattr(google_oauth, "refresh", lambda rt: google_oauth.TokenBundle(
        access_token="fresh", refresh_token="", account_email="",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
    row = _row(access_token_encrypted=_legacy("old"), refresh_token_encrypted=_legacy("refresh-1"),
               token_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    assert connections.access_token(_FakeSession(), row) == "fresh"
    assert crypto.is_legacy(row.access_token_encrypted)
    assert crypto.is_legacy(row.refresh_token_encrypted)


def test_a_mixed_format_connection_disconnects_cleanly(legacy_key, central, monkeypatch):
    revoked = []
    monkeypatch.setattr(google_oauth, "revoke", revoked.append)
    db = _FakeSession()
    row = _row(access_token_encrypted=crypto.encrypt("access-new", founder_id=FOUNDER, db=db),
               refresh_token_encrypted=_legacy("refresh-legacy"))
    monkeypatch.setattr(connections, "get_connection", lambda db, fid, provider="google": row)
    assert connections.disconnect(db, FOUNDER) is True
    assert revoked == ["refresh-legacy"] and db.deleted == [row]


def test_an_unreadable_token_marks_error_not_revoked(legacy_key, central, monkeypatch):
    """A key problem is our outage, not the founder withdrawing access."""
    db = _FakeSession()
    stored = crypto.encrypt("access-1", founder_id=FOUNDER, db=db)
    # A process whose master key no longer matches the one the data key was
    # wrapped under (a mis-set key, a KMS grant revoked), with a cold cache.
    wrong = CryptoService(provider=LocalKeyProvider(bytes(range(1, 33))), repository=central,
                          cache=DataKeyCache(), env="development")
    monkeypatch.setattr(factory, "get_crypto_service", lambda db, repository=None: wrong)
    row = _row(access_token_encrypted=stored)
    assert connections.access_token(db, row) is None
    assert row.status == STATUS_ERROR


# --- logs ---------------------------------------------------------------------

def test_tokens_never_reach_the_logs(legacy_key, central, monkeypatch, caplog):
    monkeypatch.setattr(google_oauth, "refresh", lambda rt: google_oauth.TokenBundle(
        access_token="fresh-access-SECRET", refresh_token="", account_email="",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
    with caplog.at_level(logging.DEBUG):
        row = _row(access_token_encrypted=_legacy("old-access-SECRET"),
                   refresh_token_encrypted=_legacy("refresh-SECRET"),
                   token_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
        connections.access_token(_FakeSession(), row)
        broken = _row(access_token_encrypted="ally1.integration.1." + "A" * 60)
        connections.access_token(_FakeSession(), broken)

    formatter = JSONFormatter()
    rendered = " ".join(formatter.format(r) + json.dumps(r.__dict__, default=str)
                        for r in caplog.records)
    for secret in ["old-access-SECRET", "refresh-SECRET", "fresh-access-SECRET",
                   row.access_token_encrypted, row.refresh_token_encrypted]:
        assert secret not in rendered
