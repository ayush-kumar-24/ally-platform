"""AWS Marketplace SaaS registration and account linking.

THE PUBLIC CONTRACT vs THE ROUTES HERE

AWS Marketplace sends the buyer's browser to the listing's fulfillment URL as
an HTML form POST (application/x-www-form-urlencoded, field
`x-amzn-marketplace-token`). The fulfillment URL is

    POST https://app.goxlally.ai/aws-marketplace/register

which is the static SPA's host -- and a static page cannot read a form body.
frontend/vercel.json rewrites exactly that path to

    POST https://api.goxlally.ai/api/v1/aws-marketplace/register   (this router)

the same external rewrite every /api/* call already takes, method, body and
Set-Cookie included. Because the browser's URL stays on app.goxlally.ai, the
cookie set here lands host-only on app.goxlally.ai -- which is the host the
SPA's /api/v1/* calls go to, so it comes back on the link call without any
Domain attribute. POSTing to api.goxlally.ai directly would put the cookie on
the wrong host; the AWS listing must use the app.goxlally.ai URL.

THE FLOW

  POST /aws-marketplace/register   anonymous; resolves the token, records the
                                   licence, sets the handle cookie, 303 to the
                                   SPA's /aws-marketplace/link page.
  GET  /aws-marketplace/register   303 to the same page (a refresh or a
                                   bookmarked URL lands somewhere sensible).
  GET  /aws-marketplace/registration    state of the cookie's handle, no ids.
  POST /aws-marketplace/session    sign-in for a first-time buyer while
                                   direct-signup capacity is 0: /auth/session
                                   exactly, except that a verified PAID
                                   agreement may spend the licence's one
                                   capacity exemption. Off by default.
  POST /aws-marketplace/link       signed-in founder confirms; licence linked.
  DELETE /aws-marketplace/registration  forget the cookie ("start over").

The raw token never leaves the POST handler: not into a URL, a log line, a
cookie or a response. Linking grants no access -- see app/aws_marketplace/.
"""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, Depends, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_founder_record
from app.api.v1.auth.routes import issue_session
from app.aws_marketplace.client import MeteringClient, get_metering_client
from app.aws_marketplace.entitlement import EntitlementVerifier, get_entitlement_verifier
from app.aws_marketplace.errors import LinkConfirmationRequiredError
from app.aws_marketplace.service import MarketplaceRegistrationService, RegistrationRefused
from app.core.auth import AccountErasedError, AuthUser, get_upstream_identity
from app.core.config import settings
from app.core.logger import logger
from app.db.session import get_db
from app.lifecycle.erased_identities import is_erased as identity_is_erased
from app.middleware.rate_limit import ip_rate_limit
from app.models import Founder
from app.schemas.auth import SessionResponse

router = APIRouter(prefix="/aws-marketplace", tags=["aws-marketplace"])

#: The SPA page the browser lands on after registration. Deliberately NOT the
#: POST path: Vercel rewrites match every method, so /aws-marketplace/register
#: on the app host always reaches this API, never the SPA.
LINK_PAGE_PATH = "/aws-marketplace/link"
#: The cookie is only ever needed by this router.
COOKIE_PATH = "/api/v1/aws-marketplace"
TOKEN_FIELD = "x-amzn-marketplace-token"

# Module-level so tests can override them (see waitlist/public.py).
register_rate_limit = ip_rate_limit(key="aws-marketplace-register", limit=20, window_seconds=60)
registration_rate_limit = ip_rate_limit(key="aws-marketplace-registration", limit=60,
                                        window_seconds=60)
link_rate_limit = ip_rate_limit(key="aws-marketplace-link", limit=20, window_seconds=60)
# The same budget as /auth/session's own limiter, in a bucket of its own.
session_rate_limit = ip_rate_limit(key="aws-marketplace-session", limit=20, window_seconds=60)


def get_registration_service(
    db: Session = Depends(get_db),
    client: MeteringClient = Depends(get_metering_client),
) -> MarketplaceRegistrationService:
    return MarketplaceRegistrationService(
        db, client,
        product_code=settings.AWS_MARKETPLACE_PRODUCT_CODE,
        ttl=timedelta(minutes=max(1, settings.AWS_MARKETPLACE_REGISTRATION_TTL_MINUTES)),
    )


def get_system_db():
    """A database session of its own for the capacity-exemption claim.

    The claim runs under the system (admin) RLS context, which is sticky on a
    session. Keeping it off the session that /aws-marketplace/session hands to
    issue_session() means provisioning and token issuance run with exactly the
    context they have under /auth/session -- never an elevated one. A distinct
    callable, so FastAPI does not reuse the request's get_db session for it.
    """
    yield from get_db()


def get_exemption_service(
    db: Session = Depends(get_system_db),
    client: MeteringClient = Depends(get_metering_client),
) -> MarketplaceRegistrationService:
    return get_registration_service(db, client)


def link_page_url(outcome: str | None = None) -> str:
    """Where the browser goes after the POST.

    PUBLIC_APP_URL when set -- same setting, and same reasoning, as the
    calendar callback's return URL. When it is empty the Location is relative,
    which the browser resolves against the URL it POSTed to: app.goxlally.ai
    behind the rewrite, which is exactly right.
    """
    base = (settings.PUBLIC_APP_URL or "").strip().rstrip("/")
    query = f"?{urlencode({'outcome': outcome})}" if outcome else ""
    return f"{base}{LINK_PAGE_PATH}{query}"


def _set_handle_cookie(response: Response, handle: str, max_age: int) -> None:
    response.set_cookie(
        key=settings.AWS_MARKETPLACE_COOKIE_NAME,
        value=handle,
        max_age=max_age,
        path=COOKIE_PATH,
        secure=settings.AWS_MARKETPLACE_COOKIE_SECURE,
        httponly=True,
        # Lax, not Strict: the cookie must survive the 303 that follows a
        # cross-site POST from aws.amazon.com, and it is only ever read by a
        # same-site XHR after that. Not None: nothing cross-site may send it.
        samesite="lax",
    )


def _clear_handle_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.AWS_MARKETPLACE_COOKIE_NAME,
        path=COOKIE_PATH,
        secure=settings.AWS_MARKETPLACE_COOKIE_SECURE,
        httponly=True,
        samesite="lax",
    )


@router.post("/register", dependencies=[Depends(register_rate_limit)],
             summary="AWS Marketplace fulfillment POST (browser form)",
             response_class=RedirectResponse, status_code=status.HTTP_303_SEE_OTHER)
async def register(
    request: Request,
    service: MarketplaceRegistrationService = Depends(get_registration_service),
) -> RedirectResponse:
    """`async` only to read the form; the AWS call and the database writes run
    in the threadpool, as in webhooks/razorpay.py."""
    token: str | None = None
    try:
        form = await request.form()
        value = form.get(TOKEN_FIELD)
        token = value if isinstance(value, str) else None
    except Exception:  # noqa: BLE001 -- an unparseable body is just "no token"
        logger.info("aws marketplace: registration body could not be parsed")

    try:
        registration = await run_in_threadpool(service.register, token)
    except RegistrationRefused as exc:
        response = RedirectResponse(link_page_url(exc.outcome),
                                    status_code=status.HTTP_303_SEE_OTHER)
        _clear_handle_cookie(response)
        return response

    response = RedirectResponse(link_page_url(), status_code=status.HTTP_303_SEE_OTHER)
    max_age = max(1, settings.AWS_MARKETPLACE_REGISTRATION_TTL_MINUTES) * 60
    _set_handle_cookie(response, registration.handle, max_age)
    return response


@router.get("/register", include_in_schema=False)
def register_get() -> RedirectResponse:
    return RedirectResponse(link_page_url(), status_code=status.HTTP_303_SEE_OTHER)


class RegistrationStateOut(BaseModel):
    state: str


@router.get("/registration", response_model=RegistrationStateOut,
            dependencies=[Depends(registration_rate_limit)])
def registration_state(
    service: MarketplaceRegistrationService = Depends(get_registration_service),
    handle: str | None = Cookie(default=None, alias=settings.AWS_MARKETPLACE_COOKIE_NAME),
) -> RegistrationStateOut:
    return RegistrationStateOut(state=service.registration_state(handle))


@router.delete("/registration", status_code=status.HTTP_204_NO_CONTENT,
               dependencies=[Depends(registration_rate_limit)])
def forget_registration(response: Response) -> Response:
    _clear_handle_cookie(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


def _claim_exemption(identity: AuthUser, handle: str | None,
                     service: MarketplaceRegistrationService,
                     verifier: EntitlementVerifier) -> int | None:
    """The licence's customer_id if its one capacity exemption was claimed for
    this sign-in, else None. Every "no" -- including any error -- leaves the
    buyer exactly where /auth/session would: the ordinary capacity gate.

    Runs entirely on the service's own system session. The request session is
    not touched here, so it holds no open transaction while AWS is called.
    """
    if not settings.AWS_MARKETPLACE_CAPACITY_EXEMPTION or not handle:
        return None
    # An existing account never spends a licence's exemption -- and if we
    # cannot tell (None), we do not claim.
    if service.founder_exists(identity.id) is not False:
        return None
    candidate = service.exemption_candidate(handle)
    if candidate is None:
        return None
    try:
        verdict = verifier.verify(candidate.customer_aws_account_id, candidate.license_arn)
    except Exception as exc:  # noqa: BLE001 -- a verifier failure is a "no"
        logger.error("aws marketplace: entitlement verifier raised",
                     extra={"marketplace_customer_id": candidate.customer_id,
                            "error_type": type(exc).__name__})
        return None
    logger.info("aws marketplace: capacity exemption entitlement check",
                extra={"marketplace_customer_id": candidate.customer_id,
                       "verdict": verdict.reason})
    if not verdict.eligible:
        return None
    if not service.claim_capacity_exemption(handle, candidate.customer_id):
        return None
    return candidate.customer_id


def _settle_claim(service: MarketplaceRegistrationService, customer_id: int,
                  identity: AuthUser, *, provisioned: bool) -> None:
    """Keep or release a claimed exemption, decided by what the database holds
    -- not by what the session step reported.

    `provisioned` can be False although the founder row WAS committed:
    provisioning commits, then reads the row back, and a failure on that read
    is reported as "waitlisted" by ensure_founder_or_waitlist's catch-all. An
    exception after the commit (tokens, cookie) looks the same from here.
    Releasing then would hand the same licence's exemption to the next
    identity: two accounts from one licence. So the exemption is released only
    when the system session positively finds NO founder for this identity; a
    founder found, or an answer we could not get, keeps it spent. Failing that
    way costs at most a buyer meeting the ordinary capacity gate.
    """
    if provisioned:
        logger.info("aws marketplace: first-time buyer provisioned past capacity",
                    extra={"marketplace_customer_id": customer_id})
        return
    if service.founder_exists(identity.id) is False:
        service.release_capacity_exemption(customer_id)
        return
    logger.warning("aws marketplace: capacity exemption kept spent -- a founder exists for "
                   "this identity, or that could not be ruled out",
                   extra={"marketplace_customer_id": customer_id})


@router.post("/session", response_model=SessionResponse,
             dependencies=[Depends(session_rate_limit)])
def marketplace_session(
    request: Request,
    response: Response,
    identity: AuthUser = Depends(get_upstream_identity),
    db: Session = Depends(get_db),
    service: MarketplaceRegistrationService = Depends(get_exemption_service),
    verifier: EntitlementVerifier = Depends(get_entitlement_verifier),
    handle: str | None = Cookie(default=None, alias=settings.AWS_MARKETPLACE_COOKIE_NAME),
) -> SessionResponse:
    """POST /auth/session for a buyer arriving from AWS Marketplace.

    Same upstream-token verification (get_upstream_identity), same erased-
    account refusal, same provisioning, same tokens and refresh cookie -- it
    calls the same issue_session(). It differs in exactly one case: a first-
    time identity, the integration's exemption switched on, a valid unused
    registration handle in the cookie, and AWS confirming an ACTIVE, PAID,
    PROVISIONED agreement for that licence (app/aws_marketplace/
    entitlement.py). Then, and only after atomically spending the licence's
    one exemption, the direct-signup capacity gate is skipped.

    The founder created that way is an ordinary Free founder -- the same plan
    and signup credits as any direct sign-up. Nothing is linked: the explicit
    POST /link confirmation is still required.
    """
    # Before any claim, so an erased identity can never spend an exemption.
    if identity_is_erased(db, identity.id):
        raise AccountErasedError()
    # That read opened a transaction on the request session. End it now: the
    # exemption check below may wait seconds on AWS, and the request session
    # must not hold its pooled connection idle-in-transaction meanwhile.
    # Read-only, so nothing is lost; issue_session() begins afresh.
    db.rollback()

    claimed = _claim_exemption(identity, handle, service, verifier)
    try:
        result = issue_session(request, response, identity, db,
                               capacity_exempt=claimed is not None)
    except Exception:
        if claimed is not None:
            _settle_claim(service, claimed, identity, provisioned=False)
        raise
    if claimed is not None:
        _settle_claim(service, claimed, identity, provisioned=result.provisioned)
    return result


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: bool = False


class LinkOut(BaseModel):
    status: str
    newly_linked: bool
    aws_account_hint: str
    subscription_status: str


@router.post("/link", response_model=LinkOut, dependencies=[Depends(link_rate_limit)])
def link(
    body: LinkIn,
    response: Response,
    founder: Founder = Depends(get_founder_record),
    service: MarketplaceRegistrationService = Depends(get_registration_service),
    handle: str | None = Cookie(default=None, alias=settings.AWS_MARKETPLACE_COOKIE_NAME),
) -> LinkOut:
    """The founder's explicit confirmation. Authenticated by the ordinary Ally
    session (bearer token), so the signed-in account -- never an email match --
    decides who the licence belongs to."""
    if not body.confirm:
        raise LinkConfirmationRequiredError()
    result = service.link(founder.founder_id, handle)
    _clear_handle_cookie(response)
    return LinkOut(status="linked", newly_linked=result.newly_linked,
                   aws_account_hint=result.aws_account_hint,
                   subscription_status=result.subscription_status)

