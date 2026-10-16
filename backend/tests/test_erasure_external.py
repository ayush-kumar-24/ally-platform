"""External erasure steps (D-90 step 2): outcome classification, no network.

The rule under test: an outcome is either final (done, or can never succeed)
or raises so the erasure run aborts and is retried. Nothing a vendor returns is
logged or propagated except a status code / error type.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from app.core.config import settings
from app.privacy import erasure_external as ext
from app.services import supabase_admin


class _Resp:
    def __init__(self, code):
        self.status_code = code


@pytest.fixture
def supabase(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_PROVIDER", "supabase")
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://project.supabase.example")
    monkeypatch.setattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "service-role-test-key")


@pytest.mark.parametrize("code,outcome", [(200, "deleted"), (204, "deleted"), (404, "absent")])
def test_identity_delete_final_outcomes(supabase, monkeypatch, code, outcome):
    seen = {}

    def fake_delete(url, headers, timeout):
        seen["url"] = url
        return _Resp(code)

    monkeypatch.setattr(httpx, "delete", fake_delete)
    uid = uuid.uuid4()
    assert ext.DefaultErasureExternal().delete_identity(str(uid)) == outcome
    assert seen["url"].endswith(f"/auth/v1/admin/users/{uid}")


@pytest.mark.parametrize("code", [401, 403, 429, 500, 503])
def test_identity_delete_other_statuses_abort_the_run(supabase, monkeypatch, code):
    monkeypatch.setattr(httpx, "delete", lambda *a, **k: _Resp(code))
    with pytest.raises(ext.ExternalErasureError) as info:
        ext.DefaultErasureExternal().delete_identity(str(uuid.uuid4()))
    assert "service-role-test-key" not in str(info.value)


def test_identity_delete_transport_error_aborts(supabase, monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("connect failed to https://project.supabase.example")
    monkeypatch.setattr(httpx, "delete", boom)
    with pytest.raises(ext.ExternalErasureError, match="IdentityProviderError"):
        ext.DefaultErasureExternal().delete_identity(str(uuid.uuid4()))


def test_identity_delete_without_a_key_aborts_rather_than_skipping(supabase, monkeypatch):
    monkeypatch.setattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "")
    with pytest.raises(ext.ExternalErasureError):
        ext.DefaultErasureExternal().delete_identity(str(uuid.uuid4()))


def test_identity_delete_refuses_a_non_uuid(supabase):
    with pytest.raises(ValueError):
        supabase_admin.delete_auth_user("../../admin/users")


def test_identity_delete_not_applicable_for_other_providers(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_PROVIDER", "dev")
    assert ext.DefaultErasureExternal().delete_identity(str(uuid.uuid4())) == "not_applicable"


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _DB:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, *a, **k):
        return _Rows(self.rows)


@pytest.fixture
def plain_tokens(monkeypatch):
    from app.calendar_sync import crypto as cal_crypto
    monkeypatch.setattr(cal_crypto, "decrypt", lambda value, **k: value or None)


@pytest.mark.parametrize("code", [200, 400])
def test_calendar_revoke_final_outcomes(monkeypatch, plain_tokens, code):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _Resp(code))
    assert ext.DefaultErasureExternal().revoke_calendar(_DB([("refresh", "access")]), 7) == "revoked"


@pytest.mark.parametrize("code", [429, 500, 503])
def test_calendar_revoke_retryable_statuses_abort(monkeypatch, plain_tokens, code):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _Resp(code))
    with pytest.raises(ext.ExternalErasureError):
        ext.DefaultErasureExternal().revoke_calendar(_DB([("refresh", "access")]), 7)


def test_calendar_revoke_no_connection_is_absent():
    assert ext.DefaultErasureExternal().revoke_calendar(_DB([]), 7) == "absent"


def test_calendar_unreadable_token_is_unrevocable_not_retried(monkeypatch):
    from app.calendar_sync import crypto as cal_crypto
    from app.core.crypto.errors import KeyDestroyedError

    def destroyed(value, **k):
        raise KeyDestroyedError("gone")
    monkeypatch.setattr(cal_crypto, "decrypt", destroyed)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("must not call Google"))
    assert ext.DefaultErasureExternal().revoke_calendar(_DB([("r", "a")]), 7) == "unrevocable"


def test_calendar_key_provider_unavailable_is_retried(monkeypatch):
    from app.calendar_sync import crypto as cal_crypto
    from app.core.crypto.errors import EncryptionUnavailableError

    def unavailable(value, **k):
        raise EncryptionUnavailableError("kms down")
    monkeypatch.setattr(cal_crypto, "decrypt", unavailable)
    with pytest.raises(ext.ExternalErasureError):
        ext.DefaultErasureExternal().revoke_calendar(_DB([("r", "a")]), 7)
