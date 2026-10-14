"""Client IP from behind our proxies (D-108): the address the outermost proxy
WE run recorded, never the client-supplied first X-Forwarded-For entry."""

from __future__ import annotations

import pytest
from starlette.requests import Request

from app.core.client_ip import client_ip
from app.core.config import settings


def _request(xff: str | None, peer: str = "10.0.0.9") -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff is not None else []
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers,
                    "query_string": b"", "client": (peer, 1234)})


@pytest.mark.parametrize("hops,xff,expected", [
    # CloudFront + ALB: viewer appended by CloudFront, edge by the ALB.
    (2, "203.0.113.5, 130.176.0.1", "203.0.113.5"),
    # A forged first entry does not win.
    (2, "6.6.6.6, 203.0.113.5, 130.176.0.1", "203.0.113.5"),
    # ALB alone: the entry the ALB appended.
    (1, "6.6.6.6, 203.0.113.5", "203.0.113.5"),
    # Fewer entries than hops (did not traverse the whole chain).
    (2, "203.0.113.5", "203.0.113.5"),
])
def test_the_right_most_untrusted_entry_is_the_client(monkeypatch, hops, xff, expected):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_HOPS", hops)
    assert client_ip(_request(xff)) == expected


def test_no_header_falls_back_to_the_peer():
    assert client_ip(_request(None)) == "10.0.0.9"


def test_every_caller_uses_the_one_implementation(monkeypatch):
    from app.api.deps import client_ip as consent_ip
    from app.api.v1.admin.panel_dependencies import client_ip as audit_ip
    from app.api.v1.support.public import _client_ip as support_ip
    from app.middleware.rate_limit import _client_ip as limiter_ip

    monkeypatch.setattr(settings, "TRUSTED_PROXY_HOPS", 2)
    req = _request("6.6.6.6, 203.0.113.5, 130.176.0.1")
    assert {consent_ip(req), audit_ip(req), support_ip(req), limiter_ip(req)} == {"203.0.113.5"}
