"""POST /frontend-errors -- the sink for uncaught frontend errors.

Rate-limited per client IP (30/min) and sanitised before logging (D-62):
see sanitise_url and _clean below.

Public-tolerant on purpose: an error can happen before login (the landing
page, a broken auth handshake), and those are exactly the reports most worth
seeing, not the ones to 401 away. `optional_founder_id` resolves the caller's
identity when a valid token is present and returns None otherwise -- this
route never rejects a report for lacking one.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth.tokens import ACCESS, decode_token, identity_from_claims
from app.core.logger import logger, redact_text
from app.db.session import get_db, set_founder_rls_context
from app.middleware.rate_limit import ip_rate_limit
from app.repositories import founder_repository

router = APIRouter(prefix="/frontend-errors", tags=["frontend-errors"])

# auto_error=False: a missing/invalid token here is not a rejection, it just
# means the report is attributed to no one. A dedicated (not shared) instance
# so a change to the main auth bearer scheme's error behaviour can never
# accidentally start 401ing this endpoint.
_bearer = HTTPBearer(auto_error=False, description="Bearer token (optional)")


class FrontendErrorReport(BaseModel):
    # Every field is length-capped: this is a telemetry sink, not a general
    # upload endpoint, and a cap bounds both storage and what a single bad
    # actor (or a genuinely huge stack trace) can push through it.
    message: str = Field(..., max_length=2000)
    stack: str | None = Field(None, max_length=4000)
    component_stack: str | None = Field(None, max_length=4000)
    url: str = Field(..., max_length=500)
    user_agent: str | None = Field(None, max_length=300)
    # 'error_boundary' (a React render error -- a real bug)
    # 'chunk_load'     (a tab open across a deploy asked for a chunk the new
    #                   build no longer serves; not a bug, and the founder only
    #                   needs to reload -- see frontend utils/loadChunk.js)
    # 'window_error' | 'unhandled_rejection'
    #
    # Kept apart deliberately: a spike of 'chunk_load' means a deploy caught
    # people mid-flow, a spike of 'error_boundary' means we shipped something
    # broken. Reading them as one number hides both.
    source: str = Field("unknown", max_length=50)
    event_id: str | None = Field(None, max_length=100)


def optional_founder_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> int | None:
    if credentials is None:
        return None
    try:
        claims = decode_token(credentials.credentials, ACCESS)
        auth_user = identity_from_claims(claims)
        user_uuid = UUID(str(auth_user.id))
    except Exception:  # noqa: BLE001 -- any failure here means "unknown caller", not an error
        return None
    # The founder's own RLS context: as ally_app, without it the lookup sees no
    # rows and every report was attributed to nobody.
    set_founder_rls_context(db, str(user_uuid))
    founder = founder_repository.get_by_user_id(db, user_uuid)
    return founder.founder_id if founder else None


# A path segment that looks like a capability rather than a route word: share
# links (/r/<token>), signed ids, uuids. Long, and made only of token characters.
_TOKEN_SEGMENT = re.compile(r"^[A-Za-z0-9_-]{20,}$")

_MESSAGE_MAX = 500
_STACK_MAX = 2000


def sanitise_url(url: str) -> str:
    """Scheme, host and path only (D-62): the query string and fragment can
    carry OAuth codes, tokens and search text; capability-like path segments
    are replaced, because a share link's path IS its token (D-64)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "[unparseable]"
    path = "/".join("{token}" if _TOKEN_SEGMENT.match(seg) else seg
                    for seg in parts.path.split("/"))
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def _clean(text: str | None, limit: int) -> str | None:
    return redact_text(text)[:limit] if text else None


#: Browser notifications that arrive here as crashes but are not faults.
#:
#: ResizeObserver raises this when a resize callback changes a size again, so
#: the browser cannot deliver every notification within one animation frame; it
#: delivers the rest on the next frame. Nothing is lost and the founder sees
#: nothing, but it surfaces through window.onerror, so the catch-all listener
#: reports it like any crash. Measured: 308 events in 23 days from this one
#: message -- the noisiest issue in the project, escalated to High priority on
#: volume alone, with no fault behind any of it.
#:
#: THE FRONTEND ALREADY DROPS THESE (services/errorReporting.js). This is the
#: same list on the receiving side, and it earns its place because the two
#: deploy separately and browsers cache: every tab still running an older
#: bundle keeps sending these until it reloads, and without this the noise
#: continues for exactly as long as those tabs live.
#:
#: Short and exact rather than a broad pattern. Everything listed here is a
#: report we have chosen never to be alerted about, which is not a decision to
#: make generously. Both strings are the same condition; Chrome reworded it.
_BENIGN_BROWSER_NOISE = (
    "ResizeObserver loop completed with undelivered notifications",
    "ResizeObserver loop limit exceeded",
)


def _is_benign_browser_noise(message: str | None) -> bool:
    return any(known in (message or "") for known in _BENIGN_BROWSER_NOISE)


@router.post("", status_code=status.HTTP_202_ACCEPTED, summary="Report an uncaught frontend error",
             dependencies=[Depends(ip_rate_limit(key="frontend-errors", limit=30,
                                                 window_seconds=60))])
def report_frontend_error(
    payload: FrontendErrorReport,
    request: Request,
    founder_id: int | None = Depends(optional_founder_id),
) -> dict:
    # WARNING, not ERROR, for a known non-fault. The distinction is not
    # cosmetic: Sentry's logging integration turns ERROR into an event and
    # leaves WARNING as a breadcrumb, so this is the difference between an
    # alert and a line in the log. The report is still recorded in full --
    # nothing is discarded, and a genuine ResizeObserver storm is still
    # greppable in CloudWatch -- it simply stops paging anyone.
    log = logger.warning if _is_benign_browser_noise(payload.message) else logger.error
    log(
        "frontend error reported",
        extra={
            # D-62: no query strings, no tokens, bounded size, and no user
            # agent (device fingerprinting is not needed to fix a bug).
            "fe_source": payload.source[:50],
            "fe_message": _clean(payload.message, _MESSAGE_MAX),
            "fe_stack": _clean(payload.stack, _STACK_MAX),
            "fe_component_stack": _clean(payload.component_stack, _STACK_MAX),
            "fe_url": sanitise_url(payload.url),
            "fe_event_id": payload.event_id,
            "founder_id": founder_id,
            "request_id": getattr(request.state, "request_id", None),
        },
    )
    # 202: accepted for logging, not "processed" in any stronger sense -- this
    # is fire-and-forget telemetry, there is nothing here for the caller to
    # wait on or retry against.
    return {"received": True}
