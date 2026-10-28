"""What founders consumed, and whether we charged them for it.

THE PAGE USED TO READ THE WRONG TABLE. `daily_token_usage` is written from
exactly two lines in the whole codebase, both in the chat endpoint. The
diagnosis, the reports, the reasoning engines and the daily quote never touch
it, so "tokens this month" was a fraction of what founders actually used -- and
the page gave no sign of it.

THE TWO TABLES HAVE DIFFERENT JOBS, which is why the fix is to read the other
one rather than to write more to this one:

  daily_token_usage   a LIMITER. It backs the per-day chat ceiling, scoped by
                      `source`. Pouring diagnosis and report tokens into it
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
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

from app.admin.errors import AdminDataUnavailableError
from app.core.logger import logger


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
    #: What those calls cost us, summed from the per-call estimate.
    cost_usd: float
    #: Calls whose model has no published price, so their cost is NOT in
    #: `cost_usd`. Reported so the figure can be shown as incomplete rather
    #: than as a total.
    calls_without_cost: int
    #: Delivered but never charged, because metering failed after the reply was
    #: already produced. A different table and still the right one to read.
    unbilled_tokens: int = 0
    unbilled_credits: int = 0
    #: Usage that belongs to no founder -- system work with no founder in
    #: context. Only meaningful system-wide, so None on a single founder.
    unattributed_calls: int | None = None
    unattributed_tokens: int | None = None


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

    # --- the numbers ------------------------------------------------------

    def summary(self, founder_id: int | None = None, *, days: int = 30) -> UsageSummary:
        today = _utc_day_start()
        since = today - timedelta(days=days - 1)
        scope, params = self._scope(founder_id)

        # One statement for the window, so every figure on the page counts the
        # same rows. Separate queries drifted apart on the old page: "calls" and
        # "tokens" came from different tables with different filters.
        totals = self._one(
            "select"
            " coalesce(sum(coalesce(input_tokens, 0) + coalesce(output_tokens, 0)"
            "   + coalesce(cache_read_tokens, 0) + coalesce(cache_write_tokens, 0)), 0)"
            "   as tokens,"
            " count(*) as calls,"
            " coalesce(sum(estimated_cost_usd), 0) as cost,"
            " sum(case when estimated_cost_usd is null then 1 else 0 end)"
            "   as calls_without_cost"
            " from llm_call_log"
            " where created_at >= :since and status = 'ok'" + scope,
            {"since": since, **params},
        )

        today_totals = self._one(
            "select"
            " coalesce(sum(coalesce(input_tokens, 0) + coalesce(output_tokens, 0)"
            "   + coalesce(cache_read_tokens, 0) + coalesce(cache_write_tokens, 0)), 0)"
            "   as tokens,"
            " count(*) as calls"
            " from llm_call_log"
            " where created_at >= :today and status = 'ok'" + scope,
            {"today": today, **params},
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
                "   and founder_id is null",
                {"since": since},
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
            " where created_at >= :since and status = 'ok'" + scope +
            " group by date(created_at)",
            {"since": since, **params},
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
            " coalesce(sum(coalesce(l.input_tokens, 0) + coalesce(l.output_tokens, 0)"
            "   + coalesce(l.cache_read_tokens, 0) + coalesce(l.cache_write_tokens, 0)), 0)"
            "   as tokens,"
            " count(*) as calls,"
            " coalesce(sum(l.estimated_cost_usd), 0) as cost,"
            " sum(case when l.estimated_cost_usd is null then 1 else 0 end)"
            "   as calls_without_cost,"
            " f.full_name, f.email, f.plan_type"
            " from llm_call_log l"
            " join founders f on f.founder_id = l.founder_id"
            " where l.created_at >= :since and l.status = 'ok'"
            "   and l.founder_id is not null"
            " group by l.founder_id, f.full_name, f.email, f.plan_type"
            " order by tokens desc"
            " limit :lim",
            {"since": since, "lim": limit},
        )

        return [{
            "founder_id": r["founder_id"],
            "full_name": r.get("full_name"),
            "email": r.get("email"),
            "plan_type": r.get("plan_type"),
            "tokens": int(r.get("tokens") or 0),
            "calls": int(r.get("calls") or 0),
            "cost_usd": float(round(float(r.get("cost") or 0), 6)),
            # True when every call this founder made had a priced model, so the
            # cost beside their name is their whole cost and not part of it.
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
