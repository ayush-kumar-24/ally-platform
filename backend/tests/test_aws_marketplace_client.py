"""Boto3MeteringClient against botocore's Stubber -- no AWS, no credentials.

The Stubber validates every call and every canned response against the real
`meteringmarketplace` service model shipped with botocore, so a misspelt
operation, parameter or response field fails here rather than in staging.
"""

from __future__ import annotations

import boto3
import pytest
from botocore.stub import Stubber

from app.aws_marketplace import client as mp
from app.aws_marketplace.client import Boto3MeteringClient, ResolveCustomerError

TOKEN = "tok-AbC123+/=secret-registration-token"
LICENSE = "arn:aws:license-manager::111122223333:license:l-0123456789abcdef"


@pytest.fixture
def stubbed():
    real = boto3.client("meteringmarketplace", region_name="us-east-1",
                        aws_access_key_id="testing", aws_secret_access_key="testing")
    wrapper = Boto3MeteringClient("us-east-1")
    wrapper._client = real
    with Stubber(real) as stub:
        yield wrapper, stub
        stub.assert_no_pending_responses()


def test_resolves_account_licence_and_product(stubbed):
    client, stub = stubbed
    stub.add_response("resolve_customer", {
        "CustomerAWSAccountId": "123456789012",
        "ProductCode": "prod-abc",
        "LicenseArn": LICENSE,
    }, {"RegistrationToken": TOKEN})

    resolved = client.resolve_customer(TOKEN)

    assert resolved.customer_aws_account_id == "123456789012"
    assert resolved.product_code == "prod-abc"
    assert resolved.license_arn == LICENSE
    # New integrations get no CustomerIdentifier; absence is normal, not an error.
    assert resolved.customer_identifier is None


def test_legacy_customer_identifier_is_kept_when_sent(stubbed):
    client, stub = stubbed
    stub.add_response("resolve_customer", {
        "CustomerIdentifier": "legacy-id", "CustomerAWSAccountId": "123456789012",
        "ProductCode": "prod-abc", "LicenseArn": LICENSE,
    }, {"RegistrationToken": TOKEN})
    assert client.resolve_customer(TOKEN).customer_identifier == "legacy-id"


@pytest.mark.parametrize("code,kind", [
    ("InvalidTokenException", mp.INVALID),
    ("ExpiredTokenException", mp.EXPIRED),
    ("ThrottlingException", mp.THROTTLED),
    ("DisabledApiException", mp.UNAVAILABLE),
    ("InternalServiceErrorException", mp.UNAVAILABLE),
    ("AccessDeniedException", mp.UNAVAILABLE),  # e.g. missing IAM permission
])
def test_aws_errors_map_to_kinds_and_never_carry_the_token(stubbed, code, kind):
    client, stub = stubbed
    stub.add_client_error("resolve_customer", service_error_code=code,
                          service_message=f"rejected {TOKEN}")

    with pytest.raises(ResolveCustomerError) as info:
        client.resolve_customer(TOKEN)

    assert info.value.kind == kind
    assert info.value.aws_code == code
    # The botocore error is deliberately not chained: it holds the request.
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__ is True
    assert TOKEN not in str(info.value)


def test_a_response_without_an_account_is_refused(stubbed):
    client, stub = stubbed
    stub.add_response("resolve_customer", {"ProductCode": "prod-abc"},
                      {"RegistrationToken": TOKEN})
    with pytest.raises(ResolveCustomerError) as info:
        client.resolve_customer(TOKEN)
    assert info.value.kind == mp.UNAVAILABLE


def test_transport_failures_are_unavailable(monkeypatch):
    from botocore.exceptions import EndpointConnectionError

    class Broken:
        def resolve_customer(self, **_):
            raise EndpointConnectionError(endpoint_url="https://metering.marketplace")

    client = Boto3MeteringClient("us-east-1")
    client._client = Broken()
    with pytest.raises(ResolveCustomerError) as info:
        client.resolve_customer(TOKEN)
    assert info.value.kind == mp.UNAVAILABLE
    assert info.value.aws_code == "EndpointConnectionError"
