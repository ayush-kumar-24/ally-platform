"""The Sentry FastAPI patch must not re-wrap an endpoint on every request.

WHAT THIS CAUGHT, AND WHY IT IS WORTH A TEST OF ITS OWN.

sentry-sdk 2.14.0's `patch_get_request_handler` replaced `dependant.call`
with a wrapper and never recorded that it had. FastAPI rebuilds a route's
request handler on EVERY request from 0.137 onwards (ours is 0.139), so the
wrappers stacked one per request. At roughly a thousand the endpoint
exceeded Python's recursion limit and answered 500 for good, until the
container restarted.

Production, 3 Nov 2026: `/internal/jobs/send-task-reminders` returned 500
with `sentry_sdk/integrations/fastapi.py:94` repeated 988 times. That
endpoint is called once a minute, and 988 minutes is the 16.5 hours since
Sentry was switched on. 231 of our 257 routes were accumulating the same
way; that one simply counted fastest.

Only SYNCHRONOUS endpoints are affected -- the patch skips anything
`asyncio.iscoroutinefunction` recognises, and its own wrapper is sync, so a
sync route stays eligible forever while an async one is never touched.

This test fails on any SDK that reintroduces the behaviour, which a version
bump or a downgrade could do without anyone noticing: nothing else in the
suite exercises it, and in production it is invisible for the first sixteen
hours. It asserts on the wrapper chain rather than on a version number, so
it keeps testing the property we actually need rather than today's fix.
"""

from __future__ import annotations

import fastapi.routing
import pytest
from sentry_sdk.integrations.fastapi import patch_get_request_handler

#: Comfortably past Python's default recursion limit, so a regression fails
#: here rather than merely trending the wrong way.
REQUESTS = 1200


def _sync_endpoint():
    return {"ok": True}


async def _async_endpoint():
    return {"ok": True}


class _Dependant:
    """Only the attribute the patch mutates; FastAPI's own object is heavier."""

    def __init__(self, call):
        self.call = call


def _wrapper_depth(fn) -> int:
    depth = 0
    while hasattr(fn, "__wrapped__"):
        depth += 1
        fn = fn.__wrapped__
    return depth


def _build_handler_times(endpoint, times: int) -> _Dependant:
    patch_get_request_handler()
    dependant = _Dependant(endpoint)
    for _ in range(times):
        try:
            fastapi.routing.get_request_handler(dependant=dependant)
        except Exception:                            # noqa: BLE001, S110
            # Swallowed on purpose. The real call needs a fully-built route,
            # which this stub is not; the mutation of dependant.call happens
            # before that point and is the whole subject of the test. Logging
            # it would just print the same stub error 1200 times.
            pass
    return dependant


def test_a_sync_endpoint_is_wrapped_once_not_once_per_request():
    dependant = _build_handler_times(_sync_endpoint, REQUESTS)
    depth = _wrapper_depth(dependant.call)
    assert depth <= 1, (
        f"Sentry wrapped a sync endpoint {depth} times over {REQUESTS} "
        "requests. This is the 3 Nov 2026 outage: the chain grows until the "
        "route exceeds Python's recursion limit and 500s until restart."
    )


def test_the_endpoint_still_answers_after_a_day_of_requests():
    """The property that actually matters, stated without counting wrappers."""
    dependant = _build_handler_times(_sync_endpoint, REQUESTS)
    try:
        assert dependant.call() == {"ok": True}
    except RecursionError:
        pytest.fail(
            f"The endpoint stopped answering after {REQUESTS} requests with a "
            "RecursionError -- exactly the production failure."
        )


def test_an_async_endpoint_is_never_wrapped():
    """Documents why 26 of our routes were unaffected while 231 were not."""
    dependant = _build_handler_times(_async_endpoint, 5)
    assert _wrapper_depth(dependant.call) == 0
