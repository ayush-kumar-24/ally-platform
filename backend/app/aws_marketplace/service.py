"""Registration and account linking for AWS Marketplace buyers.

Two steps, two different actors, and the boundary between them is the point:

1. register()  -- an anonymous browser POST from AWS Marketplace. The token is
   resolved server-side straight away (AWS: "redeem this token as soon as it is
   submitted"), the product code is checked against ours, the buyer's licence is
   recorded, and a short-lived single-use handle is minted for the browser's
   cookie. No Ally account is touched and no access is granted.

2. link()      -- a signed-in founder, through the normal Ally session, presents
   that handle and explicitly confirms. Only then is the licence attached to
   their founder row. Email plays no part: whoever holds the handle AND is
   signed in decides, and a licence already owned by someone else is refused,
   never moved.

Both run under the admin RLS context. Neither actor can see the rows any other
way: the registration has no founder at all, and the licence being claimed has
no founder yet (it is founder_id IS NULL until this transaction sets it). The
scope is narrow -- one handle row found by the hash of a 256-bit secret, and the
one customer row it points at -- which is what makes the handle the capability
rather than the RLS context.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.aws_marketplace import client as mp_client
from app.aws_marketplace.client import MeteringClient, ResolveCustomerError
from app.aws_marketplace.errors import (
    MarketplaceAccountAlreadyLinkedError,
    RegistrationExpiredError,
    RegistrationNotFoundError,
)
from app.aws_marketplace.models import AwsMarketplaceCustomer, AwsMarketplaceRegistrationHandle
from app.core.logger import error_fields, logger
from app.db.session import set_admin_rls_context
from app.models import Founder

# Outcomes of register(), carried to the frontend as ?outcome=<value> on the
# redirect. Deliberately coarse: the page needs to know what the buyer can do
# about it, nothing about why AWS said what it said.
OUTCOME_INVALID = "invalid"          # missing, malformed or rejected token
OUTCOME_EXPIRED = "expired"          # AWS says the token has expired
OUTCOME_UNSUPPORTED = "unsupported"  # resolved, but for a product that is not ours
OUTCOME_UNAVAILABLE = "unavailable"  # not configured, AWS or database failure
OUTCOMES = frozenset({OUTCOME_INVALID, OUTCOME_EXPIRED, OUTCOME_UNSUPPORTED,
                      OUTCOME_UNAVAILABLE})

# What GET /registration reports about the cookie's handle.
STATE_NONE = "none"
STATE_PENDING = "pending"
STATE_EXPIRED = "expired"
STATE_USED = "used"

# Linking records ownership only. Until lifecycle events and entitlement sync
# exist (see backend/docs/AWS_MARKETPLACE.md) there is no verified subscription
# state to report, and the honest answer is that it is not verified yet.
SUBSCRIPTION_PENDING_VERIFICATION = "pending_verification"

# AWS does not publish the token format. Refuse what is obviously not one --
# empty, whitespace, control characters, absurd length -- and let AWS judge
# the rest.
_TOKEN_RE = re.compile(r"^[\x21-\x7e]{1,4096}$")

# Expired handles are useless; keep them a day for debugging, then sweep them
# on the next registration rather than adding a job for it.
_HANDLE_SWEEP_AFTER = timedelta(days=1)


class RegistrationRefused(Exception):
    """register() could not produce a handle. `outcome` is one of OUTCOMES."""

    def __init__(self, outcome: str):
        super().__init__(outcome)
        self.outcome = outcome


@dataclass(frozen=True)
class Registration:
    handle: str
    expires_at: datetime


@dataclass(frozen=True)
class ExemptionCandidate:
    customer_id: int
    customer_aws_account_id: str
    license_arn: str


@dataclass(frozen=True)
class LinkResult:
    newly_linked: bool
    aws_account_hint: str
    subscription_status: str = SUBSCRIPTION_PENDING_VERIFICATION


def hash_handle(handle: str) -> str:
    return hashlib.sha256(handle.encode("utf-8")).hexdigest()


def account_hint(customer_aws_account_id: str) -> str:
    """Enough for a founder to recognise which AWS account they are linking."""
    return f"••••{customer_aws_account_id[-4:]}" if customer_aws_account_id else ""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MarketplaceRegistrationService:
    def __init__(self, db: Session, client: MeteringClient, *, product_code: str,
                 ttl: timedelta, now: Callable[[], datetime] = _utcnow):
        self._db = db
        self._client = client
        self._product_code = (product_code or "").strip()
        self._ttl = ttl
        self._now = now

    # -- step 1 -------------------------------------------------------------

    def register(self, registration_token: str | None) -> Registration:
        # The request's own shape first, configuration second: a POST with no
        # usable token is "invalid" whatever our config says, which is also
        # what lets a deployment with the product code unset still prove the
        # form body arrives (docs/AWS_MARKETPLACE.md, preview runbook).
        token = registration_token or ""
        if not _TOKEN_RE.match(token):
            logger.info("aws marketplace: registration without a usable token",
                        extra={"token_present": bool(token)})
            raise RegistrationRefused(OUTCOME_INVALID)

        if not self._product_code:
            logger.error("aws marketplace: registration received but "
                         "AWS_MARKETPLACE_PRODUCT_CODE is not configured")
            raise RegistrationRefused(OUTCOME_UNAVAILABLE)

        try:
            resolved = self._client.resolve_customer(token)
        except ResolveCustomerError as exc:
            outcome = {mp_client.INVALID: OUTCOME_INVALID,
                       mp_client.EXPIRED: OUTCOME_EXPIRED}.get(exc.kind, OUTCOME_UNAVAILABLE)
            log = logger.info if outcome != OUTCOME_UNAVAILABLE else logger.error
            log("aws marketplace: ResolveCustomer refused the registration",
                extra={"kind": exc.kind, "aws_error_code": exc.aws_code})
            raise RegistrationRefused(outcome) from None
        except Exception as exc:  # noqa: BLE001 -- anything else fails closed
            # Not a 500: the buyer gets the "try again" page. error_fields()
            # records the type and a code only -- never str(exc), which could
            # echo the request -- and `from None` drops the chain that holds it.
            logger.error("aws marketplace: ResolveCustomer failed unexpectedly",
                         extra={**error_fields(exc)})
            raise RegistrationRefused(OUTCOME_UNAVAILABLE) from None

        if resolved.product_code != self._product_code:
            # Product codes identify listings, not people -- safe to log, and
            # the first thing anyone debugging this will need.
            logger.warning("aws marketplace: token resolved for a different product",
                           extra={"product_code": resolved.product_code})
            raise RegistrationRefused(OUTCOME_UNSUPPORTED)

        if not resolved.license_arn:
            # Our key is account + licence. Without a licence ARN we cannot tell
            # this subscription from any other the same account holds.
            logger.error("aws marketplace: ResolveCustomer returned no LicenseArn")
            raise RegistrationRefused(OUTCOME_UNAVAILABLE)

        handle = secrets.token_urlsafe(32)
        now = self._now()
        expires_at = now + self._ttl
        try:
            set_admin_rls_context(self._db)
            customer_id = self._upsert_customer(resolved, now)
            self._db.add(AwsMarketplaceRegistrationHandle(
                customer_id=customer_id, handle_hash=hash_handle(handle),
                expires_at=expires_at, created_at=now))
            self._db.execute(delete(AwsMarketplaceRegistrationHandle).where(
                AwsMarketplaceRegistrationHandle.expires_at < now - _HANDLE_SWEEP_AFTER))
            self._db.commit()
        except SQLAlchemyError as exc:
            self._db.rollback()
            logger.error("aws marketplace: could not record registration",
                         extra={**error_fields(exc)})
            raise RegistrationRefused(OUTCOME_UNAVAILABLE) from None

        logger.info("aws marketplace: registration recorded",
                    extra={"marketplace_customer_id": customer_id})
        return Registration(handle=handle, expires_at=expires_at)

    def _upsert_customer(self, resolved: mp_client.ResolvedCustomer, now: datetime) -> int:
        """Idempotent on (account, licence): a repeated POST of the same token,
        or a buyer coming back through AWS later, finds the same row. It never
        touches founder_id -- an existing link is not this step's business."""
        table = AwsMarketplaceCustomer.__table__
        stmt = pg_insert(table).values(
            product_code=resolved.product_code,
            customer_aws_account_id=resolved.customer_aws_account_id,
            license_arn=resolved.license_arn,
            customer_identifier=resolved.customer_identifier,
            first_registered_at=now, last_registered_at=now,
            created_at=now, updated_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_aws_marketplace_customers_account_license",
            set_={
                "last_registered_at": now,
                "updated_at": now,
                "customer_identifier": func.coalesce(stmt.excluded.customer_identifier,
                                                     table.c.customer_identifier),
            },
        ).returning(table.c.customer_id)
        return int(self._db.execute(stmt).scalar_one())

    # -- between the steps ----------------------------------------------------

    def registration_state(self, handle: str | None) -> str:
        """What the link page should show before anyone is signed in. Reports
        only a state -- no AWS identifier ever leaves through this."""
        if not handle:
            return STATE_NONE
        set_admin_rls_context(self._db)
        row = self._db.execute(
            select(AwsMarketplaceRegistrationHandle)
            .where(AwsMarketplaceRegistrationHandle.handle_hash == hash_handle(handle))
        ).scalar_one_or_none()
        if row is None:
            return STATE_NONE
        if row.consumed_at is not None:
            return STATE_USED
        if row.expires_at <= self._now():
            return STATE_EXPIRED
        return STATE_PENDING

    # -- capacity exemption (POST /aws-marketplace/session) -------------------
    #
    # Three calls, in this order, so that AWS is consulted outside any lock
    # and the only write is one atomic claim:
    #   exemption_candidate()       read-only: is this handle usable at all?
    #   (the caller verifies the paid entitlement with AWS)
    #   claim_capacity_exemption()  locks, re-checks everything, marks the
    #                               licence's one exemption as spent
    #   release_capacity_exemption() undoes the mark if no founder was created

    def exemption_candidate(self, handle: str | None) -> ExemptionCandidate | None:
        if not handle:
            return None
        set_admin_rls_context(self._db)
        try:
            row = self._db.execute(
                select(AwsMarketplaceRegistrationHandle, AwsMarketplaceCustomer)
                .join(AwsMarketplaceCustomer, AwsMarketplaceCustomer.customer_id
                      == AwsMarketplaceRegistrationHandle.customer_id)
                .where(AwsMarketplaceRegistrationHandle.handle_hash == hash_handle(handle))
            ).first()
            if row is None or not self._exemptable(*row):
                return None
            customer = row[1]
            return ExemptionCandidate(customer_id=customer.customer_id,
                                      customer_aws_account_id=customer.customer_aws_account_id,
                                      license_arn=customer.license_arn)
        except SQLAlchemyError as exc:
            # Fails closed, the same way claim_capacity_exemption() does: the
            # buyer meets the ordinary capacity gate rather than a 500.
            logger.error("aws marketplace: capacity exemption candidate lookup failed",
                         extra={**error_fields(exc)})
            return None
        finally:
            self._db.rollback()  # read-only; end the transaction, hold nothing

    def founder_exists(self, user_id: str) -> bool | None:
        """Is there a founder row for this identity right now? None when that
        could not be determined.

        Asked on THIS service's own (system) session, never the request's: it
        must see what another transaction has already committed -- a founder
        created moments ago by provisioning -- and it must not open a
        transaction on the request session that would then sit idle while AWS
        is called. Read-only; the transaction is ended before returning.
        """
        try:
            user_uuid = UUID(str(user_id))
        except (ValueError, TypeError):
            return None
        set_admin_rls_context(self._db)
        try:
            return self._db.execute(
                select(Founder.founder_id).where(Founder.user_id == user_uuid).limit(1)
            ).first() is not None
        except SQLAlchemyError as exc:
            logger.error("aws marketplace: founder lookup failed",
                         extra={**error_fields(exc)})
            return None
        finally:
            self._db.rollback()

    def claim_capacity_exemption(self, handle: str, customer_id: int) -> bool:
        """Atomically spend the licence's one exemption. Same lock order as
        link() -- handle, then licence -- so the two can never deadlock. Any
        failure is "not claimed": the buyer meets the ordinary capacity gate."""
        set_admin_rls_context(self._db)
        try:
            handle_row = self._db.execute(
                select(AwsMarketplaceRegistrationHandle)
                .where(AwsMarketplaceRegistrationHandle.handle_hash == hash_handle(handle))
                .with_for_update()
            ).scalar_one_or_none()
            if handle_row is None or handle_row.customer_id != customer_id:
                self._db.rollback()
                return False
            customer = self._db.execute(
                select(AwsMarketplaceCustomer)
                .where(AwsMarketplaceCustomer.customer_id == customer_id)
                .with_for_update()
            ).scalar_one()
            if not self._exemptable(handle_row, customer):
                self._db.rollback()
                return False
            customer.capacity_exemption_claimed_at = self._now()
            customer.updated_at = customer.capacity_exemption_claimed_at
            self._db.commit()
            return True
        except SQLAlchemyError as exc:
            self._db.rollback()
            logger.error("aws marketplace: capacity exemption claim failed",
                         extra={"marketplace_customer_id": customer_id, **error_fields(exc)})
            return False

    def release_capacity_exemption(self, customer_id: int) -> None:
        """Only for a claim that created no founder (an existing account, a
        provisioning failure): the exemption was not used, so it is not spent."""
        set_admin_rls_context(self._db)
        try:
            self._db.execute(
                update(AwsMarketplaceCustomer)
                .where(AwsMarketplaceCustomer.customer_id == customer_id)
                .values(capacity_exemption_claimed_at=None))
            self._db.commit()
        except SQLAlchemyError as exc:
            # Failing to release fails closed: the licence has no exemption
            # left, and the buyer can still be let in through ordinary capacity.
            self._db.rollback()
            logger.error("aws marketplace: capacity exemption release failed",
                         extra={"marketplace_customer_id": customer_id, **error_fields(exc)})

    def _exemptable(self, handle_row: AwsMarketplaceRegistrationHandle,
                    customer: AwsMarketplaceCustomer) -> bool:
        return (handle_row.consumed_at is None
                and handle_row.expires_at > self._now()
                and customer.founder_id is None
                and customer.capacity_exemption_claimed_at is None)

    # -- step 2 -------------------------------------------------------------

    def link(self, founder_id: int, handle: str | None) -> LinkResult:
        if not handle:
            raise RegistrationNotFoundError()
        try:
            return self._link(founder_id, handle)
        except Exception:
            # Nothing half-done survives: the handle stays unconsumed and the
            # licence unclaimed unless the whole claim committed.
            self._db.rollback()
            raise

    def _link(self, founder_id: int, handle: str) -> LinkResult:
        set_admin_rls_context(self._db)
        now = self._now()

        # Row locks, handle first then customer, in that order everywhere: two
        # tabs presenting the same handle serialise on the handle; two
        # different handles for the same licence serialise on the customer.
        handle_row = self._db.execute(
            select(AwsMarketplaceRegistrationHandle)
            .where(AwsMarketplaceRegistrationHandle.handle_hash == hash_handle(handle))
            .with_for_update()
        ).scalar_one_or_none()
        if handle_row is None:
            raise RegistrationNotFoundError()

        customer = self._db.execute(
            select(AwsMarketplaceCustomer)
            .where(AwsMarketplaceCustomer.customer_id == handle_row.customer_id)
            .with_for_update()
        ).scalar_one()

        if handle_row.consumed_at is not None:
            # A retry of a link that already went through (double click, lost
            # response) is success, not an error -- but only for its owner.
            if customer.founder_id == founder_id:
                self._db.rollback()
                return LinkResult(newly_linked=False,
                                  aws_account_hint=account_hint(customer.customer_aws_account_id))
            raise RegistrationExpiredError()

        if handle_row.expires_at <= now:
            raise RegistrationExpiredError()

        if customer.founder_id is not None and customer.founder_id != founder_id:
            logger.warning("aws marketplace: link refused, licence owned by another founder",
                           extra={"marketplace_customer_id": customer.customer_id})
            raise MarketplaceAccountAlreadyLinkedError()

        newly_linked = customer.founder_id is None
        if newly_linked:
            customer.founder_id = founder_id
            customer.linked_at = now
            customer.updated_at = now
        handle_row.consumed_at = now
        self._db.commit()

        logger.info("aws marketplace: licence linked to founder",
                    extra={"marketplace_customer_id": customer.customer_id,
                           "founder_id": founder_id, "newly_linked": newly_linked})
        return LinkResult(newly_linked=newly_linked,
                          aws_account_hint=account_hint(customer.customer_aws_account_id))
