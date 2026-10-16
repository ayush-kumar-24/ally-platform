"""ResolveCustomer, behind a seam tests can replace.

The registration token is a bearer credential for one buyer's subscription, so
it is never logged, never put in an exception message and never stored: it goes
from the form field straight into this call and is dropped.

New SaaS integrations get no CustomerIdentifier back from ResolveCustomer; the
buyer is identified by CustomerAWSAccountId + LicenseArn (AWS Marketplace Seller
Guide, "Onboarding customers to your SaaS product"). CustomerIdentifier is still
read when present, for the record, and never relied on.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.core.config import settings
from app.core.logger import logger

#: Why a resolve failed, in the terms the caller acts on. "invalid" and
#: "expired" are the buyer's to fix (go back to AWS Marketplace and set up the
#: account again); the rest are ours or AWS's, and retrying later can work.
INVALID = "invalid"
EXPIRED = "expired"
THROTTLED = "throttled"
UNAVAILABLE = "unavailable"

_ERROR_KINDS = {
    "InvalidTokenException": INVALID,
    "ExpiredTokenException": EXPIRED,
    "ThrottlingException": THROTTLED,
    "DisabledApiException": UNAVAILABLE,
    "InternalServiceErrorException": UNAVAILABLE,
}


@dataclass(frozen=True)
class ResolvedCustomer:
    customer_aws_account_id: str
    product_code: str
    license_arn: str | None
    customer_identifier: str | None = None


class ResolveCustomerError(Exception):
    """ResolveCustomer did not produce a customer. `kind` is one of the module
    constants; `aws_code` is AWS's own error code, safe to log (it never
    contains the token)."""

    def __init__(self, kind: str, aws_code: str = ""):
        super().__init__(f"resolve_customer failed: {kind} ({aws_code or 'no code'})")
        self.kind = kind
        self.aws_code = aws_code


class MeteringClient(Protocol):
    def resolve_customer(self, registration_token: str) -> ResolvedCustomer: ...


class Boto3MeteringClient:
    """The real client. Built lazily and once per process: a boto3 client is
    thread-safe and building one per request is pure latency."""

    def __init__(self, region: str):
        self._region = region
        self._client = None

    def _get(self):
        if self._client is None:
            import boto3
            from botocore.config import Config

            self._client = boto3.client(
                "meteringmarketplace",
                region_name=self._region or None,
                # The buyer's browser is waiting on this call. Fail in seconds,
                # not botocore's default minute-plus of connect/read retries.
                config=Config(connect_timeout=5, read_timeout=10,
                              retries={"max_attempts": 2, "mode": "standard"}),
            )
        return self._client

    def resolve_customer(self, registration_token: str) -> ResolvedCustomer:
        try:
            from botocore.exceptions import BotoCoreError, ClientError
        except ImportError as exc:  # pragma: no cover -- boto3 is a dependency
            raise ResolveCustomerError(UNAVAILABLE, "BotocoreMissing") from exc

        try:
            response = self._get().resolve_customer(RegistrationToken=registration_token)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code") or "")
            # `from None`: the botocore exception carries the request, and the
            # request carries the token. Nothing downstream may see it.
            raise ResolveCustomerError(_ERROR_KINDS.get(code, UNAVAILABLE), code) from None
        except BotoCoreError as exc:
            # Credentials missing, endpoint unreachable, timeout -- ours to fix.
            raise ResolveCustomerError(UNAVAILABLE, type(exc).__name__) from None

        account = str(response.get("CustomerAWSAccountId") or "").strip()
        product = str(response.get("ProductCode") or "").strip()
        if not account or not product:
            logger.error("aws marketplace: ResolveCustomer response missing identity fields",
                         extra={"has_account": bool(account), "has_product": bool(product)})
            raise ResolveCustomerError(UNAVAILABLE, "IncompleteResponse")
        return ResolvedCustomer(
            customer_aws_account_id=account,
            product_code=product,
            license_arn=(str(response.get("LicenseArn") or "").strip() or None),
            customer_identifier=(str(response.get("CustomerIdentifier") or "").strip() or None),
        )


_default_client: Boto3MeteringClient | None = None


def get_metering_client() -> MeteringClient:
    """FastAPI dependency. Tests override it with a fake."""
    global _default_client
    if _default_client is None:
        _default_client = Boto3MeteringClient(settings.AWS_MARKETPLACE_REGION)
    return _default_client
