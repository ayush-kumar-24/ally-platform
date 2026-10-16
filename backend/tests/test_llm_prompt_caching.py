"""Prompt caching: the request asks for it, and the saving is measurable.

Tier 1, step 1 of the LLM cost work. Caching changes nothing about the answer
-- same model, same prompt, same output -- so there is no quality assertion to
make here. What can go wrong is wiring, in three places that each fail
silently:

  * the request never asks for a cache store, so nothing is ever cached;
  * the reply's cache counters are dropped, so a working cache is invisible;
  * the cost sum charges cached text at the full input rate, so our own
    telemetry reports no saving and we conclude, wrongly, that it failed.

Each of those has a test below.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.llm.base import LLMMessage, LLMRequest, LLMRole
from app.services.llm.providers.anthropic import (
    _CACHE_SYSTEM_MIN_CHARS,
    AnthropicLLMProvider,
)
from app.services.llm.telemetry import estimate_cost

MODEL = "claude-sonnet-5"


def _provider() -> AnthropicLLMProvider:
    return AnthropicLLMProvider(
        api_key="test-key", model=MODEL, base_url="https://example.invalid",
        timeout=1, max_retries=0, backoff=0,
    )


def _request(system: str, user: str = "the founder's answer") -> LLMRequest:
    return LLMRequest(messages=(
        LLMMessage(role=LLMRole.SYSTEM, content=system),
        LLMMessage(role=LLMRole.USER, content=user),
    ))


# --- the request asks for a cache store ------------------------------------

def test_long_system_prompt_asks_to_be_cached():
    payload = _provider()._build_payload(_request("R" * (_CACHE_SYSTEM_MIN_CHARS + 1)))
    assert isinstance(payload["system"], list)
    assert payload["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_short_system_prompt_is_sent_exactly_as_before():
    """Below the threshold the field stays a bare string -- no behaviour change
    for the many small prompts, and no store premium on a prefix nothing
    reuses."""
    payload = _provider()._build_payload(_request("be brief"))
    assert payload["system"] == "be brief"


def test_the_cached_part_carries_the_whole_system_prompt():
    system = "R" * (_CACHE_SYSTEM_MIN_CHARS + 500)
    payload = _provider()._build_payload(_request(system))
    assert payload["system"][0]["text"] == system


def test_the_volatile_part_stays_out_of_the_cached_block():
    """Caching is a prefix match, so anything that changes per call must sit
    after the breakpoint. The founder's answer belongs to the user message."""
    payload = _provider()._build_payload(
        _request("R" * (_CACHE_SYSTEM_MIN_CHARS + 1), user="we have 3 paying users")
    )
    assert "3 paying users" not in payload["system"][0]["text"]
    assert payload["messages"] == [{"role": "user", "content": "we have 3 paying users"}]


def test_two_identical_requests_build_byte_identical_cached_blocks():
    """A silent invalidator -- a timestamp, a uuid, an unsorted dict -- shows up
    here as two different prefixes and a cache that never hits."""
    system = "R" * (_CACHE_SYSTEM_MIN_CHARS + 1)
    first = _provider()._build_payload(_request(system, user="answer one"))
    second = _provider()._build_payload(_request(system, user="answer two"))
    assert first["system"] == second["system"]


# --- the reply's cache counters survive ------------------------------------

def test_cache_counters_are_read_back_from_the_reply():
    response = _provider()._parse(
        {
            "content": [{"type": "text", "text": "{}"}],
            "model": MODEL,
            "usage": {
                "input_tokens": 120,
                "output_tokens": 40,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 1800,
            },
        },
        _request("R" * (_CACHE_SYSTEM_MIN_CHARS + 1)),
    )
    assert response.usage.cache_read_tokens == 1800
    assert response.usage.cache_write_tokens == 0
    assert response.usage.input_tokens == 120


def test_a_provider_that_reports_no_cache_leaves_the_counters_unset():
    """None and 0 must stay distinguishable: None is 'not recorded', 0 is
    'caching ran and read nothing'. They need different fixes."""
    response = _provider()._parse(
        {"content": [], "model": MODEL, "usage": {"input_tokens": 9, "output_tokens": 1}},
        _request("be brief"),
    )
    assert response.usage.cache_read_tokens is None
    assert response.usage.cache_write_tokens is None


# --- the saving is visible in the cost sum ---------------------------------

def test_reading_from_cache_costs_about_a_tenth_of_sending_the_text():
    tokens = 100_000
    uncached = estimate_cost(MODEL, tokens, 0)
    cached = estimate_cost(MODEL, 0, 0, None, tokens)
    assert cached < uncached
    assert cached == pytest.approx(uncached / 10, rel=Decimal("0.01"))


def test_storing_the_prefix_costs_a_premium_the_first_time():
    tokens = 100_000
    assert estimate_cost(MODEL, 0, 0, tokens, None) > estimate_cost(MODEL, tokens, 0)


def test_a_cache_hit_is_cheaper_than_the_same_prompt_uncached():
    """The whole point, stated as arithmetic: 2,000 tokens of rubric plus 900 of
    answer costs less when the rubric is served from the store."""
    before = estimate_cost(MODEL, 2900, 120)
    after = estimate_cost(MODEL, 900, 120, None, 2000)
    assert after < before


def test_cost_without_cache_arguments_is_unchanged():
    """Every existing caller keeps its previous answer."""
    assert estimate_cost(MODEL, 1000, 500) == estimate_cost(MODEL, 1000, 500, None, None)
