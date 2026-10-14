"""Auth fails closed (DAY1_SECURITY_DECISIONS.md D-61).

  * An unknown ENVIRONMENT is refused when settings load (at boot), not
    treated as "not production".
  * The dev provider runs only in local / development / test.
  * A Supabase login token must carry this project's issuer.
  * Our own session tokens carry iss/aud; one that carries the wrong ones is
    refused, and one with none is refused once JWT_REQUIRE_ISS_AUD is on.
"""

from __future__ import annotations

import time
import uuid

import pytest
from jose import jwt
from pydantic import ValidationError

from app.core.auth import (
    AuthError,
    AuthUser,
    create_access_token,
    decode_token,
    factory,
)
from app.core.auth.supabase_provider import SupabaseAuthProvider
from app.core.config import Settings, settings

SECRET = "test-jwt-secret"
URL = "https://project-ref.supabase.example"


@pytest.mark.parametrize("value", ["prod", "dev", "Production-2", "", "qa"])
def test_an_unknown_environment_is_refused_at_boot(value, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", value)
    with pytest.raises(ValidationError, match="ENVIRONMENT must be one of"):
        Settings()


def test_environment_is_normalised(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", " Production ")
    assert Settings().ENVIRONMENT == "production"


@pytest.mark.parametrize("env", ["staging", "production"])
def test_the_dev_provider_is_refused_outside_local_environments(env, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_PROVIDER", "dev")
    monkeypatch.setattr(settings, "ENVIRONMENT", env)
    factory.get_auth_provider.cache_clear()
    try:
        with pytest.raises(RuntimeError, match=f"not allowed when ENVIRONMENT={env}"):
            factory.get_auth_provider()
    finally:
        factory.get_auth_provider.cache_clear()


@pytest.mark.parametrize("env", ["local", "development", "test"])
def test_the_dev_provider_runs_in_local_environments(env, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_PROVIDER", "dev")
    monkeypatch.setattr(settings, "ENVIRONMENT", env)
    factory.get_auth_provider.cache_clear()
    try:
        assert factory.get_auth_provider().name == "dev"
    finally:
        factory.get_auth_provider.cache_clear()


def _supabase_token(**overrides) -> str:
    claims = {"sub": str(uuid.uuid4()), "email": "f@example.test", "aud": "authenticated",
              "exp": int(time.time()) + 600, "iss": f"{URL}/auth/v1", **overrides}
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, SECRET, algorithm="HS256")


def test_a_supabase_token_from_this_project_is_accepted():
    provider = SupabaseAuthProvider(SECRET, supabase_url=URL)
    assert provider.verify_token(_supabase_token()).email == "f@example.test"


@pytest.mark.parametrize("iss", ["https://other-project.supabase.co/auth/v1", None])
def test_a_supabase_token_from_elsewhere_or_without_issuer_is_refused(iss):
    provider = SupabaseAuthProvider(SECRET, supabase_url=URL)
    with pytest.raises(AuthError):
        provider.verify_token(_supabase_token(iss=iss))


def test_an_explicit_issuer_overrides_the_derived_one():
    provider = SupabaseAuthProvider(SECRET, supabase_url=URL, issuer="https://auth.custom.example/auth/v1")
    with pytest.raises(AuthError):
        provider.verify_token(_supabase_token())
    assert provider.verify_token(_supabase_token(iss="https://auth.custom.example/auth/v1"))


def test_session_tokens_carry_and_require_issuer_and_audience(monkeypatch):
    token, claims = create_access_token(AuthUser(id="u-1", email=None, provider="dev"))
    assert (claims["iss"], claims["aud"]) == (settings.JWT_ISSUER, settings.JWT_AUDIENCE)
    assert decode_token(token, "access")["sub"] == "u-1"

    forged = jwt.encode({**claims, "aud": "some-other-service"}, settings.SECRET_KEY,
                        algorithm=settings.JWT_ALGORITHM)
    with pytest.raises(AuthError):
        decode_token(forged, "access")


def test_legacy_session_tokens_work_until_issuer_and_audience_are_required(monkeypatch):
    now = int(time.time())
    legacy = jwt.encode({"sub": "u-2", "type": "access", "iat": now, "exp": now + 600,
                         "jti": "x"}, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    assert decode_token(legacy, "access")["sub"] == "u-2"
    monkeypatch.setattr(settings, "JWT_REQUIRE_ISS_AUD", True)
    with pytest.raises(AuthError):
        decode_token(legacy, "access")
