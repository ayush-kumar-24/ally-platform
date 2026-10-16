"""AgreementEntitlementVerifier against botocore's Stubber.

The Stubber validates every request and every canned response against the
real `marketplace-agreement` service model bundled with botocore, so a wrong
operation, filter shape or response field fails here, not in staging. No AWS,
no credentials.

What is pinned: only an ACTIVE purchase agreement for this exact licence,
accepted by the same account, with the licence's entitlement PROVISIONED, no
free-trial term and a strictly positive charge is ELIGIBLE. Every other
answer -- including every AWS error -- is not.
"""

from __future__ import annotations

from datetime import datetime, timezone

import boto3
import pytest
from botocore.stub import Stubber

from app.aws_marketplace import entitlement as ent
from app.aws_marketplace.entitlement import AgreementEntitlementVerifier, has_positive_charge

ACCOUNT = "123456789012"
LICENSE = "arn:aws:license-manager::123456789012:license:l-0123456789abcdef0"
AGREEMENT = "agmt-0123456789abcdef0123456789"
WHEN = datetime(2026, 10, 1, tzinfo=timezone.utc)

SEARCH_PARAMS = {
    "catalog": "AWSMarketplace",
    "filters": [
        {"name": "PartyType", "values": ["Proposer"]},
        {"name": "AgreementType", "values": ["PurchaseAgreement"]},
        {"name": "LicenseArn", "values": [LICENSE]},
        {"name": "Status", "values": ["ACTIVE"]},
    ],
}


def _summary(*, agreement=AGREEMENT, status="ACTIVE", account=ACCOUNT, license_arn=LICENSE):
    return {"agreementId": agreement, "status": status, "agreementType": "PurchaseAgreement",
            "acceptor": {"accountId": account}, "startTime": WHEN,
            "entitlements": [{"licenseArn": license_arn}]}


def _usage(price: str):
    return {"usageBasedPricingTerm": {"type": "UsageBasedPricingTerm", "currencyCode": "USD",
                                      "rateCards": [{"rateCard": [{"dimensionKey": "users",
                                                                    "price": price}]}]}}


FREE_TRIAL = {"freeTrialPricingTerm": {"type": "FreeTrialPricingTerm", "duration": "P30D",
                                       "grants": [{"dimensionKey": "users", "maxQuantity": 5}]}}
LEGAL = {"legalTerm": {"type": "LegalTerm"}}


@pytest.fixture
def stubbed():
    client = boto3.client("marketplace-agreement", region_name="us-east-1",
                          aws_access_key_id="testing", aws_secret_access_key="testing")
    with Stubber(client) as stub:
        yield AgreementEntitlementVerifier(client), stub
        stub.assert_no_pending_responses()


def _respond(stub, *, summaries=None, entitlement_status="PROVISIONED", terms=None):
    stub.add_response("search_agreements",
                      {"agreementViewSummaries": [_summary()] if summaries is None else summaries},
                      SEARCH_PARAMS)
    if summaries == [] or (summaries and len(summaries) != 1):
        return
    if summaries and summaries[0]["acceptor"]["accountId"] != ACCOUNT:
        return
    stub.add_response("get_agreement_entitlements",
                      {"agreementEntitlements": [{"licenseArn": LICENSE,
                                                  "status": entitlement_status}]},
                      {"agreementId": AGREEMENT})
    if entitlement_status != "PROVISIONED":
        return
    stub.add_response("get_agreement_terms", {"acceptedTerms": terms or []},
                      {"agreementId": AGREEMENT})


def test_an_active_paid_provisioned_agreement_is_eligible(stubbed):
    verifier, stub = stubbed
    _respond(stub, terms=[LEGAL, _usage("0.75")])
    verdict = verifier.verify(ACCOUNT, LICENSE)
    assert verdict.eligible and verdict.reason == ent.ELIGIBLE
    assert verdict.agreement_id == AGREEMENT


def test_a_free_trial_is_not_eligible_even_with_prices_listed(stubbed):
    """A trial can carry the offer's usage prices alongside the trial term;
    the trial term decides."""
    verifier, stub = stubbed
    _respond(stub, terms=[FREE_TRIAL, _usage("0.75")])
    assert verifier.verify(ACCOUNT, LICENSE).reason == ent.FREE_TRIAL


@pytest.mark.parametrize("terms", [
    [LEGAL, _usage("0")],
    [LEGAL, _usage("0.00")],
    [LEGAL],
    [{"fixedUpfrontPricingTerm": {"type": "FixedUpfrontPricingTerm", "currencyCode": "USD",
                                  "price": "0.00", "duration": "P12M"}}],
])
def test_a_zero_dollar_agreement_is_not_eligible(stubbed, terms):
    verifier, stub = stubbed
    _respond(stub, terms=terms)
    assert verifier.verify(ACCOUNT, LICENSE).reason == ent.NO_POSITIVE_CHARGE


@pytest.mark.parametrize("status", ["PENDING", "SCHEDULED", "FAILED", "DEPROVISIONED"])
def test_an_entitlement_that_is_not_provisioned_is_not_eligible(stubbed, status):
    verifier, stub = stubbed
    _respond(stub, entitlement_status=status)
    assert verifier.verify(ACCOUNT, LICENSE).reason == ent.NOT_PROVISIONED


def test_no_agreement_for_the_licence_is_not_eligible(stubbed):
    verifier, stub = stubbed
    _respond(stub, summaries=[])
    assert verifier.verify(ACCOUNT, LICENSE).reason == ent.NO_AGREEMENT


def test_a_non_active_agreement_returned_anyway_is_not_trusted(stubbed):
    """The search asks for ACTIVE; the answer is re-checked, not assumed."""
    verifier, stub = stubbed
    stub.add_response("search_agreements",
                      {"agreementViewSummaries": [_summary(status="EXPIRED")]}, SEARCH_PARAMS)
    assert verifier.verify(ACCOUNT, LICENSE).reason == ent.NO_AGREEMENT


def test_an_agreement_for_another_licence_is_not_trusted(stubbed):
    verifier, stub = stubbed
    stub.add_response("search_agreements",
                      {"agreementViewSummaries": [_summary(license_arn=LICENSE + "x")]},
                      SEARCH_PARAMS)
    assert verifier.verify(ACCOUNT, LICENSE).reason == ent.NO_AGREEMENT


def test_two_active_agreements_for_one_licence_are_ambiguous(stubbed):
    verifier, stub = stubbed
    _respond(stub, summaries=[_summary(), _summary(agreement=AGREEMENT[:-1] + "1")])
    assert verifier.verify(ACCOUNT, LICENSE).reason == ent.AMBIGUOUS


def test_an_agreement_accepted_by_another_account_is_not_eligible(stubbed):
    verifier, stub = stubbed
    _respond(stub, summaries=[_summary(account="999999999999")])
    assert verifier.verify(ACCOUNT, LICENSE).reason == ent.ACCOUNT_MISMATCH


@pytest.mark.parametrize("code", ["AccessDeniedException", "ThrottlingException",
                                  "InternalServerException", "ValidationException"])
def test_every_aws_error_fails_closed(stubbed, code):
    """AccessDenied is what production returns until the task role is granted
    the Agreement API actions: the exemption simply never applies."""
    verifier, stub = stubbed
    stub.add_client_error("search_agreements", service_error_code=code)
    assert verifier.verify(ACCOUNT, LICENSE).reason == ent.UNAVAILABLE


def test_terms_are_read_across_pages(stubbed):
    verifier, stub = stubbed
    stub.add_response("search_agreements", {"agreementViewSummaries": [_summary()]},
                      SEARCH_PARAMS)
    stub.add_response("get_agreement_entitlements",
                      {"agreementEntitlements": [{"licenseArn": LICENSE,
                                                  "status": "PROVISIONED"}]},
                      {"agreementId": AGREEMENT})
    stub.add_response("get_agreement_terms", {"acceptedTerms": [LEGAL], "nextToken": "p2"},
                      {"agreementId": AGREEMENT})
    stub.add_response("get_agreement_terms", {"acceptedTerms": [FREE_TRIAL]},
                      {"agreementId": AGREEMENT, "nextToken": "p2"})
    assert verifier.verify(ACCOUNT, LICENSE).reason == ent.FREE_TRIAL


# -- the charge rule on its own ------------------------------------------------


def _configurable(selected: str, dimensions: dict[str, int], cards: dict[str, str]):
    return {"configurableUpfrontPricingTerm": {
        "type": "ConfigurableUpfrontPricingTerm", "currencyCode": "USD",
        "rateCards": [{"selector": {"type": "Duration", "value": value},
                       "constraints": {"multipleDimensionSelection": "Allowed",
                                       "quantityConfiguration": "Allowed"},
                       "rateCard": [{"dimensionKey": "users", "price": price}]}
                      for value, price in cards.items()],
        "configuration": {"selectorValue": selected,
                          "dimensions": [{"dimensionKey": k, "dimensionValue": v}
                                         for k, v in dimensions.items()]}}}


@pytest.mark.parametrize("terms,expected", [
    ([_usage("0.0001")], True),
    ([{"fixedUpfrontPricingTerm": {"price": "1200.00"}}], True),
    ([{"recurringPaymentTerm": {"price": "99"}}], True),
    ([{"paymentScheduleTerm": {"schedule": [{"chargeAmount": "0"},
                                            {"chargeAmount": "500"}]}}], True),
    ([_configurable("P12M", {"users": 10}, {"P12M": "50", "P1M": "0"})], True),
    # The card the buyer did NOT select is not their price.
    ([_configurable("P1M", {"users": 10}, {"P12M": "50", "P1M": "0"})], False),
    # Selected card, but no positive quantity taken.
    ([_configurable("P12M", {"users": 0}, {"P12M": "50"})], False),
    ([{"variablePaymentTerm": {"maxTotalChargeAmount": "10000"}}], False),
    ([_usage("not-a-number")], False),
    ([_usage("-5")], False),
    ([{"someFutureTerm": {"price": "100"}}], False),
    ([], False),
])
def test_positive_charge_rule(terms, expected):
    assert has_positive_charge(terms) is expected
