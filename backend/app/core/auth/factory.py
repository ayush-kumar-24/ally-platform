from functools import lru_cache

from app.core.auth.base import AuthProvider
from app.core.auth.cognito_provider import CognitoAuthProvider
from app.core.auth.dev_provider import DevAuthProvider
from app.core.auth.supabase_provider import SupabaseAuthProvider
from app.core.config import DEV_AUTH_ENVIRONMENTS, settings


@lru_cache
def get_auth_provider() -> AuthProvider:
    """Build the provider named by AUTH_PROVIDER. Cached -- this runs once.

    Every failure here is a RuntimeError raised on first use, not a silent
    fallback: a misconfigured deployment should refuse to serve rather than
    quietly authenticate everyone.
    """
    provider = settings.AUTH_PROVIDER.strip().lower()

    if provider == "dev":
        # Fail closed (D-61): an allowlist of environments, not "anything but
        # production" -- a staging stack reachable from the internet must not
        # accept any bearer string as a founder.
        if settings.ENVIRONMENT not in DEV_AUTH_ENVIRONMENTS:
            raise RuntimeError(
                f"AUTH_PROVIDER='dev' is not allowed when ENVIRONMENT={settings.ENVIRONMENT}")
        return DevAuthProvider()

    if provider == "supabase":
        return SupabaseAuthProvider(
            settings.SUPABASE_JWT_SECRET,
            supabase_url=settings.SUPABASE_URL,
            issuer=settings.SUPABASE_JWT_ISSUER,
        )

    if provider == "cognito":
        return CognitoAuthProvider(
            region=settings.COGNITO_REGION,
            user_pool_id=settings.COGNITO_USER_POOL_ID,
            client_id=settings.COGNITO_CLIENT_ID,
        )

    raise RuntimeError(
        f"Unknown AUTH_PROVIDER {provider!r} "
        "(expected 'dev', 'supabase' or 'cognito')"
    )
