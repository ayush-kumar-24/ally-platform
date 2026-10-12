from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.auth.base import (
    AccountDeletionPendingError,
    AccountErasedError,
    AccountSuspendedError,
    AuthError,
    AuthUser,
)
from app.core.auth.dev_provider import DEV_FOUNDER_EMAIL, DEV_FOUNDER_ID
from app.core.auth.factory import get_auth_provider
from app.core.auth.tokens import ACCESS, decode_token, identity_from_claims
from app.core.logger import logger
from app.db.session import get_db, set_founder_rls_context

# auto_error=False so a missing header reaches our code, which decides what to do.
_bearer = HTTPBearer(auto_error=False, description="Bearer token")

_SUSPENDED_STATUSES = {"suspended", "banned"}

# Account states (D-91). Only ACTIVE is unrestricted.
STATE_ACTIVE = "active"
STATE_SUSPENDED = "suspended"
STATE_ERASED = "erased"
STATE_DELETION_PENDING = "deletion_pending"

# What a founder inside the deletion grace window may still reach: signing in
# and out, and the privacy routes -- status (DeletionPendingGate), export (a
# copy of their data before they go), and cancel. Matched against the full
# request path, which routing has already matched to a route: Starlette does
# not normalise `..` or `//`, so a path under these prefixes can only have been
# served by a route under them. (scope["route"].path is router-relative here,
# e.g. "/privacy/status", so it is not used.)
_DELETION_PENDING_ROUTE_PREFIXES = ("/api/v1/auth/", "/api/v1/privacy/")

# How often a founder's last-seen stamp actually writes. A busy chat session
# alone can fire dozens of requests a minute, and none of the three dashboard
# windows this feeds (Live now / Today / 7 days -- see app/admin/insights.py)
# need finer than a minute.
_LAST_ACTIVE_THROTTLE = timedelta(seconds=60)


def _token(credentials: HTTPAuthorizationCredentials | None) -> str | None:
    return credentials.credentials if credentials else None


def _bind_founder_rls(db: Session, user_id: str) -> None:
    """Scope this session to the founder's own row BEFORE touching `founders`.

    Production connects as `ally_app`, for which row-level security is on:
    with no founder context set, `founders` is simply empty to it -- no error,
    zero rows. These checks run in `get_current_founder`, which is resolved
    before `get_founder_record` binds the context, so without this the UPDATE
    in `record_last_active` matched nothing (the dashboard's Live now / Active
    cards stayed at 0) and `is_account_active` found no row and failed open
    (a suspended or banned founder was never actually refused).

    The id comes from a verified token, so this grants nothing the founder
    does not already own -- it is the same binding get_founder_record makes a
    moment later. Best-effort: a non-uuid subject (dev tokens) or a session
    that cannot take it is left as it was.
    """
    try:
        founder_uuid = str(UUID(str(user_id)))
    except (ValueError, TypeError, AttributeError):
        return
    try:
        set_founder_rls_context(db, founder_uuid)
    except Exception:
        logger.warning("Could not bind founder RLS context", extra={"founder_id": user_id})


def account_state(db: Session, user_id: str) -> str:
    """The founder's access state for this token subject.

    `suspended` for a `suspended`/`banned` row; `erased` for a row already
    stamped erased or -- after erasure has replaced founders.user_id -- for a
    subject tombstoned in erased_identities; `deletion_pending` inside the
    grace window; `active` otherwise.

    Fails OPEN (`active`), deliberately and only for "we could not check" -- a
    `founders` row that does not exist yet (no founder ever provisioned for
    this token), a column or table missing on a database a migration has not
    reached yet, or a transient DB error. None of those mean "this account is
    fine"; they mean this check has no answer, and refusing every authenticated
    request in the app because of that would be a much louder failure than the
    check silently sitting out one request. A real state, once the query
    succeeds, always wins.
    """
    _bind_founder_rls(db, user_id)
    try:
        row = db.execute(
            text("SELECT status, deletion_requested_at, deletion_executed_at "
                 "FROM founders WHERE user_id = :uid"),
            {"uid": user_id},
        ).mappings().first()
    except Exception:
        db.rollback()
        logger.warning("Could not check account status; failing open",
                       extra={"founder_id": user_id})
        return STATE_ACTIVE
    if row is None:
        from app.lifecycle import erased_identities
        try:
            return STATE_ERASED if erased_identities.is_erased(db, user_id) else STATE_ACTIVE
        except Exception:
            db.rollback()
            logger.warning("Could not check erased identities; failing open",
                           extra={"founder_id": user_id})
            return STATE_ACTIVE
    if row["deletion_executed_at"] is not None:
        return STATE_ERASED
    if row["status"] in _SUSPENDED_STATUSES:
        return STATE_SUSPENDED
    if row["deletion_requested_at"] is not None:
        return STATE_DELETION_PENDING
    return STATE_ACTIVE


def identity_is_erased(db: Session, subject: str | None) -> bool:
    """Whether an upstream identity belongs to an erased account. Checked by
    /auth/session BEFORE provisioning, so a token minted before the IdP user was
    deleted cannot re-create a founder row for it. Fails open like
    `account_state`."""
    from app.lifecycle import erased_identities
    try:
        return erased_identities.is_erased(db, subject)
    except Exception:
        db.rollback()
        logger.warning("Could not check erased identities; failing open")
        return False


def is_account_active(db: Session, user_id: str) -> bool:
    """False when the account is suspended, banned or erased.

    This is the Admin Panel proposal's Gap #1 fix: suspending a founder wrote
    `founders.status` but nothing ever read it back, so the founder's existing
    token kept working until it naturally expired -- suspend was not actually
    revoke. Since Day 4 an erased account is refused the same way (D-91).

    A founder in the deletion grace window IS active here: they must be able
    to sign in and refresh to reach the cancel screen. What they may call once
    signed in is decided by `require_account_access`.
    """
    return account_state(db, user_id) not in (STATE_SUSPENDED, STATE_ERASED)


def require_account_access(db: Session, user_id: str, request: Request | None = None) -> None:
    """Raise unless this subject may use the route being served (D-91)."""
    state = account_state(db, user_id)
    if state == STATE_ERASED:
        raise AccountErasedError()
    if state == STATE_SUSPENDED:
        raise AccountSuspendedError()
    if state == STATE_DELETION_PENDING:
        path = request.scope.get("path", "") if request is not None else ""
        if not path.startswith(_DELETION_PENDING_ROUTE_PREFIXES):
            raise AccountDeletionPendingError()


def record_last_active(db: Session, user_id: str, *, now: datetime | None = None) -> None:
    """Admin Panel proposal Gap #2 ("no live-user view"): `founders.last_active_at`
    has existed since the same migration that added `status`, but nothing has
    ever written it -- the dashboard's "Active today" card has always read 0,
    however many founders were actually on the platform (see
    `app/admin/insights.py`'s `active_today` metric, which reads this exact
    column). This is the write it was always missing.

    Throttled, not unconditional: the WHERE clause below matches zero rows --
    and writes nothing -- for a founder already stamped within
    `_LAST_ACTIVE_THROTTLE`, so the throttle costs no extra read.

    Best-effort like `is_account_active`: a write that only measures activity
    must never fail the request it is measuring, so errors are swallowed
    (after rolling back, so a failed write doesn't poison the session for
    whatever the route handler does with `db` next).
    """
    at = now or datetime.now(timezone.utc)
    _bind_founder_rls(db, user_id)
    try:
        db.execute(
            text(
                "UPDATE founders SET last_active_at = :at "
                "WHERE user_id = :uid "
                "  AND (last_active_at IS NULL OR last_active_at < :threshold)"
            ),
            {"at": at, "uid": user_id, "threshold": at - _LAST_ACTIVE_THROTTLE},
        )
        db.commit()
    except Exception:
        db.rollback()
        logger.warning("Could not record last-active timestamp",
                       extra={"founder_id": user_id})


def get_upstream_identity(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> AuthUser:
    """Verify the identity-provider token. Used ONLY at /auth/session.

    `def`, NOT `async def`. verify_token() makes a blocking HTTP call to the
    identity provider; on the event loop that would stall every other request in
    the process for the duration. FastAPI runs a plain `def` dependency in a
    threadpool, where blocking is harmless.

    This is the token the frontend receives from Supabase after an OTP or
    password login (or, on AWS later, from Cognito). It proves who the user is exactly
    once; after that the backend issues its own session tokens and this is not
    used again until the next login.
    """
    return get_auth_provider().verify_token(_token(credentials))


def get_current_founder(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> AuthUser:
    """Verify OUR session access token. Used on every protected route.

    `def`, NOT `async def`, AND THIS IS THE IMPORTANT ONE. This dependency runs
    on every authenticated request and makes two blocking database calls below
    (is_account_active, record_last_active). Declared `async def`, those ran
    directly on the event loop -- so every request froze the whole process
    twice, and requests could not overlap at all.

    That is what produced the production symptom on 2026-09-07: a page firing
    fifteen XHRs got ONE answer quickly and the rest were cancelled by the
    browser at its 20s timeout, because they had been queued behind each other
    the entire time. It is invisible with one tester and crippling with real
    traffic.

    As a plain `def`, FastAPI runs this in a threadpool and requests overlap
    properly. Nothing else about it changes.

    Dev convenience: when AUTH_PROVIDER=dev and no token is sent, this resolves
    to the fixed dev founder so you can hit endpoints from /docs without logging
    in. To act as a specific founder in dev, call /auth/session with that id as
    the bearer token to mint real session tokens, then use those.

    That shortcut is gated on `get_auth_provider()` rather than on the setting
    alone. The factory is what refuses to build a dev provider under
    ENVIRONMENT=production; reading `settings.AUTH_PROVIDER` directly skipped
    that check, so a deployment with AUTH_PROVIDER=dev left behind would have
    authenticated every unauthenticated request on every protected route as the
    dev founder while /auth/session correctly refused to start a session.

    Also checks the founder may use this route -- not suspended, banned or
    erased, and not inside the deletion grace window unless the route is a
    privacy or auth route (see `require_account_access`, D-91) -- and records
    this as their last-seen activity -- see `record_last_active`.
    Both deliberately after the dev shortcut, not before it: the dev founder
    is a fixture, not a real row, and there is nothing to suspend or track
    activity against.
    """
    token = _token(credentials)

    if not token and get_auth_provider().name == "dev":
        founder = AuthUser(id=DEV_FOUNDER_ID, email=DEV_FOUNDER_EMAIL, provider="dev")
        request.state.founder_id = founder.id
        return founder

    claims = decode_token(token, ACCESS)
    founder = identity_from_claims(claims)

    require_account_access(db, founder.id, request)
    record_last_active(db, founder.id)

    # Picked up by the JSON logger's founder_id field.
    request.state.founder_id = founder.id
    return founder
