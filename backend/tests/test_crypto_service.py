"""CryptoService: authenticated encryption, key versions, rotation, destruction,
token hashing and blind indexes (app/core/crypto/service.py).

Runs entirely in memory -- LocalKeyProvider plus InMemoryFounderDataKeyRepository
-- so it needs no AWS and no database and runs in CI. The same service code runs
against KMS and Postgres in production; tests/test_crypto_kms_provider.py and
tests/test_crypto_repository_pg.py cover those edges.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os

import pytest

from app.core.config import settings
from app.core.crypto import factory
from app.core.crypto.cache import DataKeyCache
from app.core.crypto.domains import DataDomain
from app.core.crypto.envelope import CiphertextEnvelope
from app.core.crypto.errors import (
    DecryptionError,
    EncryptionUnavailableError,
    EnvelopeFormatError,
    KeyDestroyedError,
    KeyNotFoundError,
    KeyUnwrapError,
    UnknownDomainError,
)
from app.core.crypto.models import STATUS_ACTIVE, STATUS_DECRYPT_ONLY, STATUS_DESTROYED
from app.core.crypto.providers import LocalKeyProvider
from app.core.crypto.repository import InMemoryFounderDataKeyRepository
from app.core.crypto.service import CryptoService
from app.core.logger import JSONFormatter

MASTER_A = bytes(range(32))
MASTER_B = bytes(range(1, 33))
FOUNDER = 4242
OTHER_FOUNDER = 4343
SECRET = "I am about to run out of runway and have told nobody."
LOC = {"table": "messages", "column": "content"}


def _service(master=MASTER_A, repo=None, cache=None, env="test", clock=None, index_version=1):
    return CryptoService(
        provider=LocalKeyProvider(master, index_version=index_version),
        repository=repo if repo is not None else InMemoryFounderDataKeyRepository(),
        cache=cache if cache is not None else DataKeyCache(
            ttl_seconds=300, max_entries=64, **({"clock": clock} if clock else {})),
        env=env)


@pytest.fixture
def svc():
    return _service()


# --- round trips ---------------------------------------------------------------

@pytest.mark.parametrize("domain", list(DataDomain))
def test_round_trip_in_every_domain(svc, domain):
    stored = svc.encrypt(domain, FOUNDER, SECRET, **LOC)
    assert stored.startswith(f"ally1.{domain.value}.1.")
    assert SECRET not in stored
    assert svc.decrypt(domain, FOUNDER, stored, **LOC) == SECRET


def test_unicode_and_empty_strings_round_trip(svc):
    for value in ["", "₹ 1 crore राजस्व", "emoji 🚀", "x" * 8000]:
        stored = svc.encrypt(DataDomain.CHAT, FOUNDER, value, **LOC)
        assert svc.decrypt(DataDomain.CHAT, FOUNDER, stored, **LOC) == value


def test_empty_string_is_encrypted_not_left_bare(svc):
    assert svc.encrypt(DataDomain.CHAT, FOUNDER, "", **LOC) != ""


def test_same_plaintext_encrypts_differently_each_time(svc):
    a = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    b = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    assert a != b  # random nonce: equal values are not equal ciphertexts


def test_bytes_round_trip_for_object_storage(svc):
    data = os.urandom(4096)
    blob = svc.encrypt_bytes(DataDomain.REPORT, FOUNDER, data,
                             table="founder_reports", column="pdf")
    assert blob.startswith(b"ALLY1") and data not in blob
    assert svc.decrypt_bytes(DataDomain.REPORT, FOUNDER, blob,
                             table="founder_reports", column="pdf") == data


def test_json_round_trip_for_structured_columns(svc):
    value = {"band": "fragile", "red_flags": ["cash", "team"], "score": 41.5, "note": None}
    stored = svc.encrypt_json(DataDomain.REPORT, FOUNDER, value,
                              table="founder_reports", column="business_dna")
    assert "fragile" not in stored
    assert svc.decrypt_json(DataDomain.REPORT, FOUNDER, stored,
                            table="founder_reports", column="business_dna") == value


def test_non_text_input_is_refused(svc):
    with pytest.raises(TypeError):
        svc.encrypt(DataDomain.CHAT, FOUNDER, b"bytes", **LOC)
    with pytest.raises(TypeError):
        svc.encrypt_bytes(DataDomain.CHAT, FOUNDER, "text", **LOC)


@pytest.mark.parametrize("bad", [0, -1, "42", None, True, 4.2])
def test_founder_id_must_be_a_positive_int(svc, bad):
    with pytest.raises(ValueError):
        svc.encrypt(DataDomain.CHAT, bad, SECRET, **LOC)


def test_unknown_domain_is_refused(svc):
    with pytest.raises(UnknownDomainError):
        svc.encrypt("passwords", FOUNDER, SECRET, **LOC)


# --- binding: the AAD makes moved ciphertext fail ---------------------------------

def test_value_cannot_be_moved_to_another_founder(svc):
    stored = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    svc.encrypt(DataDomain.CHAT, OTHER_FOUNDER, "theirs", **LOC)  # they have keys too
    with pytest.raises(DecryptionError):
        svc.decrypt(DataDomain.CHAT, OTHER_FOUNDER, stored, **LOC)


def test_value_cannot_be_moved_to_another_column_or_table(svc):
    stored = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    with pytest.raises(DecryptionError):
        svc.decrypt(DataDomain.CHAT, FOUNDER, stored, table="messages", column="title")
    with pytest.raises(DecryptionError):
        svc.decrypt(DataDomain.CHAT, FOUNDER, stored, table="conversations", column="content")


def test_value_cannot_be_read_as_another_domain(svc):
    stored = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    with pytest.raises(DecryptionError):
        svc.decrypt(DataDomain.MEMORY, FOUNDER, stored, **LOC)


def test_value_cannot_be_moved_to_another_environment():
    repo = InMemoryFounderDataKeyRepository()
    stored = _service(repo=repo, env="staging").encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    with pytest.raises(DecryptionError):  # different env => different KMS context and AAD
        _service(repo=repo, env="production").decrypt(DataDomain.CHAT, FOUNDER, stored, **LOC)


# --- tampering and corruption fail closed ---------------------------------------

def _flip(stored: str, position: int) -> str:
    env = CiphertextEnvelope.from_text(stored)
    raw = bytearray(env.nonce + env.sealed)
    raw[position % len(raw)] ^= 0x01
    return CiphertextEnvelope(domain=env.domain, key_version=env.key_version,
                              nonce=bytes(raw[:12]), sealed=bytes(raw[12:])).to_text()


@pytest.mark.parametrize("position", [0, 11, 12, 20, -1, -16])
def test_any_flipped_bit_fails_closed(svc, position):
    stored = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    with pytest.raises(DecryptionError):
        svc.decrypt(DataDomain.CHAT, FOUNDER, _flip(stored, position), **LOC)


def test_truncated_ciphertext_fails_closed(svc):
    stored = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    with pytest.raises(DecryptionError):
        svc.decrypt(DataDomain.CHAT, FOUNDER, stored[:-6], **LOC)


@pytest.mark.parametrize("value", ["", "not encrypted at all", "ally1.chat.1.@@@", "gAAAAAB-fernet"])
def test_corrupted_or_plaintext_envelope_fails_closed(svc, value):
    with pytest.raises(EnvelopeFormatError):
        svc.decrypt(DataDomain.CHAT, FOUNDER, value, **LOC)


def test_decryption_errors_never_return_partial_plaintext(svc):
    stored = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    try:
        svc.decrypt(DataDomain.CHAT, FOUNDER, _flip(stored, -1), **LOC)
    except DecryptionError as exc:
        assert SECRET not in str(exc) and stored not in str(exc)
    else:  # pragma: no cover
        pytest.fail("tampered ciphertext decrypted")


# --- wrong key / missing key / wrong version --------------------------------------

def test_wrong_master_key_cannot_unwrap(svc):
    repo = InMemoryFounderDataKeyRepository()
    stored = _service(MASTER_A, repo=repo).encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    with pytest.raises(KeyUnwrapError):
        _service(MASTER_B, repo=repo).decrypt(DataDomain.CHAT, FOUNDER, stored, **LOC)


def test_missing_key_row_fails_closed(svc):
    stored = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    fresh = _service()  # empty repository: the key does not exist
    with pytest.raises(KeyNotFoundError):
        fresh.decrypt(DataDomain.CHAT, FOUNDER, stored, **LOC)


def test_wrong_key_version_fails_closed(svc):
    stored = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    env = CiphertextEnvelope.from_text(stored)
    claims_v9 = CiphertextEnvelope(domain=env.domain, key_version=9,
                                   nonce=env.nonce, sealed=env.sealed).to_text()
    with pytest.raises(KeyNotFoundError):
        svc.decrypt(DataDomain.CHAT, FOUNDER, claims_v9, **LOC)


def test_envelope_relabelled_to_an_existing_other_version_fails_closed(svc):
    v1 = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    svc.rotate_founder_key(DataDomain.CHAT, FOUNDER, actor="system:test", reason="test")
    env = CiphertextEnvelope.from_text(v1)
    relabelled = CiphertextEnvelope(domain=env.domain, key_version=2,
                                    nonce=env.nonce, sealed=env.sealed).to_text()
    with pytest.raises(DecryptionError):
        svc.decrypt(DataDomain.CHAT, FOUNDER, relabelled, **LOC)


def test_unconfigured_index_keys_fail_closed():
    class _NoIndex(LocalKeyProvider):
        def index_keys(self):
            raise EncryptionUnavailableError("index keys are not configured")
    svc = CryptoService(provider=_NoIndex(MASTER_A), repository=InMemoryFounderDataKeyRepository(),
                        cache=DataKeyCache(), env="test")
    with pytest.raises(EncryptionUnavailableError):
        svc.token_hash("report_share", "tok")


# --- key versions and rotation ----------------------------------------------------

def test_first_encrypt_creates_version_1_per_founder_and_domain(svc):
    svc.encrypt(DataDomain.CHAT, FOUNDER, "a", **LOC)
    svc.encrypt(DataDomain.CHAT, FOUNDER, "b", **LOC)
    svc.encrypt(DataDomain.MEMORY, FOUNDER, "c", **LOC)
    svc.encrypt(DataDomain.CHAT, OTHER_FOUNDER, "d", **LOC)
    keys = svc.list_keys(FOUNDER)
    assert [(k.domain, k.key_version, k.status) for k in keys] == [
        ("chat", 1, STATUS_ACTIVE), ("memory", 1, STATUS_ACTIVE)]
    assert all(k.wrapped_dek is None for k in keys)  # listings never carry key material


def test_rotation_encrypts_new_and_still_decrypts_old(svc):
    old = svc.encrypt(DataDomain.CHAT, FOUNDER, "before rotation", **LOC)
    assert svc.rotate_founder_key(DataDomain.CHAT, FOUNDER, actor="system:test",
                                  reason="scheduled") == 2
    new = svc.encrypt(DataDomain.CHAT, FOUNDER, "after rotation", **LOC)

    assert old.startswith("ally1.chat.1.") and new.startswith("ally1.chat.2.")
    assert svc.decrypt(DataDomain.CHAT, FOUNDER, old, **LOC) == "before rotation"
    assert svc.decrypt(DataDomain.CHAT, FOUNDER, new, **LOC) == "after rotation"
    statuses = {k.key_version: k.status for k in svc.list_keys(FOUNDER)}
    assert statuses == {1: STATUS_DECRYPT_ONLY, 2: STATUS_ACTIVE}
    assert svc.current_key_version(DataDomain.CHAT, FOUNDER) == 2


def test_rotation_is_seen_by_another_process_after_cache_expiry():
    repo = InMemoryFounderDataKeyRepository()
    now = [0.0]
    a = _service(repo=repo, cache=DataKeyCache(ttl_seconds=300, clock=lambda: now[0]))
    b = _service(repo=repo, cache=DataKeyCache(ttl_seconds=300, clock=lambda: now[0]))
    b.encrypt(DataDomain.CHAT, FOUNDER, "warm b's cache", **LOC)
    a.rotate_founder_key(DataDomain.CHAT, FOUNDER, actor="system:test", reason="test")
    assert b.encrypt(DataDomain.CHAT, FOUNDER, "x", **LOC).startswith("ally1.chat.1.")
    now[0] += 301
    assert b.encrypt(DataDomain.CHAT, FOUNDER, "x", **LOC).startswith("ally1.chat.2.")


def test_reencrypt_moves_one_value_to_the_current_version(svc):
    old = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    assert svc.reencrypt(DataDomain.CHAT, FOUNDER, old, **LOC) == old  # already current
    svc.rotate_founder_key(DataDomain.CHAT, FOUNDER, actor="system:test", reason="test")
    moved = svc.reencrypt(DataDomain.CHAT, FOUNDER, old, **LOC)
    assert moved.startswith("ally1.chat.2.")
    assert svc.decrypt(DataDomain.CHAT, FOUNDER, moved, **LOC) == SECRET


def test_rotation_requires_an_existing_key_and_a_named_actor(svc):
    with pytest.raises(KeyNotFoundError):
        svc.rotate_founder_key(DataDomain.CHAT, FOUNDER, actor="system:test", reason="r")
    svc.encrypt(DataDomain.CHAT, FOUNDER, "x", **LOC)
    with pytest.raises(ValueError):
        svc.rotate_founder_key(DataDomain.CHAT, FOUNDER, actor="", reason="r")
    with pytest.raises(ValueError):
        svc.rotate_founder_key(DataDomain.CHAT, FOUNDER, actor="system:test", reason=" ")


# --- destruction ---------------------------------------------------------------

def test_destroyed_keys_make_every_value_unreadable(svc):
    chat = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    svc.rotate_founder_key(DataDomain.CHAT, FOUNDER, actor="system:test", reason="r")
    chat_v2 = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    report = svc.encrypt(DataDomain.REPORT, FOUNDER, SECRET, table="founder_reports", column="summary")
    keep = svc.encrypt(DataDomain.CHAT, OTHER_FOUNDER, "someone else", **LOC)

    receipt = svc.destroy_founder_keys(FOUNDER, actor="system:erasure",
                                       reason="account erasure test", confirm=True)
    assert receipt.keys_destroyed == 3 and receipt.actor == "system:erasure"

    for value, loc in [(chat, LOC), (chat_v2, LOC)]:
        with pytest.raises(KeyDestroyedError):
            svc.decrypt(DataDomain.CHAT, FOUNDER, value, **loc)
    with pytest.raises(KeyDestroyedError):
        svc.decrypt(DataDomain.REPORT, FOUNDER, report, table="founder_reports", column="summary")
    # Other founders are untouched.
    assert svc.decrypt(DataDomain.CHAT, OTHER_FOUNDER, keep, **LOC) == "someone else"


def test_destroyed_keys_are_wiped_and_audited(svc):
    svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    svc.destroy_founder_keys(FOUNDER, actor="system:erasure", reason="erasure #77", confirm=True)
    (row,) = svc._repo._rows.values()  # the in-memory store, including material
    assert row.status == STATUS_DESTROYED and row.wrapped_dek is None
    assert row.destroyed_by == "system:erasure" and row.destroy_reason == "erasure #77"
    assert row.destroyed_at is not None


def test_a_destroyed_founder_never_silently_gets_new_keys(svc):
    svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    svc.destroy_founder_keys(FOUNDER, actor="system:erasure", reason="r", confirm=True)
    with pytest.raises(KeyDestroyedError):
        svc.encrypt(DataDomain.CHAT, FOUNDER, "new data after erasure", **LOC)


def test_destruction_must_be_explicit(svc):
    svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    with pytest.raises(ValueError):
        svc.destroy_founder_keys(FOUNDER, actor="system:erasure", reason="r")
    with pytest.raises(ValueError):
        svc.destroy_founder_keys(FOUNDER, actor="system:erasure", reason="r", confirm="yes")
    with pytest.raises(ValueError):  # an email is never an acceptable actor
        svc.destroy_founder_keys(FOUNDER, actor="founder@example.com", reason="r", confirm=True)
    assert svc.list_keys(FOUNDER)[0].status == STATUS_ACTIVE


# --- token hashing / blind index ---------------------------------------------------

def test_token_hash_is_deterministic_and_verifies_in_constant_time(svc):
    token = "tA7_share-token-value-000000000000"
    h = svc.token_hash("report_share", token)
    assert h == svc.token_hash("report_share", token)
    assert h.startswith("h1.1.") and token not in h
    assert svc.verify_token_hash("report_share", token, h)
    assert not svc.verify_token_hash("report_share", token + "x", h)
    assert not svc.verify_token_hash("other_purpose", token, h)
    assert not svc.verify_token_hash("report_share", token, "garbage")
    assert not svc.verify_token_hash("report_share", token, "h1.99.AAAA")


def test_token_hash_and_blind_index_are_domain_separated(svc):
    assert svc.token_hash("email", "a@b.c") != svc.blind_index("email", "a@b.c")
    assert svc.blind_index("email", "a@b.c") != svc.blind_index("phone", "a@b.c")


def test_blind_index_is_deterministic_across_service_instances():
    a = _service().blind_index("email", "founder@example.com")
    b = _service().blind_index("email", "founder@example.com")
    assert a == b


def test_blind_index_depends_on_the_key_and_the_environment():
    value = "founder@example.com"
    base = _service().blind_index("email", value)
    assert _service(MASTER_B).blind_index("email", value) != base
    assert _service(env="production").blind_index("email", value) != base


def test_blind_index_is_not_reversible_or_an_unkeyed_hash(svc):
    value = "founder@example.com"
    idx = svc.blind_index("email", value)
    digest = base64.urlsafe_b64decode(idx.split(".", 2)[2] + "==")
    # Not the value, not the plain SHA-256 an attacker could precompute, and the
    # same fixed length whatever the input length -- nothing about the value
    # survives except equality.
    assert value not in idx
    assert digest != hashlib.sha256(value.encode()).digest()
    assert len(digest) == 32
    assert len(svc.blind_index("email", "x")) == len(svc.blind_index("email", "x" * 500))


def test_blind_index_candidates_cover_every_index_version():
    svc = _service(index_version=2)
    candidates = svc.blind_index_candidates("email", "founder@example.com")
    assert [c.split(".")[1] for c in candidates] == ["2", "1"]
    assert svc.blind_index("email", "founder@example.com") == candidates[0]
    assert _service(index_version=1).blind_index("email", "founder@example.com") == candidates[1]


@pytest.mark.parametrize("label", ["", "Email", "e|mail", "email address", "x" * 80])
def test_hash_labels_are_restricted(svc, label):
    with pytest.raises(ValueError):
        svc.blind_index(label, "v")


# --- cache: keys are cached only once durable --------------------------------------

class _DeferredCommitRepo(InMemoryFounderDataKeyRepository):
    """Models a SQL transaction: inserts are uncommitted until commit()."""

    def __init__(self):
        super().__init__()
        self._pending, self._uncommitted = [], set()

    def insert_first(self, record):
        ok = super().insert_first(record)
        if ok:
            self._uncommitted.add((record.founder_id, record.domain, record.key_version))
        return ok

    def after_commit(self, callback):
        self._pending.append(callback)

    def is_uncommitted(self, founder_id, domain, key_version):
        return (founder_id, domain, key_version) in self._uncommitted

    def commit(self):
        callbacks, self._pending, self._uncommitted = self._pending, [], set()
        for cb in callbacks:
            cb()

    def rollback(self):
        for key in self._uncommitted:
            self._rows.pop(key, None)
        self._pending, self._uncommitted = [], set()


def test_a_new_key_is_not_cached_until_its_row_commits():
    repo, cache = _DeferredCommitRepo(), DataKeyCache()
    svc = _service(repo=repo, cache=cache)
    svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    assert cache.get_active_version(FOUNDER, "chat") is None
    repo.rollback()
    # Had the key been cached, this write would use a key that no longer exists
    # and produce ciphertext nobody could ever decrypt.
    stored = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    repo.commit()
    assert cache.get_active_version(FOUNDER, "chat") == 1
    assert _service(repo=repo).decrypt(DataDomain.CHAT, FOUNDER, stored, **LOC) == SECRET


def test_cache_is_bounded_and_expires():
    now = [0.0]
    cache = DataKeyCache(ttl_seconds=10, max_entries=2, clock=lambda: now[0])
    for v in (1, 2, 3):
        cache.put(1, "chat", v, b"k" * 32)
    assert cache.get(1, "chat", 1) is None and cache.get(1, "chat", 3) is not None
    now[0] += 11
    assert cache.get(1, "chat", 3) is None
    assert "k" * 8 not in repr(cache)


# --- factory: configuration is explicit and fails closed --------------------------

@pytest.fixture
def crypto_settings(monkeypatch):
    factory.reset_for_tests()
    yield monkeypatch
    factory.reset_for_tests()


def test_unconfigured_provider_fails_closed(crypto_settings):
    crypto_settings.setattr(settings, "ALLY_KEY_PROVIDER", "")
    assert factory.is_configured() is False
    with pytest.raises(EncryptionUnavailableError):
        factory.get_crypto_service(db=None)


def test_unknown_provider_is_refused(crypto_settings):
    crypto_settings.setattr(settings, "ALLY_KEY_PROVIDER", "vault")
    assert factory.is_configured() is False


def test_local_provider_is_refused_in_production(crypto_settings):
    crypto_settings.setattr(settings, "ALLY_KEY_PROVIDER", "local")
    crypto_settings.setattr(settings, "ALLY_LOCAL_MASTER_KEY",
                            base64.urlsafe_b64encode(MASTER_A).decode())
    crypto_settings.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(EncryptionUnavailableError):
        factory.get_key_provider()


@pytest.mark.parametrize("value", ["", "too-short", base64.b64encode(b"x" * 16).decode()])
def test_local_provider_requires_a_real_32_byte_key(crypto_settings, value):
    crypto_settings.setattr(settings, "ALLY_KEY_PROVIDER", "local")
    crypto_settings.setattr(settings, "ALLY_LOCAL_MASTER_KEY", value)
    assert factory.is_configured() is False


def test_kms_provider_requires_its_key_ids(crypto_settings):
    crypto_settings.setattr(settings, "ALLY_KEY_PROVIDER", "kms")
    crypto_settings.setattr(settings, "ALLY_KMS_DATA_KEY_ARN", "")
    crypto_settings.setattr(settings, "ALLY_KMS_INTEGRATION_KEY_ARN", "")
    assert factory.is_configured() is False


def test_local_provider_configured_builds_a_working_service(crypto_settings):
    crypto_settings.setattr(settings, "ALLY_KEY_PROVIDER", "local")
    crypto_settings.setattr(settings, "ALLY_LOCAL_MASTER_KEY",
                            base64.urlsafe_b64encode(MASTER_A).decode())
    crypto_settings.setattr(settings, "ENVIRONMENT", "development")
    svc = factory.get_crypto_service(db=None, repository=InMemoryFounderDataKeyRepository())
    assert svc.decrypt(DataDomain.CHAT, FOUNDER,
                       svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC), **LOC) == SECRET
    assert MASTER_A.hex() not in repr(factory.get_key_provider())


# --- logs never carry sensitive values --------------------------------------------

def test_no_plaintext_ciphertext_or_key_material_in_logs(caplog):
    repo = InMemoryFounderDataKeyRepository()
    svc = _service(repo=repo)
    with caplog.at_level(logging.DEBUG):
        stored = svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
        svc.decrypt(DataDomain.CHAT, FOUNDER, stored, **LOC)
        svc.rotate_founder_key(DataDomain.CHAT, FOUNDER, actor="system:test", reason="r")
        token_hash = svc.token_hash("report_share", "share-token-secret-value")
        with pytest.raises(DecryptionError):
            svc.decrypt(DataDomain.CHAT, FOUNDER, _flip(stored, 3), **LOC)
        with pytest.raises(KeyUnwrapError):
            _service(MASTER_B, repo=repo).decrypt(DataDomain.CHAT, FOUNDER, stored, **LOC)
        svc.destroy_founder_keys(FOUNDER, actor="system:erasure", reason="r", confirm=True)

    wrapped = [r.wrapped_dek for r in repo._rows.values() if r.wrapped_dek]
    forbidden = [SECRET, stored, stored.split(".")[-1], "share-token-secret-value",
                 token_hash, MASTER_A.hex(), base64.b64encode(MASTER_A).decode()]
    forbidden += [base64.b64encode(w).decode() for w in wrapped] + [w.hex() for w in wrapped]
    formatter = JSONFormatter()
    assert caplog.records, "lifecycle events are expected to be logged"
    for record in caplog.records:
        rendered = formatter.format(record) + json.dumps(record.__dict__, default=str)
        for value in forbidden:
            assert value not in rendered, f"sensitive value leaked into log: {record.getMessage()}"


def test_a_destroyed_founder_gets_no_new_keys_in_any_domain(svc):
    svc.encrypt(DataDomain.CHAT, FOUNDER, SECRET, **LOC)
    svc.destroy_founder_keys(FOUNDER, actor="system:erasure", reason="r", confirm=True)
    with pytest.raises(KeyDestroyedError):
        svc.encrypt(DataDomain.MEMORY, FOUNDER, "never had a memory key", **LOC)
