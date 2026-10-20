"""Provider-agnostic LLM interface.

The reasoning layer must not depend on any single vendor. Everything above this
module talks to `LLMProvider`; concrete adapters for OpenAI / Anthropic / Gemini
/ etc. are registered separately (see registry.py) and selected by configuration
at runtime. No provider is imported or referenced here.

This module defines the contract and the transport types only -- it contains no
network code and no engine logic.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from enum import Enum


class LLMRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


@dataclass(frozen=True)
class LLMMessage:
    role: LLMRole
    content: str


@dataclass(frozen=True)
class LLMRequest:
    """A single completion request, expressed in provider-neutral terms.

    `response_format` is an optional hint (e.g. {"type": "json_object"}); adapters
    map it to whatever their vendor calls the equivalent, or ignore it. Keeping it
    a plain dict avoids leaking any vendor's schema into the interface.
    """

    messages: tuple[LLMMessage, ...]
    temperature: float = 0.0
    max_tokens: int | None = None
    response_format: dict | None = None
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class LLMUsage:
    """Token counts for one call.

    `cache_write_tokens` and `cache_read_tokens` are the prompt-caching halves:
    text billed at a premium the first time it is stored, and text served from
    the store afterwards at a fraction of the input rate. Both are None on
    providers that do not cache, and 0 when a provider that does cache stored or
    read nothing -- a distinction worth keeping, because "this provider cannot
    cache" and "caching is on and missing every time" need different fixes.

    `input_tokens` counts only the uncached remainder, which is what every
    vendor reports. Summing it alone therefore UNDERSTATES the prompt once
    caching is on; add the cache fields when reporting prompt size.
    """

    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_write_tokens: int | None = None
    cache_read_tokens: int | None = None


@dataclass(frozen=True)
class LLMResponse:
    """One completion, plus what it took to get it.

    `attempts` and `wasted_attempts` exist because the retry loop was invisible
    to our own spend reporting. One `generate()` can send the same prompt up to
    four times, and the telemetry wrapper sits OUTSIDE that loop -- so it wrote
    one row per CALL and we counted one call's tokens no matter how many times
    the prompt was actually sent and paid for.

    `attempts` is how many HTTP requests this call made (1 when nothing went
    wrong). `wasted_attempts` is the subset the vendor answered with a 200 and a
    body we could not use -- those we were billed for and threw away, which is
    the only part of the retry loop that definitely costs money. A retry after a
    timeout, a 429 or a 5xx processed nothing and is not counted here.
    """

    text: str
    model: str
    provider: str
    usage: LLMUsage = field(default_factory=LLMUsage)
    raw: dict | None = None
    attempts: int = 1
    wasted_attempts: int = 0
    #: The telemetry row this call wrote, when telemetry is wrapped around the
    #: provider. Carried so a caller that cannot USE the reply can say so
    #: against the same row -- see telemetry.mark_unusable. None when the
    #: provider is unwrapped (tests, direct construction), which callers must
    #: tolerate: a missing id means the call was not logged, not that it failed.
    call_id: int | None = None


class LLMError(Exception):
    """Base class for provider-layer failures."""


class LLMConfigurationError(LLMError):
    """No provider is configured, or a required setting/credential is missing."""


class LLMProviderError(LLMError):
    """The provider was reached but the call failed (rate limit, upstream error,
    malformed response). Adapters wrap vendor exceptions in this so callers never
    catch vendor-specific types."""


class LLMProvider(abc.ABC):
    """The single contract every vendor adapter implements.

    Adapters are constructed with their own credentials/config and expose exactly
    one capability the reasoning layer needs: turn a request into a response.
    Kept async because every real provider call is I/O-bound network work.
    """

    #: Stable identifier used in configuration and logging, e.g. "anthropic".
    name: str

    @abc.abstractmethod
    async def generate(self, request: LLMRequest) -> LLMResponse:
        """Run one completion. Must raise LLMProviderError on any upstream
        failure and LLMConfigurationError on missing configuration."""
        raise NotImplementedError
