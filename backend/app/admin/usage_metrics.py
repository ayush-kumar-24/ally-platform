"""What founders consumed, and whether we charged them for it.

THE PAGE USED TO READ THE WRONG TABLE. `daily_token_usage` is written from
exactly two lines in the whole codebase, both in the chat endpoint. The
diagnosis, the reports, the reasoning engines and the daily quote never touch
it, so "tokens this month" was a fraction of what founders actually used -- and
the page gave no sign of it.

THE TWO TABLES HAVE DIFFERENT JOBS, which is why the fix is to read the other
one rather than to write more to this one:

  daily_token_usage   a LIMITER. Its rows are daily but the ceiling they back
                      is WEEKLY -- the gate sums Monday to Sunday (see
                      app/plans/service.py). Scoped by `source`. Pouring
                      diagnosis and report tokens into it
                      would spend founders' chat allowance on work they did not
                      do in chat, and lock people out of chat for using Ally.
                      Left exactly as it is.
  llm_call_log        the LEDGER. One row per call, every call, with the founder
                      on it. This is what consumption means, so this is what the
                      page reads.

NO DOLLARS OF OUR OWN ARITHMETIC. This page used to price tokens at one blended
rate from an environment variable -- $0.002 per 1,000, the same for every model,
with no input/output split. That figure disagreed with the AI spend page, which
prices per model from published rates, and two screens disagreeing about money
is how people come to trust neither. Cost per founder here is the SUM of the
per-call estimate telemetry already stored on each row, so there is one pricing
implementation in the codebase and this page is not a second opinion.

CALLS WITH NO FOUNDER ARE REAL AND BELONG TO NOBODY. `founder_id` is nullable:
system work (the daily quote) runs without a founder. Those tokens are neither
dropped nor spread across founders -- they are reported on their own, because
either of the alternatives is a quiet lie about who used what.

VOICE IS COUNTED IN MINUTES, SO IT IS COUNTED SEPARATELY. A transcription is a
paid AI call with no tokens at all -- it is billed per minute of audio. Folding
those rows into the token figures would drag "average tokens per call" toward
zero in proportion to how much founders talk rather than type, which is a real
number made meaningless by mixing two units. They have their own count and
their own minutes, and are excluded from the token aggregates by task name.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

from app.admin.errors import AdminDataUnavailableError
from app.core.logger import logger
from app.services.voice.telemetry import VOICE_TASK


def _utc_day_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


@dataclass(frozen=True)
class UsageSummary:
    """One founder's consumption, or everyone's when founder_id is None."""

    founder_id: int | None
    window_days: int
    tokens_today: int
    tokens_period: int
    calls_today: int
    calls_period: int
    #: Tokens divided by calls over the SAME rows. The old page divided
    #: chat-only tokens by every credit charge, which is arithmetic on two
    #: different sets.
    avg_tokens_per_call: float
    credits_remaining: int | None
    #: What we paid, summed from the per-call estimate. Spans BOTH units: this
    #: is money, and a minute of audio costs money the same way a thousand
    #: tokens do.
    cost_usd: float
    #: Calls with no price on file, so their cost is NOT in `cost_usd`. Counted
    #: across both units for the same reason -- a founder who talks has an
    #: unpriced part to their bill, and `cost_usd` must not be shown as their
    #: whole cost while that is true.
    calls_without_cost: int
    #: Delivered but never charged, because metering failed after the reply was
    #: already produced. A different table and still the right one to read.
    unbilled_tokens: int = 0
    unbilled_credits: int = 0
    #: Usage that belongs to no founder -- system work with no founder in
    #: context. Only meaningful system-wide, so None on a single founder.
    unattributed_calls: int | None = None
    unattributed_tokens: int | None = None
    #: Voice typing: clips transcribed, and how long they were. Not in any of
    #: the figures above -- see this module's docstring. The cost is not in
    #: `cost_usd` either, because no published per-minute rate is on file yet
    #: (telemetry._AUDIO_PRICING), so pricing it would be a guess.
    voice_calls: int = 0
    voice_seconds: float = 0.0


class UsageMetricsService:
    """Read-only aggregations over the per-call log.

    A failed query raises AdminDataUnavailableError rather than reading as 0. It
    used to degrade to zero, which made a broken query indistinguishable from
    "no usage" -- including "Nothing unbilled", which is a claim someone acts
    on. A genuinely empty table still sums to 0 through coalesce().
    """

    def __init__(self, db, *, clock=None):
        self.db = db
        self._now = clock or (lambda: datetime.now(timezone.utc))

    # --- helpers ----------------------------------------------------------

    def _fail(self, exc: Exception):
        self.db.rollback()
        logger.warning("admin usage metrics query failed", exc_info=exc)
        raise AdminDataUnavailableError("usage data") from exc

    def _rows(self, sql: str, params: dict) -> list[dict]:
        try:
            return [dict(r) for r in
                    self.db.execute(text(sql), params).mappings().all()]
        except Exception as exc:
            self._fail(exc)
        return []                                   # pragma: no cover

    def _one(self, sql: str, params: dict) -> dict:
        rows = self._rows(sql, params)
        return rows[0] if rows else {}

    def _scope(self, founder_id: int | None) -> tuple[str, dict]:
        """Founder filter for the call log.

        A founder tab must not pick up unattributed system calls, so this is an
        equality test and never `is null or = :fid`.
        """
        if founder_id is None:
            return "", {}
        return " and founder_id = :fid", {"fid": founder_id}

    #: Keeps transcriptions out of the token aggregates. By task name rather
    #: than by "has no tokens", because a text call that errored before the
    #: vendor answered also has no tokens and genuinely belongs in the token
    #: population at zero.
    _TEXT_ONLY = " and task <> :voice_task"

    # --- the numbers ------------------------------------------------------

    def summary(self, founder_id: int | None = None, *, days: int = 30) -> UsageSummary:
        today = _utc_day_start()
        since = today - timedelta(days=days - 1)
        scope, params = self._scope(founder_id)

        # ONE statement for the window, so every figure on the page counts the
        # same rows. Separate queries drifted apart on the old page: "calls" and
        # "tokens" came from different tables with different filters.
        #
        # Voice is filtered INSIDE it rather than by a second query, for the
        # same reason: tokens and calls are text-only (a transcription has no
        # tokens, and counting it would drag the average toward zero), minutes
        # are voice-only, and MONEY SPANS BOTH -- it is what we paid, whatever
        # the unit. All three from one population, one window, one pass.
        totals = self._one(
            "select"
            " coalesce(sum(case when task <> :voice_task then"
            "   coalesce(input_tokens, 0) + coalesce(output_tokens, 0)"
            "   + coalesce(cache_read_tokens, 0) + coalesce(cache_write_tokens, 0)"
            "   else 0 end), 0) as tokens,"
            " sum(case when task <> :voice_task then 1 else 0 end) as calls,"
            " coalesce(sum(estimated_cost_usd), 0) as cost,"
            " sum(case when estimated_cost_usd is null then 1 else 0 end)"
            "   as calls_without_cost,"
            " sum(case when task = :voice_task then 1 else 0 end) as voice_calls,"
            " coalesce(sum(case when task = :voice_task then audio_seconds"
            "   else 0 end), 0) as voice_seconds"
            " from llm_call_log"
            " where created_at >= :since and status = 'ok'" + scope,
            {"since": since, "voice_task": VOICE_TASK, **params},
        )

        today_totals = self._one(
            "select"
            " coalesce(sum(coalesce(input_tokens, 0) + coalesce(output_tokens, 0)"
            "   + coalesce(cache_read_tokens, 0) + coalesce(cache_write_tokens, 0)), 0)"
            "   as tokens,"
            " count(*) as calls"
            " from llm_call_log"
            " where created_at >= :today and status = 'ok'"
            + scope + self._TEXT_ONLY,
            {"today": today, "voice_task": VOICE_TASK, **params},
        )

        tokens_period = int(totals.get("tokens") or 0)
        calls_period = int(totals.get("calls") or 0)

        credits_remaining = None
        if founder_id is not None:
            row = self._one(
                "select coalesce(credits_balance, 0) as credits"
                " from founders where founder_id = :fid",
                {"fid": founder_id},
            )
            credits_remaining = int(row.get("credits") or 0)

        unbilled = self._one(
            "select coalesce(sum(tokens), 0) as tokens,"
            " coalesce(sum(credits_owed), 0) as credits"
            " from unbilled_usage where resolved = false"
            + (" and founder_id = :fid" if founder_id is not None else ""),
            dict(params),
        )

        unattributed_calls = unattributed_tokens = None
        if founder_id is None:
            # System work with no founder in context. Reported on its own: the
            # alternatives are dropping it (understating what Ally used) or
            # spreading it over founders (charging people for work they did not
            # do).
            row = self._one(
                "select count(*) as calls,"
                " coalesce(sum(coalesce(input_tokens, 0) + coalesce(output_tokens, 0)"
                "   + coalesce(cache_read_tokens, 0) + coalesce(cache_write_tokens, 0)), 0)"
                "   as tokens"
                " from llm_call_log"
                " where created_at >= :since and status = 'ok'"
                "   and founder_id is null and task <> :voice_task",
                {"since": since, "voice_task": VOICE_TASK},
            )
            unattributed_calls = int(row.get("calls") or 0)
            unattributed_tokens = int(row.get("tokens") or 0)

        return UsageSummary(
            founder_id=founder_id,
            window_days=days,
            tokens_today=int(today_totals.get("tokens") or 0),
            tokens_period=tokens_period,
            calls_today=int(today_totals.get("calls") or 0),
            calls_period=calls_period,
            avg_tokens_per_call=(round(tokens_period / calls_period, 1)
                                 if calls_period else 0.0),
            credits_remaining=credits_remaining,
            cost_usd=float(round(float(totals.get("cost") or 0), 6)),
            calls_without_cost=int(totals.get("calls_without_cost") or 0),
            unbilled_tokens=int(unbilled.get("tokens") or 0),
            unbilled_credits=int(unbilled.get("credits") or 0),
            unattributed_calls=unattributed_calls,
            unattributed_tokens=unattributed_tokens,
            voice_calls=int(totals.get("voice_calls") or 0),
            voice_seconds=float(totals.get("voice_seconds") or 0),
        )

    def daily_series(self, founder_id: int | None = None, *,
                     days: int = 30) -> list[dict]:
        """Tokens and calls per day, oldest first, with no gaps.

        `date(created_at)` rather than `cast(created_at as date)`: CAST to DATE
        has NUMERIC affinity in SQLite and returns the leading number, so the
        keys never match and every day reads as zero -- while Postgres handles
        it fine, which is the dangerous part.
        """
        today = _utc_day_start()
        since = today - timedelta(days=days - 1)
        scope, params = self._scope(founder_id)

        rows = self._rows(
            "select date(created_at) as day,"
            " coalesce(sum(coalesce(input_tokens, 0) + coalesce(output_tokens, 0)"
            "   + coalesce(cache_read_tokens, 0) + coalesce(cache_write_tokens, 0)), 0)"
            "   as tokens,"
            " count(*) as calls"
            " from llm_call_log"
            " where created_at >= :since and status = 'ok'"
            + scope + self._TEXT_ONLY +
            " group by date(created_at)",
            {"since": since, "voice_task": VOICE_TASK, **params},
        )

        by_day: dict[date, tuple[int, int]] = {}
        for r in rows:
            day = _as_date(r.get("day"))
            if day is not None:
                by_day[day] = (int(r.get("tokens") or 0), int(r.get("calls") or 0))

        # Quiet days included as zero, so a chart cannot draw a straight line
        # across a week nobody used Ally and imply steady consumption.
        out: list[dict] = []
        day = since.date()
        last = today.date()
        while day <= last:
            tokens, calls = by_day.get(day, (0, 0))
            out.append({"date": day.isoformat(), "tokens": tokens, "calls": calls})
            day += timedelta(days=1)
        return out

    def top_consumers(self, *, limit: int = 10, days: int = 30) -> list[dict]:
        """Heaviest founders in the window -- where cost and abuse both show up.

        Unattributed calls are excluded by the `is not null` test rather than
        grouped under a null founder, which would render as a nameless row that
        looks like a bug. They are reported by `summary()` instead.
        """
        today = _utc_day_start()
        since = today - timedelta(days=days - 1)

        rows = self._rows(
            "select l.founder_id,"
            " coalesce(sum(case when l.task <> :voice_task then"
            "   coalesce(l.input_tokens, 0) + coalesce(l.output_tokens, 0)"
            "   + coalesce(l.cache_read_tokens, 0) + coalesce(l.cache_write_tokens, 0)"
            "   else 0 end), 0) as tokens,"
            " sum(case when l.task <> :voice_task then 1 else 0 end) as calls,"
            " coalesce(sum(l.estimated_cost_usd), 0) as cost,"
            " sum(case when l.estimated_cost_usd is null then 1 else 0 end)"
            "   as calls_without_cost,"
            " sum(case when l.task = :voice_task then 1 else 0 end) as voice_calls,"
            " coalesce(sum(case when l.task = :voice_task"
            "       then l.audio_seconds else 0 end), 0) as voice_seconds,"
            " f.full_name, f.email, f.plan_type"
            " from llm_call_log l"
            " join founders f on f.founder_id = l.founder_id"
            " where l.created_at >= :since and l.status = 'ok'"
            "   and l.founder_id is not null"
            " group by l.founder_id, f.full_name, f.email, f.plan_type"
            " order by tokens desc"
            " limit :lim",
            {"since": since, "lim": limit, "voice_task": VOICE_TASK},
        )

        return [{
            "founder_id": r["founder_id"],
            "full_name": r.get("full_name"),
            "email": r.get("email"),
            "plan_type": r.get("plan_type"),
            "tokens": int(r.get("tokens") or 0),
            "calls": int(r.get("calls") or 0),
            "cost_usd": float(round(float(r.get("cost") or 0), 6)),
            "voice_calls": int(r.get("voice_calls") or 0),
            "voice_seconds": float(r.get("voice_seconds") or 0),
            # True when every call this founder made had a price on file, so
            # the cost beside their name is their whole cost and not part of
            # it. Voice counts here: a founder who talks has an unpriced part
            # to their bill until an audio rate is on file, and showing the
            # text-only figure as their total would be the half-truth this
            # flag exists to prevent.
            "cost_complete": int(r.get("calls_without_cost") or 0) == 0,
        } for r in rows]


def _as_date(value) -> date | None:
    """A grouped day, whatever the driver returned for it.

    Postgres gives a date, SQLite a string. Normalised where rows become
    objects, as admin/llm_spend.py and admin/provider_spend.py both do.
    """
    if value is None or (isinstance(value, date) and not isinstance(value, datetime)):
        return value
    if isinstance(value, datetime):
        return value.date()
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        logger.warning("usage metrics: undatable day value %r", value)
        return None
