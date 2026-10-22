"""Unit tests for the Ally AI Execution Layer (Phase 5, Milestone 5).

Fully offline: MockLLMProvider only, no SDK, no network, no API keys.
"""

import json
import logging
from decimal import Decimal

import pytest

from app.api.v1.ally.execution import (
    AIExecutionService,
    AIRequest,
    AIResponse,
    AIRouter,
    InvalidResponseFieldError,
    InvalidResponseJSONError,
    MissingResponseFieldError,
    MockLLMProvider,
    ProviderRequest,
    ProviderResponse,
    ResponseParser,
    RoutingPolicy,
    TokenUsage,
    build_execution_service,
)
from app.api.v1.ally.prompts.schemas import PromptMetadata, RenderedPrompt

D = Decimal


def make_prompt(distress=False):
    return RenderedPrompt(
        template_key="t", version=1, category="diagnosis_answer", language="en",
        distress_mode=distress, system_prompt="You are Ally.", user_prompt="Answer this.",
        variables={}, metadata=PromptMetadata(),
    )


def req(distress=False, **kw):
    return AIRequest(prompt=make_prompt(distress), **kw)


def service(provider=None, **kw):
    provider = provider or MockLLMProvider()
    return build_execution_service({"mock": provider}, **kw)


def prov_response(body, prompt=3, completion=4):
    return ProviderResponse(content=body, finish_reason="stop",
                            token_usage=TokenUsage.of(prompt, completion),
                            model="mock-standard", provider="mock")


VALID_BODY = json.dumps({"content": "Hello.", "response_type": "answer",
                         "confidence": 0.8, "citations": ["rc:10"]})


# --- Routing ---------------------------------------------------------------


def test_routing_defaults():
    d = AIRouter().route(req())
    assert (d.provider, d.model, d.temperature, d.max_tokens) == ("mock", "mock-standard", D("0.7"), 800)


def test_routing_distress_uses_careful_model_and_low_temperature():
    d = AIRouter().route(req(distress=True))
    assert d.model == "mock-careful"
    assert d.temperature == D("0.2")
    assert d.max_tokens == 500


def test_routing_overrides_win():
    d = AIRouter().route(req(requested_provider="x", requested_model="m",
                             temperature=D("0.1"), max_tokens=42))
    assert (d.provider, d.model, d.temperature, d.max_tokens) == ("x", "m", D("0.1"), 42)


def test_routing_is_deterministic():
    r = AIRouter()
    first = r.route(req())
    assert all(r.route(req()) == first for _ in range(5))


def test_custom_policy_applied():
    d = AIRouter(RoutingPolicy(default_model="big", default_temperature=D("0.5"))).route(req())
    assert d.model == "big" and d.temperature == D("0.5")


# --- Mock provider ----------------------------------------------------------


def test_mock_provider_generate_is_deterministic():
    p = MockLLMProvider()
    r = ProviderRequest("sys", "user text here", "mock-standard", D("0.7"), 800)
    a, b = MockLLMProvider().generate(r), MockLLMProvider().generate(r)
    assert a.content == b.content and a.token_usage == b.token_usage


def test_provider_metadata_and_health():
    p = MockLLMProvider()
    assert p.metadata().name == "mock"
    assert "mock-standard" in p.metadata().models
    assert p.health().healthy is True


def test_token_accounting_is_consistent():
    r = ProviderRequest("one two", "three four five", "mock-standard", D("0.7"), 800)
    u = MockLLMProvider().generate(r).token_usage
    assert u.prompt_tokens == 5                     # 2 + 3 whitespace tokens
    assert u.total_tokens == u.prompt_tokens + u.completion_tokens


# --- Parser -----------------------------------------------------------------


def test_parser_valid_response():
    out = ResponseParser().parse(prov_response(VALID_BODY))
    assert isinstance(out, AIResponse) and out.ok
    assert out.content == "Hello."
    assert out.confidence == D("0.8")
    assert out.citations == ("rc:10",)
    assert out.token_usage.total_tokens == 7


def test_parser_missing_content():
    with pytest.raises(MissingResponseFieldError):
        ResponseParser().parse(prov_response(json.dumps({"response_type": "answer"})))


def test_parser_invalid_json():
    with pytest.raises(InvalidResponseJSONError):
        ResponseParser().parse(prov_response("not json {"))


def test_parser_confidence_out_of_range():
    with pytest.raises(InvalidResponseFieldError):
        ResponseParser().parse(prov_response(json.dumps({"content": "x", "confidence": 1.5})))


def test_parser_invalid_response_type():
    with pytest.raises(InvalidResponseFieldError):
        ResponseParser().parse(prov_response(json.dumps({"content": "x", "response_type": "sing"})))


def test_parser_invalid_citations():
    with pytest.raises(InvalidResponseFieldError):
        ResponseParser().parse(prov_response(json.dumps({"content": "x", "citations": [1, 2]})))


def test_parser_rejects_negative_token_usage():
    bad = ProviderResponse("{\"content\":\"x\"}", "stop", TokenUsage(-1, 0, -1), "m", "mock")
    with pytest.raises(InvalidResponseFieldError):
        ResponseParser().parse(bad)


# --- Execution service ------------------------------------------------------


def test_execute_success():
    out = service(MockLLMProvider(content=VALID_BODY)).execute(req())
    assert out.ok and out.content == "Hello."
    assert out.metadata.succeeded is True and out.metadata.attempts == 1
    assert out.metadata.provider == "mock" and out.metadata.model == "mock-standard"


def test_execute_malformed_returns_empty():
    out = service(MockLLMProvider(content="not json {")).execute(req())
    assert out.is_empty and out.ok is False
    assert "validation" in out.error


def test_execute_timeout_returns_empty():
    out = service(MockLLMProvider(timeout_times=99), max_retries=2).execute(req())
    assert out.is_empty
    assert out.metadata.timed_out is True
    assert out.metadata.attempts == 3               # 1 + 2 retries
    assert "timeout" in out.error


def test_execute_provider_failure_returns_empty():
    out = service(MockLLMProvider(fail_times=99), max_retries=1).execute(req())
    assert out.is_empty and out.metadata.attempts == 2
    assert "provider_error" in out.error


def test_execute_retries_then_succeeds():
    out = service(MockLLMProvider(fail_times=1, content=VALID_BODY), max_retries=2).execute(req())
    assert out.ok and out.metadata.attempts == 2


def test_execute_unknown_provider_returns_empty():
    out = service().execute(req(requested_provider="ghost"))
    assert out.is_empty and "unknown provider" in out.error


def test_empty_response_never_has_fabricated_text():
    out = service(MockLLMProvider(fail_times=99), max_retries=0).execute(req())
    assert out.content == "" and out.confidence is None and out.citations == ()


def test_distress_routes_to_careful_model_end_to_end():
    out = service(MockLLMProvider(content=VALID_BODY)).execute(req(distress=True))
    assert out.metadata.model == "mock-careful"
    assert out.metadata.temperature == D("0.2")


def test_execution_is_deterministic():
    a = service(MockLLMProvider(content=VALID_BODY)).execute(req())
    b = service(MockLLMProvider(content=VALID_BODY)).execute(req())
    assert a == b


# --- the reasoning tier has a fallback, and a dead key is said out loud ------
#
# On 2026-10-22 a revoked Anthropic key took down every reasoning turn in
# production for a day. Ordinary chat was fine: its provider is "auto", a chain
# that tries each healthy provider. The reasoning tier names ONE provider and so
# had nothing behind it -- the deep business questions Ally exists to answer
# were exactly the ones that died, while "hey" worked. Three failures, pinned
# here: no fallback, three pointless retries of a credential that cannot
# recover, and a 401 logged at the same level as ordinary noise.

class _Boom:
    """A provider that always raises. `message` decides whether the service
    should read it as a rejected credential."""

    def __init__(self, message="upstream exploded"):
        self.message = message
        self.calls = 0

    def generate(self, request):
        self.calls += 1
        raise RuntimeError(self.message)


AUTH_401 = "anthropic authentication failed (401) invalid x-api-key"


def tiered(primary, *, default=None, max_retries=2):
    """A service shaped like production: a named reasoning provider, and a
    separate default tier that is itself a failover chain."""
    return build_execution_service(
        {"strong": primary, "auto": default or MockLLMProvider(content=VALID_BODY)},
        router=AIRouter(RoutingPolicy(
            default_provider="auto", default_model="auto-model",
            reasoning_provider="strong", reasoning_model="strong-model",
        )),
        max_retries=max_retries,
    )


def test_a_reasoning_turn_is_answered_by_the_fallback_when_its_provider_is_dead():
    """THE OUTAGE. The founder gets an answer instead of 'I couldn't put
    together a grounded answer'."""
    out = tiered(_Boom(AUTH_401)).execute(req(reasoning_required=True))

    assert out.ok
    assert out.content == "Hello."


def test_the_fallback_is_recorded_as_the_provider_that_answered():
    """A fallback nobody can see in the metadata is a fallback nobody notices
    is quietly carrying production."""
    out = tiered(_Boom(AUTH_401)).execute(req(reasoning_required=True))

    assert out.metadata.provider == "auto"
    assert out.metadata.succeeded is True


def test_a_healthy_reasoning_provider_is_still_the_one_used():
    """The fallback must not become the default by accident -- the stronger
    model is the whole point of the reasoning tier."""
    strong = MockLLMProvider(content=json.dumps(
        {"content": "From the strong model.", "response_type": "answer"}))
    out = tiered(strong).execute(req(reasoning_required=True))

    assert out.ok and out.content == "From the strong model."
    assert out.metadata.provider == "strong"


def test_an_ordinary_turn_gets_no_fallback_because_its_tier_is_already_a_chain():
    boom = _Boom()
    out = build_execution_service(
        {"auto": boom, "strong": MockLLMProvider(content=VALID_BODY)},
        router=AIRouter(RoutingPolicy(default_provider="auto",
                                      reasoning_provider="strong")),
        max_retries=0,
    ).execute(req())

    assert out.is_empty                              # not quietly sent elsewhere
    assert boom.calls == 1


def test_a_caller_who_names_a_provider_is_never_given_a_different_one():
    """`requested_provider` is a specific instruction, not a preference."""
    boom = _Boom()
    out = build_execution_service(
        {"strong": boom, "auto": MockLLMProvider(content=VALID_BODY)},
        router=AIRouter(RoutingPolicy(default_provider="auto",
                                      reasoning_provider="strong")),
        max_retries=0,
    ).execute(req(reasoning_required=True, requested_provider="strong"))

    assert out.is_empty and boom.calls == 1


def test_a_rejected_credential_is_not_retried():
    """Two more attempts with the same dead key cannot help. They only add
    latency to a turn that was always going to fall back."""
    boom = _Boom(AUTH_401)
    tiered(boom, max_retries=2).execute(req(reasoning_required=True))

    assert boom.calls == 1                           # not 3


def test_an_ordinary_provider_error_is_still_retried():
    """The no-retry rule must stay narrow -- a blip is not a bad key."""
    boom = _Boom("upstream 503 try later")
    tiered(boom, max_retries=2).execute(req(reasoning_required=True))

    assert boom.calls == 3                           # 1 + 2 retries


def test_a_rejected_credential_is_logged_at_error_with_the_provider_named(caplog):
    """This surfaced last time as a founder saying chat felt broken. The 401s
    were in the log the whole time, at WARNING, indistinguishable from noise."""
    with caplog.at_level(logging.ERROR, logger="ally"):
        tiered(_Boom(AUTH_401)).execute(req(reasoning_required=True))

    (rec,) = [r for r in caplog.records if "rejected our credentials" in r.message]
    assert rec.levelno == logging.ERROR
    assert rec.provider == "strong"                  # which key to go and replace


def test_both_providers_failing_still_fails_closed_and_names_both():
    out = tiered(_Boom(AUTH_401), default=_Boom("fallback also down"),
                 max_retries=0).execute(req(reasoning_required=True))

    assert out.is_empty
    assert out.content == ""                         # never fabricated text
    assert "401" in out.error and "fallback also down" in out.error


def test_distress_stays_on_the_default_tier_and_needs_no_fallback():
    """Distress overrides reasoning routing, so such a turn is already on the
    chain -- it must not acquire a second one."""
    boom = _Boom()
    out = build_execution_service(
        {"auto": boom, "strong": MockLLMProvider(content=VALID_BODY)},
        router=AIRouter(RoutingPolicy(default_provider="auto",
                                      reasoning_provider="strong")),
        max_retries=0,
    ).execute(req(distress=True, reasoning_required=True))

    assert out.is_empty and boom.calls == 1
