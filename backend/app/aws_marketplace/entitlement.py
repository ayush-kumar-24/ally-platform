"""Is this licence a live, PAID AWS Marketplace purchase? Asked of AWS, never
of the browser.

Used for one decision only: whether a first-time buyer may skip the direct-
signup capacity gate (AWS_MARKETPLACE_CAPACITY_EXEMPTION). It grants no plan,
feature or credit -- see backend/docs/AWS_MARKETPLACE.md §9b.

WHY THE AGREEMENT API, NOT GetEntitlements
GetEntitlements (Marketplace Entitlement Service) answers only for SaaS
*contracts*, and AWS states that free-trial customers pass entitlement checks
"the same way" as paid ones (Seller Guide, "Creating a SaaS free trial
offer"). It cannot tell a trial from a purchase, and the listing's pricing
model is not confirmed. The Agreement API works for every SaaS pricing model
and is what AWS names for this ("To check whether an agreement is a free
trial, use the DescribeAgreement API"):

  1. SearchAgreements  as the proposer, filtered by our licence ARN -- the
                       exact licence ResolveCustomer returned and we stored.
  2. GetAgreementEntitlements   that licence's entitlement is PROVISIONED.
  3. GetAgreementTerms          the accepted terms carry no
                                freeTrialPricingTerm, and at least one charge
                                is strictly positive.

THE RULE, AND WHY IT IS CONSERVATIVE
"$0 offer" is not an AWS field. What is concrete is that every
charge-bearing term states its price as a decimal string. ELIGIBLE therefore
means: exactly one ACTIVE purchase agreement for this licence, accepted by
the same AWS account, its entitlement PROVISIONED, no free-trial term, and
at least one of these is > 0:

  usageBasedPricingTerm          any rate-card price
  fixedUpfrontPricingTerm        price
  configurableUpfrontPricingTerm a rate-card price for the configuration the
                                 buyer SELECTED, on a dimension they took a
                                 positive quantity of
  recurringPaymentTerm           price
  paymentScheduleTerm            any chargeAmount

Anything else -- no agreement, several, wrong account, not ACTIVE, not
PROVISIONED, a trial term, only zero or unparseable prices, a term type this
code does not know, any AWS error -- is NOT eligible. Unknown term types are
ignored rather than counted, so a new kind of charge can only make a buyer
wait for capacity, never let a free one through.

variablePaymentTerm is deliberately not counted: its maxTotalChargeAmount is
a ceiling on seller payment requests, not a charge the buyer has incurred.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Protocol

from app.core.logger import logger

ELIGIBLE = "paid"
NO_AGREEMENT = "no_agreement"
AMBIGUOUS = "ambiguous_agreement"
ACCOUNT_MISMATCH = "account_mismatch"
NOT_PROVISIONED = "entitlement_not_provisioned"
FREE_TRIAL = "free_trial"
NO_POSITIVE_CHARGE = "no_positive_charge"
UNAVAILABLE = "unavailable"

CATALOG = "AWSMarketplace"


@dataclass(frozen=True)
class EntitlementVerdict:
    reason: str
    agreement_id: str | None = None

    @property
    def eligible(self) -> bool:
        return self.reason == ELIGIBLE


class AgreementApi(Protocol):
    def search_agreements(self, **kwargs) -> dict: ...
    def get_agreement_entitlements(self, **kwargs) -> dict: ...
    def get_agreement_terms(self, **kwargs) -> dict: ...


class EntitlementVerifier(Protocol):
    def verify(self, customer_aws_account_id: str, license_arn: str) -> EntitlementVerdict: ...


def _positive(value) -> bool:
    try:
        return Decimal(str(value)) > 0
    except (InvalidOperation, TypeError, ValueError):
        return False


def has_positive_charge(terms: list[dict]) -> bool:
    for term in terms:
        usage = term.get("usageBasedPricingTerm")
        if usage:
            for card in usage.get("rateCards") or []:
                if any(_positive(r.get("price")) for r in card.get("rateCard") or []):
                    return True
        fixed = term.get("fixedUpfrontPricingTerm")
        if fixed and _positive(fixed.get("price")):
            return True
        recurring = term.get("recurringPaymentTerm")
        if recurring and _positive(recurring.get("price")):
            return True
        schedule = term.get("paymentScheduleTerm")
        if schedule and any(_positive(s.get("chargeAmount"))
                            for s in schedule.get("schedule") or []):
            return True
        configurable = term.get("configurableUpfrontPricingTerm")
        if configurable and _configured_charge(configurable):
            return True
    return False


def _configured_charge(term: dict) -> bool:
    """Only the rate card the buyer chose, and only dimensions they bought a
    positive quantity of. Other cards on the same term are prices for
    configurations nobody accepted."""
    configuration = term.get("configuration") or {}
    selected = configuration.get("selectorValue")
    taken = {d.get("dimensionKey") for d in configuration.get("dimensions") or []
             if isinstance(d.get("dimensionValue"), int) and d["dimensionValue"] > 0}
    if selected is None or not taken:
        return False
    for card in term.get("rateCards") or []:
        if (card.get("selector") or {}).get("value") != selected:
            continue
        if any(r.get("dimensionKey") in taken and _positive(r.get("price"))
               for r in card.get("rateCard") or []):
            return True
    return False


def _paginate(call, key: str, **kwargs) -> list[dict]:
    items: list[dict] = []
    token = None
    for _ in range(20):  # a hard stop; real agreements have a handful of terms
        response = call(**kwargs, **({"nextToken": token} if token else {}))
        items.extend(response.get(key) or [])
        token = response.get("nextToken")
        if not token:
            return items
    raise RuntimeError(f"{key}: pagination did not terminate")


class AgreementEntitlementVerifier:
    def __init__(self, api: AgreementApi):
        self._api = api

    def verify(self, customer_aws_account_id: str, license_arn: str) -> EntitlementVerdict:
        try:
            return self._verify(customer_aws_account_id, license_arn)
        except Exception as exc:  # noqa: BLE001 -- every failure is "not eligible"
            code = ""
            response = getattr(exc, "response", None)
            if isinstance(response, dict):
                code = str(response.get("Error", {}).get("Code") or "")
            logger.error("aws marketplace: entitlement verification unavailable",
                         extra={"error_type": type(exc).__name__, "aws_error_code": code})
            return EntitlementVerdict(UNAVAILABLE)

    def _verify(self, account: str, license_arn: str) -> EntitlementVerdict:
        summaries = _paginate(
            self._api.search_agreements, "agreementViewSummaries",
            catalog=CATALOG,
            filters=[
                {"name": "PartyType", "values": ["Proposer"]},
                {"name": "AgreementType", "values": ["PurchaseAgreement"]},
                {"name": "LicenseArn", "values": [license_arn]},
                {"name": "Status", "values": ["ACTIVE"]},
            ],
        )
        # Re-check what was filtered for: the decision must not rest on the
        # filter having been honoured.
        active = [s for s in summaries if s.get("status") == "ACTIVE"
                  and any(e.get("licenseArn") == license_arn for e in s.get("entitlements") or [])]
        if not active:
            return EntitlementVerdict(NO_AGREEMENT)
        if len(active) > 1:
            return EntitlementVerdict(AMBIGUOUS)
        agreement = active[0]
        agreement_id = agreement.get("agreementId")
        if (agreement.get("acceptor") or {}).get("accountId") != account:
            return EntitlementVerdict(ACCOUNT_MISMATCH, agreement_id)

        entitlements = _paginate(self._api.get_agreement_entitlements,
                                 "agreementEntitlements", agreementId=agreement_id)
        if not any(e.get("licenseArn") == license_arn and e.get("status") == "PROVISIONED"
                   for e in entitlements):
            return EntitlementVerdict(NOT_PROVISIONED, agreement_id)

        terms = _paginate(self._api.get_agreement_terms, "acceptedTerms",
                          agreementId=agreement_id)
        if any(t.get("freeTrialPricingTerm") for t in terms):
            return EntitlementVerdict(FREE_TRIAL, agreement_id)
        if not has_positive_charge(terms):
            return EntitlementVerdict(NO_POSITIVE_CHARGE, agreement_id)
        return EntitlementVerdict(ELIGIBLE, agreement_id)


class _Boto3AgreementApi:
    """Built lazily, once per process. The Agreement Service is served from
    us-east-1 only (agreement-marketplace.us-east-1.api.aws), so the region is
    fixed rather than taken from AWS_MARKETPLACE_REGION, which configures
    ResolveCustomer."""

    REGION = "us-east-1"

    def __init__(self):
        self._client = None

    def _get(self):
        if self._client is None:
            import boto3
            from botocore.config import Config

            self._client = boto3.client(
                "marketplace-agreement", region_name=self.REGION,
                config=Config(connect_timeout=5, read_timeout=10,
                              retries={"max_attempts": 2, "mode": "standard"}))
        return self._client

    def search_agreements(self, **kwargs):
        return self._get().search_agreements(**kwargs)

    def get_agreement_entitlements(self, **kwargs):
        return self._get().get_agreement_entitlements(**kwargs)

    def get_agreement_terms(self, **kwargs):
        return self._get().get_agreement_terms(**kwargs)


_default: AgreementEntitlementVerifier | None = None


def get_entitlement_verifier() -> EntitlementVerifier:
    """FastAPI dependency. Tests override it with a fake."""
    global _default
    if _default is None:
        _default = AgreementEntitlementVerifier(_Boto3AgreementApi())
    return _default
