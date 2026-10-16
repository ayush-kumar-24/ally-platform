"""Anthropic Messages adapter.

Anthropic separates the system prompt from the conversation and requires
max_tokens, so this adapter lifts system messages into the top-level `system`
field and supplies a default max_tokens when the request omits one.
"""

from __future__ import annotations

from app.core.config import settings
from app.services.llm.base import LLMRequest, LLMResponse, LLMRole, LLMUsage
from app.services.llm.providers._base import BaseHTTPLLMProvider
from app.services.llm.registry import register_provider

_DEFAULT_MODEL = "claude-haiku-4-5-20251001"
_DEFAULT_MAX_TOKENS = 1024

# Below this, do not ask for the system prompt to be cached.
#
# A prefix shorter than the model's minimum is simply not cached -- no error,
# no charge, nothing happens -- so the flag is harmless on short prompts. The
# threshold is here to keep intent honest rather than to prevent a failure: the
# tasks that pay for caching are the ones sending a large fixed rubric every
# call (question selection sends roughly 1,800 tokens of unchanging
# instructions, about two thirds of its prompt), and a short system line that
# happened to clear a vendor minimum would be paying the store premium for a
# prefix nothing reuses. ~4 chars per token, deliberately above the largest
# current minimum.
_CACHE_SYSTEM_MIN_CHARS = 4000


class AnthropicLLMProvider(BaseHTTPLLMProvider):
    name = "anthropic"

    @classmethod
    def from_settings(cls) -> "AnthropicLLMProvider":
        return cls(
            api_key=settings.ANTHROPIC_API_KEY,
            model=settings.LLM_MODEL or _DEFAULT_MODEL,
            base_url=settings.ANTHROPIC_BASE_URL,
            timeout=settings.PROVIDER_TIMEOUT_SECONDS,
            max_retries=settings.PROVIDER_MAX_RETRIES,
            backoff=settings.PROVIDER_BACKOFF_SECONDS,
        )

    def _endpoint(self) -> str:
        return f"{self.base_url}/v1/messages"

    def _headers(self) -> dict:
        return {
            "x-api-key": self.api_key,
            "anthropic-version": settings.ANTHROPIC_VERSION,
            "content-type": "application/json",
        }

    def _build_payload(self, request: LLMRequest) -> dict:
        system_text = "\n\n".join(
            m.content for m in request.messages if m.role == LLMRole.SYSTEM
        )
        conversation = [
            {"role": m.role.value, "content": m.content}
            for m in request.messages
            if m.role in (LLMRole.USER, LLMRole.ASSISTANT)
        ]
        payload: dict = {
            "model": self.model,
            "max_tokens": request.max_tokens or _DEFAULT_MAX_TOKENS,
            "messages": conversation,
            # No sampling params: current Claude models (Sonnet 5 / Opus 5 / 4.7+)
            # reject a non-default `temperature`/`top_p`/`top_k` with a 400, and the
            # classifier requests temperature=0. Determinism now comes from the task
            # shape, not sampling. Thinking is disabled: this is a fast, high-volume
            # Green/Amber/Red classifier returning a small JSON object -- adaptive
            # thinking (on by default on the 5-series) would add latency and cost and
            # compete with max_tokens for the response budget.
            "thinking": {"type": "disabled"},
        }
        if system_text:
            payload["system"] = self._system_field(system_text)
        return payload

    @staticmethod
    def _system_field(system_text: str):
        """The `system` field, asking for a cache store when it is worth one.

        Caching is a prefix match over tools -> system -> messages, so it pays
        only where the leading bytes are identical call to call. That is exactly
        the shape our reasoning prompts already have: a fixed rubric in the
        system message, and everything that varies -- the founder's answer, the
        recent history, the candidate questions -- in the user message after it.
        Nothing had to be reordered to earn this.

        A plain string stays a plain string below the threshold, so short
        prompts are sent exactly as before.
        """
        if len(system_text) < _CACHE_SYSTEM_MIN_CHARS:
            return system_text
        return [{
            "type": "text",
            "text": system_text,
            "cache_control": {"type": "ephemeral"},
        }]

    def _parse(self, data: dict, request: LLMRequest) -> LLMResponse:
        blocks = data.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        usage = data.get("usage") or {}
        return LLMResponse(
            text=text,
            model=data.get("model", self.model),
            provider=self.name,
            usage=LLMUsage(
                # `input_tokens` from Anthropic is the UNCACHED remainder: with
                # a cache hit it drops sharply and the difference reappears
                # under cache_read. Keeping both is what lets us tell a working
                # cache from a shrinking prompt.
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                cache_write_tokens=usage.get("cache_creation_input_tokens"),
                cache_read_tokens=usage.get("cache_read_input_tokens"),
            ),
            raw=None,
        )


register_provider("anthropic", AnthropicLLMProvider.from_settings)
