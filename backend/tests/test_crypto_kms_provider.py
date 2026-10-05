"""KMSKeyProvider against a stubbed boto3 KMS client.

No AWS call is made. The stub behaves like KMS where it matters: Decrypt only
succeeds with the exact key id and encryption context the data key was wrapped
under. Whether the REAL production CMKs, key policies and IAM grants are set up
correctly cannot be tested from the repository -- that is [UNKNOWN] and tracked
in docs/security/DAY1_SECURITY_DECISIONS.md section J.
"""

from __future__ import annotations

import base64
import logging
import os

import pytest

from app.core.crypto.cache import DataKeyCache
from app.core.crypto.domains import MASTER_DATA, MASTER_INTEGRATION, DataDomain
from app.core.crypto.errors import EncryptionUnavailableError, KeyUnwrapError
from app.core.crypto.providers import KMSKeyProvider, parse_wrapped_index_keys
from app.core.crypto.repository import InMemoryFounderDataKeyRepository
from app.core.crypto.service import CryptoService

DATA_ARN = "arn:aws:kms:ap-south-1:000000000000:key/data-test"
INTEGRATION_ARN = "arn:aws:kms:ap-south-1:000000000000:key/integration-test"
INDEX_ARN = "arn:aws:kms:ap-south-1:000000000000:key/index-test"


class _ClientError(Exception):
    def __init__(self, code, message="request echo: SECRET-REQUEST-DATA"):
        super().__init__(message)
        self.response = {"Error": {"Code": code, "Message": message}}


class FakeKMS:
    """Wraps by remembering (key id, context) per blob. Decrypt with any other
    key id or context is refused, as real KMS refuses it."""

    def __init__(self):
        self._blobs: dict[bytes, tuple[str, dict, bytes]] = {}
        self.calls: list[tuple[str, dict]] = []
        self.fail_with: str | None = None

    def _maybe_fail(self):
        if self.fail_with:
            raise _ClientError(self.fail_with)

    def generate_data_key(self, *, KeyId, KeySpec, EncryptionContext):
        self.calls.append(("GenerateDataKey", {"KeyId": KeyId, "EncryptionContext": EncryptionContext}))
        self._maybe_fail()
        assert KeySpec == "AES_256"
        plaintext, blob = os.urandom(32), os.urandom(48)
        self._blobs[blob] = (KeyId, dict(EncryptionContext), plaintext)
        return {"Plaintext": plaintext, "CiphertextBlob": blob, "KeyId": KeyId}

    def decrypt(self, *, CiphertextBlob, EncryptionContext, KeyId):
        self.calls.append(("Decrypt", {"KeyId": KeyId, "EncryptionContext": EncryptionContext}))
        self._maybe_fail()
        stored = self._blobs.get(bytes(CiphertextBlob))
        if stored is None or stored[0] != KeyId:
            raise _ClientError("IncorrectKeyException")
        if stored[1] != dict(EncryptionContext):
            raise _ClientError("InvalidCiphertextException")
        return {"Plaintext": stored[2], "KeyId": KeyId}

    def wrap_index_secret(self, version: int, env: str) -> str:
        secret = os.urandom(32)
        blob = os.urandom(48)
        self._blobs[blob] = (INDEX_ARN, {"app": "ally", "env": env, "purpose": "blind-index",
                                         "version": str(version)}, secret)
        return f"{version}:{base64.b64encode(blob).decode()}"


def _provider(kms, wrapped_index="", env="production"):
    return KMSKeyProvider(env=env, master_key_ids={MASTER_DATA: DATA_ARN,
                                                  MASTER_INTEGRATION: INTEGRATION_ARN},
                          index_key_id=INDEX_ARN, wrapped_index_keys=wrapped_index, client=kms)


def _service(kms, env="production", repo=None, wrapped_index=""):
    return CryptoService(provider=_provider(kms, wrapped_index, env),
                         repository=repo or InMemoryFounderDataKeyRepository(),
                         cache=DataKeyCache(), env=env)


LOC = {"table": "messages", "column": "content"}


def test_round_trip_through_kms_envelope_encryption():
    kms = FakeKMS()
    svc = _service(kms)
    stored = svc.encrypt(DataDomain.CHAT, 7, "founder text", **LOC)
    assert svc.decrypt(DataDomain.CHAT, 7, stored, **LOC) == "founder text"


def test_data_keys_use_the_right_cmk_and_a_bound_encryption_context():
    kms = FakeKMS()
    svc = _service(kms)
    svc.encrypt(DataDomain.CHAT, 7, "x", **LOC)
    svc.encrypt(DataDomain.INTEGRATION, 7, "y", table="calendar_connections",
                column="access_token_encrypted")
    gen = [c for c in kms.calls if c[0] == "GenerateDataKey"]
    assert gen[0][1] == {"KeyId": DATA_ARN, "EncryptionContext": {
        "app": "ally", "env": "production", "domain": "chat", "founder_id": "7", "key_version": "1"}}
    assert gen[1][1]["KeyId"] == INTEGRATION_ARN
    assert gen[1][1]["EncryptionContext"]["domain"] == "integration"


def test_kms_is_called_once_per_key_then_cached():
    kms = FakeKMS()
    svc = _service(kms)
    stored = svc.encrypt(DataDomain.CHAT, 7, "x", **LOC)
    for _ in range(20):
        svc.decrypt(DataDomain.CHAT, 7, stored, **LOC)
        svc.encrypt(DataDomain.CHAT, 7, "x", **LOC)
    assert [c[0] for c in kms.calls] == ["GenerateDataKey"]


def test_a_cold_process_unwraps_through_kms_with_the_pinned_key():
    kms, repo = FakeKMS(), InMemoryFounderDataKeyRepository()
    stored = _service(kms, repo=repo).encrypt(DataDomain.CHAT, 7, "x", **LOC)
    kms.calls.clear()
    assert _service(kms, repo=repo).decrypt(DataDomain.CHAT, 7, stored, **LOC) == "x"
    assert kms.calls == [("Decrypt", {"KeyId": DATA_ARN, "EncryptionContext": {
        "app": "ally", "env": "production", "domain": "chat", "founder_id": "7",
        "key_version": "1"}})]


def test_kms_refusal_is_a_key_unwrap_error_without_the_aws_message():
    kms, repo = FakeKMS(), InMemoryFounderDataKeyRepository()
    stored = _service(kms, repo=repo).encrypt(DataDomain.CHAT, 7, "x", **LOC)
    kms.fail_with = "AccessDeniedException"
    with pytest.raises(KeyUnwrapError) as err:
        _service(kms, repo=repo).decrypt(DataDomain.CHAT, 7, stored, **LOC)
    assert "AccessDeniedException" in str(err.value)
    assert "SECRET-REQUEST-DATA" not in str(err.value)


def test_kms_outage_is_encryption_unavailable_and_fails_closed():
    kms = FakeKMS()
    kms.fail_with = "KMSInternalException"
    with pytest.raises(EncryptionUnavailableError) as err:
        _service(kms).encrypt(DataDomain.CHAT, 7, "x", **LOC)
    assert "SECRET-REQUEST-DATA" not in str(err.value)


def test_a_wrapped_key_from_another_environment_is_refused():
    kms, repo = FakeKMS(), InMemoryFounderDataKeyRepository()
    stored = _service(kms, env="staging", repo=repo).encrypt(DataDomain.CHAT, 7, "x", **LOC)
    with pytest.raises(KeyUnwrapError):
        _service(kms, env="production", repo=repo).decrypt(DataDomain.CHAT, 7, stored, **LOC)


def test_missing_cmk_configuration_is_refused():
    with pytest.raises(EncryptionUnavailableError):
        KMSKeyProvider(env="production", master_key_ids={MASTER_DATA: DATA_ARN,
                                                         MASTER_INTEGRATION: ""},
                       client=FakeKMS())


def test_index_keys_unwrap_once_and_hash_deterministically():
    kms = FakeKMS()
    wrapped = ",".join([kms.wrap_index_secret(1, "production"),
                        kms.wrap_index_secret(2, "production")])
    svc = _service(kms, wrapped_index=wrapped)
    h1 = svc.token_hash("report_share", "tok")
    h2 = svc.token_hash("report_share", "tok")
    assert h1 == h2 and h1.startswith("h1.2.")
    assert len([c for c in kms.calls if c[0] == "Decrypt"]) == 2  # once per version, then cached


def test_hashing_without_index_keys_fails_closed():
    with pytest.raises(EncryptionUnavailableError):
        _service(FakeKMS()).token_hash("report_share", "tok")


@pytest.mark.parametrize("value", ["1", "x:AAAA", "0:AAAA", "1:not base64!!"])
def test_malformed_wrapped_index_configuration_is_refused(value):
    with pytest.raises(EncryptionUnavailableError):
        parse_wrapped_index_keys(value)


def test_provider_never_logs_or_reprs_key_material(caplog):
    kms = FakeKMS()
    with caplog.at_level(logging.DEBUG):
        svc = _service(kms)
        stored = svc.encrypt(DataDomain.CHAT, 7, "founder text", **LOC)
        svc.decrypt(DataDomain.CHAT, 7, stored, **LOC)
    secrets = [p for (_, _, p) in kms._blobs.values()]
    rendered = " ".join(r.getMessage() + repr(r.__dict__) for r in caplog.records)
    rendered += repr(_provider(kms))
    for key in secrets:
        assert key.hex() not in rendered and base64.b64encode(key).decode() not in rendered
    assert "founder text" not in rendered
