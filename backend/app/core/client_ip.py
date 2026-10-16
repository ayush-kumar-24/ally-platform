"""The caller's IP address, from behind the load balancer (D-108).

X-Forwarded-For is a list each proxy APPENDS to. Its first entry is whatever
the client sent -- anyone can put any address there -- so reading the first
entry (what the four earlier copies of this logic did) let a caller pick the
address their rate-limit bucket and audit rows are keyed on.

The trustworthy entry is the one the outermost proxy WE run appended: counting
from the right, skip the hops our own proxies add. TRUSTED_PROXY_HOPS is that
count: 1 for an ALB alone, 2 for CloudFront in front of the ALB (CloudFront
appends the viewer's address, the ALB appends CloudFront's). [UNKNOWN] which
one production runs (J-15); the default, 2, is right for CloudFront + ALB and
no worse than the old behaviour for an ALB alone.

Still evidence, never authentication: nothing is authorised on an address.
"""

from __future__ import annotations

from starlette.requests import Request

from app.core.config import settings


def client_ip(request: Request) -> str | None:
    hops = max(1, int(getattr(settings, "TRUSTED_PROXY_HOPS", 2) or 1))
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        entries = [e.strip() for e in forwarded.split(",") if e.strip()]
        if entries:
            # Fewer entries than trusted hops: the request did not come through
            # the whole proxy chain, so the leftmost is the best there is.
            chosen = entries[-hops] if len(entries) >= hops else entries[0]
            return chosen[:45]
    return request.client.host[:45] if request.client else None
