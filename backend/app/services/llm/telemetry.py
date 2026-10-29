"""Per-call LLM telemetry: wrap any provider so every call logs model, tokens,
latency and estimated cost to `llm_call_log`.

Writing the log must NEVER break the call it describes: on a logging error we
swallow and continue. Pricing is reference data (a small per-model map), not the
routing decision -- the task->model decision lives in the DB (see router.py).

THE LOG'S OWN SESSION NEEDS AN IDENTITY. `llm_call_log` carries the
founder-isolation policy (migration d91c6e4b72aa), and the row is written on a
FRESH session which inherits no context from the request. See
`apply_call_log_rls_context` for what that cost us before it existed.
"""

from __future__ import annotations

import dataclasses
import time
from decimal import Decimal

from app.core.logger import logger
from app.models.llm import LLMCallLog
from app.services.llm.base import LLMProvider, LLMProviderError, LLMRequest, LLMResponse

# USD per 1M tokens (input, output). Reference data -- edit when pricing changes.
#
# EVERY RATE HERE IS COPIED FROM THE PROVIDER'S OWN PRICING PAGE, never from a
# comparison site, and `PRICES_CHECKED_ON` below says when that was last done.
# The admin panel shows that date, because a hand-kept price list is the one
# part of its arithmetic that can go wrong while every number still looks fine.
#
# Sonnet 5 was recorded here as $3/$15 on the reasoning that $2/$10 was
# introductory pricing through 2026-08-31 and the list price would resume.
# Anthropic cancelled that increase -- their pricing page now states the $2/$10
# rate "is now the standard price" and "the previously scheduled increase to
# $3/$15 per million input/output tokens on September 1, 2026 will not occur".
# Since Sonnet 5 serves nearly every call Ally makes, the panel had been
# overstating spend by roughly half. Exactly the failure the checked-on date
# exists to surface.
_PRICING: dict[str, tuple[Decimal, Decimal]] = {
    "claude-sonnet-5": (Decimal("2.00"), Decimal("10.00")),
    "claude-opus-5": (Decimal("5.00"), Decimal("25.00")),
    "claude-haiku-4-5": (Decimal("1.00"), Decimal("5.00")),
    "claude-haiku-4-5-20251001": (Decimal("1.00"), Decimal("5.00")),
    # Read off OpenAI's own pricing table on 2026-10-28. A rate from third-party
    # comparison sites was briefly here and removed first: this map is read as a
    # record of PUBLISHED prices, and a figure off an aggregator is
    # indistinguishable in it from one off the provider.
    "gpt-4o-mini": (Decimal("0.15"), Decimal("0.60")),
    # Read off OpenAI's own pricing table on 2026-10-29: $0.20 input, $1.25
    # output, $0.02 cached input. This is daily_quote_selection's routing row,
    # so until now the nightly quote -- one call per founder per night -- was
    # the one job on the spend page showing "no price on file".
    #
    # Its cached-input rate is a TENTH of input ($0.02 against $0.20), which is
    # the default multiplier below, so it needs no entry in the by-model map.
    # Worth stating rather than leaving to be noticed: gpt-4o-mini's is a half,
    # so "OpenAI charges half" is not a rule, it is per model.
    "gpt-5.4-nano": (Decimal("0.20"), Decimal("1.25")),
}

#: When every rate above was last checked against the provider's own pricing
#: page. Surfaced on the admin panel so a reader can judge how much to trust the
#: dollar columns: the token counts beside them are measured, but the money is
#: measured tokens times THIS list, and a stale list is wrong without looking
#: wrong. Update it in the same commit as any rate change -- a date that no
#: longer matches the rates is worse than no date.
#:
#: The audio rate in `_AUDIO_PRICING` carries its own read date in its comment,
#: as gpt-4o-mini does: both were read after this date, and moving this one
#: would claim the Anthropic rates had been re-checked when they had not.
#:
#: Verified 2026-10-26 against platform.claude.com/docs/en/about-claude/pricing:
#: Sonnet 5 $2/$10 (corrected from $3/$15), Haiku 4.5 $1/$5, cache writes 1.25x
#: and cache hits 0.10x of base input, both matching the multipliers below.
PRICES_CHECKED_ON = "2026-10-26"

#: USD per MINUTE of audio, per transcription model.
#:
#: Its own map because speech-to-text is not billed by tokens at all, so it
#: cannot sit in `_PRICING` without the dollars-per-million arithmetic above
#: quietly applying to it.
#:
#: Read off OpenAI's own pricing page (developers.openai.com/api/docs/pricing)
#: on 2026-10-29: "Whisper | Transcription | $0.006 / minute". Same rule as the
#: token rates above -- the provider's own page, never a comparison site.
#:
#: A model with no entry stays absent rather than being guessed at. Unpriced is
#: not free: the call is still recorded with its duration, and the panel shows
#: the minutes with the cost as "not priced" rather than "$0.00", so adding a
#: rate later prices every call already stored.
_AUDIO_PRICING: dict[str, Decimal] = {
    "whisper-1": Decimal("0.006"),
}

_MILLION = Decimal("1000000")
_SECONDS_PER_MINUTE = Decimal("60")

# Prompt caching multipliers, applied to a model's INPUT rate.
#
# Storing a prefix costs more than sending it once; reading it back costs a
# fraction. These are the standard Anthropic ratios for a 5-minute store.
#
# This map is why the cache fields had to reach the cost function before
# caching was switched on anywhere: estimate_cost used to charge the full input
# rate for every prompt token, and vendors report `input_tokens` as the UNCACHED
# remainder only. Left alone, a working cache would have made the prompt look
# smaller while the per-call cost stayed flat, and the saving would have been
# invisible in our own reporting -- the one place we would look to decide
# whether caching had worked.
_CACHE_WRITE_MULTIPLIER = Decimal("1.25")
_CACHE_READ_MULTIPLIER = Decimal("0.10")

#: Cache-read multipliers that are NOT the Anthropic ratio above.
#:
#: Caught while adding gpt-4o-mini: OpenAI's table lists cached input at $0.075
#: against $0.15 input -- HALF the input rate, where Anthropic charges a tenth.
#: Applying 0.10 to every model would have understated a cached OpenAI prompt
#: fivefold. It bites nothing today (OpenAI reports no cache tokens for our
#: traffic), which is exactly why it would have gone unnoticed.
_CACHE_READ_MULTIPLIER_BY_MODEL: dict[str, Decimal] = {
    "gpt-4o-mini": Decimal("0.50"),
}


def cache_read_multiplier(model_id: str) -> Decimal:
    """What a cached input token costs, as a fraction of the input rate."""
    return _CACHE_READ_MULTIPLIER_BY_MODEL.get(model_id, _CACHE_READ_MULTIPLIER)


def estimate_cost(
    model_id: str,
    input_tokens: int | None,
    output_tokens: int | None,
    cache_write_tokens: int | None = None,
    cache_read_tokens: int | None = None,
) -> Decimal | None:
    """Estimated USD for one call, counting cached prompt text at its own rate.

    The cache arguments default to None so every existing caller keeps its
    previous meaning: a provider that does not cache, or has not been taught to
    report it, still gets the plain input+output sum.
    """
    price = _PRICING.get(model_id)
    if price is None or input_tokens is None or output_tokens is None:
        return None
    in_rate, out_rate = price
    total = Decimal(input_tokens) * in_rate + Decimal(output_tokens) * out_rate
    if cache_write_tokens:
        total += Decimal(cache_write_tokens) * in_rate * _CACHE_WRITE_MULTIPLIER
    if cache_read_tokens:
        total += (Decimal(cache_read_tokens) * in_rate
                  * cache_read_multiplier(model_id))
    return total / _MILLION


def audio_rate_per_minute(model_id: str) -> Decimal | None:
    """The published per-minute rate for a transcription model, or None.

    Exposed because the spend page needs to tell "no rate on file" apart from
    "no duration recorded" -- `estimate_audio_cost` returns None for both, and
    they are different things to say on screen.
    """
    return _AUDIO_PRICING.get(model_id)


def estimate_audio_cost(model_id: str, seconds: float | None) -> Decimal | None:
    """Estimated USD for one transcription, or None if it cannot be known.

    None covers both of the ways that happens, because they are the same answer
    to the page: no published rate has been recorded for this model, or the
    provider did not tell us how long the recording was. Either way the honest
    display is "not priced", never 0.
    """
    rate = _AUDIO_PRICING.get(model_id)
    if rate is None or not seconds or seconds <= 0:
        return None
    return Decimal(str(seconds)) / _SECONDS_PER_MINUTE * rate


def apply_call_log_rls_context(session, founder_uuid: str | None) -> None:
    """Give the log's own session an identity the RLS policy will accept.

    WHAT THIS FIXES. `llm_call_log` carries the founder-isolation policy
    (d91c6e4b72aa), whose WITH CHECK is
    `founder_id = get_founder_id() OR app.current_admin`. The row is written on
    a fresh session, which carries no context at all, so on RDS -- where the
    runtime role `ally_app` is subject to RLS -- a call with NO founder failed
    that check and the insert was REFUSED. Not mis-attributed: refused. The
    swallow-and-warn below then hid it, so the only trace was one warning line.
    That silently cost us every row from:

      * the nightly daily-quote sweep (one call per active founder per night),
      * the help bot answering someone who is not signed in,
      * any report rebuilt by the recovery sweep or an admin regeneration.

    THE TRAP THIS ALSO CLOSES. Setting `founder_id` on the row without the
    matching context is refused too -- `founder_id = get_founder_id()` is
    `7 = NULL`, which is NULL, not true. So "just pass the founder id through"
    looks like the fix for attribution and silently keeps dropping the row.
    Both cases are pinned against the real policies in
    tests/test_llm_call_log_rls_pg.py.

    A founder we know gets their OWN context: least privilege, and it is what
    makes that founder_id pass the check. System telemetry with no founder
    takes the admin context, which is what `set_admin_rls_context` exists for
    (see its docstring: a trusted server-initiated job with no founder identity
    to carry).
    """
    from app.db.session import set_admin_rls_context, set_founder_rls_context

    if founder_uuid:
        set_founder_rls_context(session, str(founder_uuid))
    else:
        set_admin_rls_context(session)


class LoggingLLMProvider(LLMProvider):
    """Decorator that records one llm_call_log row per generate() call.

    The log is written in its OWN short-lived session (thread-safe, and correct
    for observability: it persists even if the caller's transaction rolls back,
    and never entangles it). A logging failure is logged and swallowed, never
    raised -- telemetry must never break the call it describes. `session_factory`
    is injectable for tests; production uses SessionLocal.
    """

    def __init__(
        self,
        inner: LLMProvider,
        *,
        task: str,
        provider: str,
        model_id: str,
        founder_id: int | None = None,
        founder_uuid: str | None = None,
        session_id: int | None = None,
        session_factory=None,
    ):
        self._inner = inner
        self._task = task
        self._provider = provider
        self._model_id = model_id
        self._founder_id = founder_id
        self._founder_uuid = founder_uuid
        self._session_id = session_id
        self._session_factory = session_factory

    @property
    def name(self) -> str:  # pragma: no cover - passthrough
        return getattr(self._inner, "name", self._provider)

    def with_founder(self, founder_id: int | None,
                     founder_uuid: str | None) -> "LoggingLLMProvider":
        """The same provider, logging its calls against one founder.

        For a job that serves many founders from one provider. The nightly
        quote sweep builds the provider ONCE on purpose -- constructing it per
        founder means a routing query and an HTTP client per founder, four
        dozen times for a sentence -- and so every row it wrote named nobody.
        This keeps the single build and still says whose call it was.

        BOTH IDS OR NEITHER. The uuid is not decoration: the RLS policy checks
        `founder_id = get_founder_id()`, which resolves from the uuid, so an id
        passed without it means the row is refused rather than stored
        unattributed. See apply_call_log_rls_context.

        The inner provider is SHARED, not copied: it holds the HTTP client and
        is stateless per call.
        """
        return LoggingLLMProvider(
            self._inner,
            task=self._task,
            provider=self._provider,
            model_id=self._model_id,
            founder_id=founder_id,
            founder_uuid=founder_uuid,
            session_id=self._session_id,
            session_factory=self._session_factory,
        )

    async def generate(self, request: LLMRequest) -> LLMResponse:
        start = time.perf_counter()
        try:
            response = await self._inner.generate(request)
        except LLMProviderError as exc:
            # A failed call used to be logged with no attempt count at all, so a
            # call that sent the same prompt four times and gave up looked
            # exactly like one that failed to connect once. The provider carries
            # the counts out on the exception -- see _base._attach_attempts.
            self._log(status="error", latency_ms=self._ms(start), error=str(exc)[:500],
                      attempts=getattr(exc, "attempts", None),
                      wasted_attempts=getattr(exc, "wasted_attempts", None))
            raise
        except Exception as exc:  # unexpected -- still record before re-raising
            self._log(status="error", latency_ms=self._ms(start), error=repr(exc)[:500],
                      attempts=getattr(exc, "attempts", None),
                      wasted_attempts=getattr(exc, "wasted_attempts", None))
            raise
        call_id = self._log(
            status="ok",
            latency_ms=self._ms(start),
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cache_write_tokens=response.usage.cache_write_tokens,
            cache_read_tokens=response.usage.cache_read_tokens,
            # A successful call can still have paid for earlier tries. Taken
            # from the response rather than counted here, because the retry loop
            # this wrapper measures runs one layer below it.
            attempts=getattr(response, "attempts", None),
            wasted_attempts=getattr(response, "wasted_attempts", None),
        )
        # So a caller that cannot USE this reply can say so against this row.
        # dataclasses.replace rather than mutation: LLMResponse is frozen, and
        # the provider layer below has no idea this table exists.
        return dataclasses.replace(response, call_id=call_id) if call_id else response

    @staticmethod
    def _ms(start: float) -> int:
        return int(round((time.perf_counter() - start) * 1000))

    def _log(self, *, status, latency_ms, input_tokens=None, output_tokens=None,
             cache_write_tokens=None, cache_read_tokens=None, error=None,
             attempts=None, wasted_attempts=None) -> int | None:
        """Write one row; return its id, or None if the write did not happen."""
        row = LLMCallLog(
            task=self._task,
            provider=self._provider,
            model_id=self._model_id,
            status=status,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_write_tokens=cache_write_tokens,
            cache_read_tokens=cache_read_tokens,
            attempts=attempts,
            wasted_attempts=wasted_attempts,
            latency_ms=latency_ms,
            estimated_cost_usd=(
                estimate_cost(self._model_id, input_tokens, output_tokens,
                              cache_write_tokens, cache_read_tokens)
                if status == "ok" else None
            ),
            founder_id=self._founder_id,
            session_id=self._session_id,
            error=error,
        )
        factory = self._session_factory
        if factory is None:
            from app.db.session import SessionLocal  # lazy: own short-lived session
            factory = SessionLocal
        try:
            session = factory()
            try:
                apply_call_log_rls_context(session, self._founder_uuid)
                session.add(row)
                session.commit()
                return getattr(row, "call_id", None)
            finally:
                closer = getattr(session, "close", None)
                if callable(closer):
                    closer()
        except Exception as exc:  # telemetry must never break the call
            logger.warning("llm_call_log write failed (ignored)", exc_info=exc)
        return None


#: Why a reply we were billed for could not be used. Short, fixed vocabulary so
#: the spend report can group by it -- free text would give one bucket per
#: founder.
UNUSABLE_NOT_JSON = "not_json"            # the reply was not a JSON object
UNUSABLE_MISSING_FIELDS = "missing_fields"  # parsed, but not the shape we need
UNUSABLE_EMPTY = "empty"                  # no usable text came back at all
UNUSABLE_OFF_LIST = "off_list"            # answered with something not offered


def mark_unusable(response, reason: str, *, session_factory=None) -> None:
    """Record that this call was paid for and its reply could not be used.

    `status` stays 'ok' and the cost stays recorded, because both are true: the
    vendor answered and we were billed. What was missing is that the caller
    then fell back and the founder got the deterministic path -- so the spend
    report counted the money as well spent.

    Never raises and never retries. This is bookkeeping about a call that has
    already returned; failing here must not cost the caller its answer, and a
    missing `call_id` (an unwrapped provider, a telemetry write that failed)
    simply means there is no row to annotate.
    """
    call_id = getattr(response, "call_id", None)
    if not call_id:
        return
    factory = session_factory
    if factory is None:
        from app.db.session import SessionLocal
        factory = SessionLocal
    try:
        session = factory()
        try:
            session.query(LLMCallLog).filter(
                LLMCallLog.call_id == call_id
            ).update({"unusable_reason": reason[:60]})
            session.commit()
        finally:
            closer = getattr(session, "close", None)
            if callable(closer):
                closer()
    except Exception as exc:  # bookkeeping must never break the caller
        logger.warning("llm_call_log unusable mark failed (ignored)", exc_info=exc)
