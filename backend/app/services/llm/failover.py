"""A second provider behind the reasoning tier, for when the first one is gone.

WHY THIS EXISTS. On 2026-10-22 one revoked Anthropic key took down every
reasoning call in the product for a day -- answer interpretation, distress
detection, archetype assignment, stage inference, Founder DNA reads, action
plans -- while ordinary chat carried on untouched. Chat survived because its
default tier is a failover chain; the reasoning tier names ONE provider per
task (`model_task_routing`) and had nothing behind it. The deep business
questions Ally exists to answer were exactly the ones that died, and nothing
on any page said so.

The chat side already fixed its half of this (see `RoutingDecision`'s
`fallback_provider` and execution/service.py: "a slightly weaker answer beats
'I couldn't put together a grounded answer'"). This is the same idea for the
reasoning side, where the blast radius was larger.

OFF UNLESS CONFIGURED. With no `LLM_FALLBACK_PROVIDER` set, `provider_for_task`
does not build one of these and behaviour is byte-for-byte what it was. Turning
it on changes which vendor serves real traffic and what it costs, which is a
decision to make deliberately rather than inherit from a default.

BOTH ATTEMPTS ARE LOGGED, SEPARATELY. The primary and the backup each arrive
here already wrapped in their own `LoggingLLMProvider`, so a failed primary
writes its error row and a successful backup writes its own ok row against the
real model that served it. That matters more than it sounds: a failover that
logged only the final outcome would turn a broken primary into a silent
success, which is the exact failure mode -- quiet degradation nobody can see --
that this and the AI spend page's failure breakdown were built to end. The
spend page will show the primary failing and the backup paying for it.

WHAT IT DOES NOT CATCH. Only `LLMProviderError` (the provider was reached and
could not answer) and `LLMConfigurationError` (it could not be built at all --
a missing key). A `TypeError` from our own code is a bug, and retrying a bug on
a second vendor just bills twice for the same crash.
"""

from __future__ import annotations

from app.core.logger import logger
from app.services.llm.base import (
    LLMConfigurationError,
    LLMProvider,
    LLMProviderError,
    LLMRequest,
    LLMResponse,
)

#: The failures worth trying a second vendor for.
_FAILOVER_ON = (LLMProviderError, LLMConfigurationError)


class FailoverLLMProvider(LLMProvider):
    """Try `primary`; if it cannot answer at all, try `backup` once.

    Not a retry loop -- each wrapped provider already retries a busy vendor up
    to four times on its own (providers/_base.py). By the time an exception
    reaches here the first vendor has had every chance it is getting, and the
    only thing left worth doing is asking somebody else.
    """

    def __init__(self, primary: LLMProvider, backup: LLMProvider) -> None:
        self._primary = primary
        self._backup = backup

    @property
    def name(self) -> str:
        """The PRIMARY's name, not a composite.

        Callers use this for logging and for routing decisions, and a name like
        "anthropic+openai" would mean nothing to either. Which vendor actually
        served a given call is recorded per row by the two LoggingLLMProviders
        inside, which is the honest place for it.
        """
        return self._primary.name

    def with_founder(self, founder_id: int | None,
                     founder_uuid: str | None) -> "FailoverLLMProvider":
        """Name the founder on BOTH legs.

        Missing this would be a silent data bug rather than a crash: the
        backup's telemetry row would be written with no founder, the RLS policy
        on `llm_call_log` would refuse the insert, and the failover calls --
        the ones worth seeing -- would be the only ones absent from the spend
        page. See apply_call_log_rls_context.
        """
        return FailoverLLMProvider(
            _with_founder(self._primary, founder_id, founder_uuid),
            _with_founder(self._backup, founder_id, founder_uuid),
        )

    async def generate(self, request: LLMRequest) -> LLMResponse:
        try:
            return await self._primary.generate(request)
        except _FAILOVER_ON as primary_exc:
            logger.warning(
                "reasoning provider unusable; trying the backup",
                extra={"provider": self._primary.name,
                       "backup": self._backup.name,
                       "error": str(primary_exc)[:200]},
            )
            try:
                return await self._backup.generate(request)
            except _FAILOVER_ON as backup_exc:
                # Both named in one message, the same shape chat's fallback
                # uses. A caller that only ever saw the backup's error would be
                # told the wrong vendor was broken, and the primary's failure --
                # the one to act on -- would be the part that went missing.
                raise LLMProviderError(
                    f"{self._primary.name}: {primary_exc}; "
                    f"backup {self._backup.name}: {backup_exc}"
                ) from primary_exc


def _with_founder(provider: LLMProvider, founder_id: int | None,
                  founder_uuid: str | None) -> LLMProvider:
    """`with_founder` where the provider has one, unchanged where it does not.

    Only `LoggingLLMProvider` carries founder identity; a bare adapter has no
    such method and needs none. Checked rather than assumed so this keeps
    working if a provider is ever handed in unwrapped.
    """
    hook = getattr(provider, "with_founder", None)
    return hook(founder_id, founder_uuid) if callable(hook) else provider
