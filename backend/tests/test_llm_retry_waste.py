"""Tier 1, step 5: the retries we pay for are now countable.

The retry loop lives inside the provider. The telemetry wrapper sits outside it.
So one call could send the same prompt four times and `llm_call_log` recorded
ONE row with ONE call's tokens -- and `llm_spend.sql`, the one report we would
use to find retry waste, read that as the whole bill.

The distinction these tests pin is which retries actually cost money:

  * a 429, a 5xx or a timeout processed no tokens -- not our money;
  * a 200 with a body we could not read means the prompt was read and the
    answer generated and billed before we threw it away -- our money.

Only the second kind counts as wasted. Getting that backwards would make the
report blame rate limits for spend they never caused.
"""

from __future__ import annotations

import asyncio

import pytest

from app.services.llm.base import (
    LLMMessage, LLMProviderError, LLMRequest, LLMRole,
)
from app.services.llm.providers._base import _HttpResult
from app.services.llm.providers.anthropic import AnthropicLLMProvider

MODEL = "claude-sonnet-5"


def _reply(text="ok"):
    return {"content": [{"type": "text", "text": text}],
            "model": MODEL,
            "usage": {"input_tokens": 10, "output_tokens": 5}}


def _provider(sender, *, max_retries=3):
    return AnthropicLLMProvider(
        api_key="k", model=MODEL, base_url="https://example.invalid",
        timeout=1, max_retries=max_retries, backoff=0, sender=sender,
    )


def _request():
    return LLMRequest(messages=(
        LLMMessage(role=LLMRole.SYSTEM, content="system"),
        LLMMessage(role=LLMRole.USER, content="user"),
    ))


def _scripted(*results):
    """A sender that returns each scripted result in turn, counting calls."""
    seen = {"n": 0}

    async def send(url, headers, payload):
        i = seen["n"]
        seen["n"] += 1
        return results[min(i, len(results) - 1)]

    send.seen = seen
    return send


# --- the ordinary case -------------------------------------------------------

def test_a_clean_call_reports_one_attempt_and_no_waste():
    send = _scripted(_HttpResult(200, _reply(), "{}"))
    out = asyncio.run(_provider(send).generate(_request()))
    assert out.attempts == 1
    assert out.wasted_attempts == 0


# --- retries that cost nothing -----------------------------------------------

def test_a_rate_limit_retry_is_counted_but_not_charged_to_us():
    """429 then success: two attempts, nothing wasted. The vendor processed
    nothing on the 429, so blaming spend on it would be wrong."""
    send = _scripted(
        _HttpResult(429, None, "slow down"),
        _HttpResult(200, _reply(), "{}"),
    )
    out = asyncio.run(_provider(send).generate(_request()))
    assert out.attempts == 2
    assert out.wasted_attempts == 0


def test_a_server_error_retry_is_not_counted_as_waste():
    send = _scripted(
        _HttpResult(503, None, "unavailable"),
        _HttpResult(200, _reply(), "{}"),
    )
    out = asyncio.run(_provider(send).generate(_request()))
    assert out.attempts == 2
    assert out.wasted_attempts == 0


# --- retries we DO pay for ---------------------------------------------------

def test_an_unreadable_reply_that_we_retry_is_counted_as_wasted():
    """200 with a body we cannot parse, then success. The first answer was
    generated and billed; we threw it away and paid again."""
    send = _scripted(
        _HttpResult(200, None, "<html>gateway</html>"),
        _HttpResult(200, _reply(), "{}"),
    )
    out = asyncio.run(_provider(send).generate(_request()))
    assert out.attempts == 2
    assert out.wasted_attempts == 1


def test_every_unreadable_reply_is_counted_not_just_the_last():
    send = _scripted(
        _HttpResult(200, None, "x"),
        _HttpResult(200, None, "x"),
        _HttpResult(200, _reply(), "{}"),
    )
    out = asyncio.run(_provider(send).generate(_request()))
    assert out.attempts == 3
    assert out.wasted_attempts == 2


def test_a_reply_we_cannot_read_at_all_is_wasted_too():
    """A 200 that parses as JSON but whose shape breaks the reader. Billed all
    the same -- and this path raises instead of retrying, so the count has to
    travel out on the exception rather than on a response.

    `{"content": 5}` rather than a missing key on purpose: `_parse` is tolerant
    of missing keys and returns empty text for them, so a missing key does NOT
    reach here. That tolerated case -- a paid reply that bought nothing and is
    logged a plain success -- is the next thing to fix, not something this
    test covers."""
    send = _scripted(_HttpResult(200, {"content": 5}, "{}"))
    with pytest.raises(LLMProviderError) as caught:
        asyncio.run(_provider(send).generate(_request()))
    assert getattr(caught.value, "attempts", None) == 1
    assert getattr(caught.value, "wasted_attempts", None) == 1


# --- a call that never succeeds still reports what it burned -----------------

def test_a_call_that_gives_up_reports_all_four_attempts():
    """THE REGRESSION. This was logged with no attempt count at all, so a call
    that sent the prompt four times looked exactly like one that failed to
    connect once."""
    send = _scripted(_HttpResult(500, None, "boom"))
    with pytest.raises(LLMProviderError) as caught:
        asyncio.run(_provider(send).generate(_request()))
    assert getattr(caught.value, "attempts", None) == 4
    assert getattr(caught.value, "wasted_attempts", None) == 0
    assert send.seen["n"] == 4


def test_a_call_that_gives_up_on_unreadable_replies_reports_the_waste():
    """Four attempts, four billed answers, nothing to show for any of them.
    This is the expensive failure and it used to record a cost of nothing."""
    send = _scripted(_HttpResult(200, None, "<html>"))
    with pytest.raises(LLMProviderError) as caught:
        asyncio.run(_provider(send).generate(_request()))
    assert getattr(caught.value, "attempts", None) == 4
    assert getattr(caught.value, "wasted_attempts", None) == 4
