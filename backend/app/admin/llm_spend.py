"""What we spend on the model, per job, read from `llm_call_log`.

WHY THIS EXISTS. Everything the cost work measures -- the 43% prompt-caching
saving, how many times a prompt was actually sent, how much we paid for replies
we could not use -- lands in one table and was visible nowhere. Seeing it meant
having database access and running scripts/diagnostics/llm_spend.sql by hand,
which put one person between the team and their own numbers.

HOW IT DIFFERS FROM THE USAGE PAGE. admin/usage_metrics.py reads the daily
token meter and multiplies by one blended rate. This reads the per-call log:
real per-model token counts, the cache columns, and the retry counters. Two
different questions -- "how much has this founder consumed" and "what is the
model costing us, per job" -- so two different pages.

IT IS STILL AN ESTIMATE, AND THE PAGE SAYS SO. The dollars here are our own
arithmetic over a price list kept in telemetry.py, not an invoice. The real
bill is on the Cost page in the Anthropic Console. When the two disagree the
Console is right and we are wrong, and anyone deciding anything about money
should use it. This page is for finding where the money GOES, which the invoice
cannot tell you -- it does not know what a "next question" call is.

NULL IS NOT ZERO. attempts, wasted_attempts and unusable_reason only exist for
calls made after each shipped. A blank reads as "never measured", and the
counts below report it that way rather than claiming a clean bill of health for
traffic nobody was counting.

ONE WORD, ONE POPULATION. Every headline here counts SUCCESSFUL calls, and
failures are reported on their own. They used to be mixed: "calls today" and
"spend today" counted every status while "calls this month" counted only the
successful ones, and `unmeasured_calls` counted every status against a month
that did not. On a real month that printed "135 of these calls were made before
we started counting" directly under "Calls, last 30 days: 122" -- 135 of 122,
which is not a rounding problem but two different populations wearing the same
word. Failed calls are real money and must be visible, so they get `failed_calls`
and `failed_usd` rather than being folded into a total nobody can decompose.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import text

from app.core.logger import logger
from app.services.llm.telemetry import (
    _CACHE_READ_MULTIPLIER, _PRICING, _MILLION,
)


def _utc_day_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


@dataclass(frozen=True)
class TaskSpend:
    """One job's share of the bill."""

    task: str
    model_id: str
    calls: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    estimated_usd: float
    #: What the cached text WOULD have cost at the full input rate, minus what
    #: it did cost. Zero when nothing was served from cache.
    cache_saved_usd: float
    avg_ms: int | None
    #: False when this model has no published rate on file. The calls and tokens
    #: are still real and still shown; only the money is unknown. Without this,
    #: `estimated_usd` of 0.0 means both "cost nothing" and "we have no idea",
    #: and the page prints $0.00 for a job that is quietly costing money.
    priced: bool = True


@dataclass(frozen=True)
class WasteRow:
    """Money that bought nothing, by job."""

    task: str
    kind: str                 # "retry" | reason string from unusable_reason
    calls: int
    estimated_usd: float


@dataclass(frozen=True)
class SpendReport:
    generated_at: datetime
    spend_today_usd: float
    spend_month_usd: float
    calls_today: int
    calls_month: int
    cache_saved_month_usd: float
    cached_share_pct: float | None
    by_task: list[TaskSpend] = field(default_factory=list)
    waste: list[WasteRow] = field(default_factory=list)
    #: Calls with no attempt count at all -- made before counting shipped.
    #: Counted over the SAME population as `calls_month` (successful calls), so
    #: it can never read as more than the total it is a share of.
    unmeasured_calls: int = 0
    #: Calls the provider did not answer usefully. Reported separately rather
    #: than inside `spend_month_usd`: they cost real money, but a total that
    #: silently blends them cannot be reconciled against the per-job table.
    failed_calls: int = 0
    failed_usd: float = 0.0
    notes: list[str] = field(default_factory=list)


def _rate(model_id: str) -> tuple[Decimal, Decimal] | None:
    return _PRICING.get(model_id)


def _usd(value: Decimal) -> float:
    return float(round(value, 6))


class LLMSpendService:
    """Read-only aggregation over llm_call_log. Never writes."""

    def __init__(self, db):
        self.db = db

    def report(self, *, days: int = 30) -> SpendReport:
        since = _utc_day_start() - timedelta(days=days - 1)
        today = _utc_day_start()
        notes: list[str] = []

        rows = self._task_rows(since)
        by_task = [self._to_task_spend(r) for r in rows]
        by_task.sort(key=lambda t: t.estimated_usd, reverse=True)

        unpriced = sorted({t.model_id for t in by_task if _rate(t.model_id) is None})
        if unpriced:
            # Said out loud rather than quietly counting those calls as free.
            notes.append(
                "No price on file for " + ", ".join(unpriced)
                + " -- their calls are counted but their cost is not. "
                  "Add them to _PRICING in services/llm/telemetry.py."
            )

        month_usd = sum(t.estimated_usd for t in by_task)
        saved = sum(t.cache_saved_usd for t in by_task)
        prompt_tokens = sum(
            t.input_tokens + t.cache_read_tokens + t.cache_write_tokens
            for t in by_task
        )
        cached_share = (
            round(100.0 * sum(t.cache_read_tokens for t in by_task) / prompt_tokens, 1)
            if prompt_tokens else None
        )

        failed_calls, failed_usd = self._failed(since)
        if failed_calls:
            notes.append(
                f"{failed_calls} call(s) failed in this period and are not in the "
                "table below. They are counted on their own because a failed call "
                "still costs whatever the provider generated before it broke."
            )

        return SpendReport(
            generated_at=datetime.now(timezone.utc),
            spend_today_usd=self._spend_since(today),
            spend_month_usd=round(month_usd, 4),
            calls_today=self._count_since(today),
            calls_month=sum(t.calls for t in by_task),
            cache_saved_month_usd=round(saved, 4),
            cached_share_pct=cached_share,
            by_task=by_task,
            waste=self._waste(since),
            unmeasured_calls=self._unmeasured(since),
            failed_calls=failed_calls,
            failed_usd=failed_usd,
            notes=notes,
        )

    # --- queries ----------------------------------------------------------

    def _task_rows(self, since: datetime) -> list[dict]:
        sql = text(
            "select task, model_id, count(*) as calls,"
            " coalesce(sum(input_tokens), 0) as input_tokens,"
            " coalesce(sum(output_tokens), 0) as output_tokens,"
            " coalesce(sum(cache_read_tokens), 0) as cache_read_tokens,"
            " coalesce(sum(cache_write_tokens), 0) as cache_write_tokens,"
            " round(avg(latency_ms)) as avg_ms"
            " from llm_call_log"
            " where created_at >= :since and status = 'ok'"
            " group by task, model_id"
        )
        return [dict(r) for r in self._rows(sql, {"since": since})]

    def _to_task_spend(self, r: dict) -> TaskSpend:
        model_id = str(r["model_id"])
        price = _rate(model_id)
        cost = Decimal("0")
        saved = Decimal("0")
        if price is not None:
            in_rate, out_rate = price
            cost = (
                Decimal(r["input_tokens"]) * in_rate
                + Decimal(r["output_tokens"]) * out_rate
                + Decimal(r["cache_read_tokens"]) * in_rate * _CACHE_READ_MULTIPLIER
                # The write premium is deliberately NOT added into `cost` here:
                # it is already in the per-call estimated_cost_usd column, and
                # this figure exists to be comparable with it.
            ) / _MILLION
            # What the same text would have cost had it not been cached, minus
            # what it did cost. The gap IS the saving -- the one number the
            # caching work set out to produce.
            saved = (
                Decimal(r["cache_read_tokens"]) * in_rate
                * (Decimal("1") - _CACHE_READ_MULTIPLIER)
            ) / _MILLION
        return TaskSpend(
            task=str(r["task"]),
            model_id=model_id,
            calls=int(r["calls"]),
            input_tokens=int(r["input_tokens"]),
            output_tokens=int(r["output_tokens"]),
            cache_read_tokens=int(r["cache_read_tokens"]),
            cache_write_tokens=int(r["cache_write_tokens"]),
            estimated_usd=_usd(cost),
            cache_saved_usd=_usd(saved),
            avg_ms=int(r["avg_ms"]) if r.get("avg_ms") is not None else None,
            priced=price is not None,
        )

    def _waste(self, since: datetime) -> list[WasteRow]:
        """Retries we were billed for, and replies we could not use.

        Two different leaks reported side by side because a reader wants one
        number for "money that bought nothing", not a hunt across two screens.
        """
        out: list[WasteRow] = []
        retries = self._rows(text(
            "select task, sum(coalesce(wasted_attempts, 0)) as sends,"
            " coalesce(sum(estimated_cost_usd), 0) as usd"
            " from llm_call_log"
            " where created_at >= :since and coalesce(wasted_attempts, 0) > 0"
            " group by task"
        ), {"since": since})
        for r in retries:
            row = dict(r)
            out.append(WasteRow(task=str(row["task"]), kind="retry",
                                calls=int(row["sends"]),
                                estimated_usd=float(row["usd"] or 0)))
        unusable = self._rows(text(
            "select task, unusable_reason, count(*) as calls,"
            " coalesce(sum(estimated_cost_usd), 0) as usd"
            " from llm_call_log"
            " where created_at >= :since and unusable_reason is not null"
            " group by task, unusable_reason"
        ), {"since": since})
        for r in unusable:
            row = dict(r)
            out.append(WasteRow(task=str(row["task"]),
                                kind=str(row["unusable_reason"]),
                                calls=int(row["calls"]),
                                estimated_usd=float(row["usd"] or 0)))
        out.sort(key=lambda w: w.estimated_usd, reverse=True)
        return out

    # Every count below is scoped to status = 'ok', matching `_task_rows` and so
    # matching `calls_month`. The whole point is that one word on the page means
    # one set of rows underneath it; failures are `_failed` and nothing else.

    def _spend_since(self, since: datetime) -> float:
        rows = self._rows(text(
            "select coalesce(sum(estimated_cost_usd), 0) as usd from llm_call_log"
            " where created_at >= :since and status = 'ok'"
        ), {"since": since})
        return float(dict(rows[0])["usd"] or 0) if rows else 0.0

    def _count_since(self, since: datetime) -> int:
        rows = self._rows(text(
            "select count(*) as n from llm_call_log"
            " where created_at >= :since and status = 'ok'"
        ), {"since": since})
        return int(dict(rows[0])["n"]) if rows else 0

    def _unmeasured(self, since: datetime) -> int:
        rows = self._rows(text(
            "select count(*) as n from llm_call_log"
            " where created_at >= :since and status = 'ok' and attempts is null"
        ), {"since": since})
        return int(dict(rows[0])["n"]) if rows else 0

    def _failed(self, since: datetime) -> tuple[int, float]:
        """Calls that did not come back usable, and what they cost anyway.

        `status <> 'ok'` rather than a list of error statuses: a status we have
        not thought of yet is not a success, and defaulting an unknown value into
        the successful column is how a failure mode stays invisible.
        """
        rows = self._rows(text(
            "select count(*) as n, coalesce(sum(estimated_cost_usd), 0) as usd"
            " from llm_call_log"
            " where created_at >= :since and (status is null or status <> 'ok')"
        ), {"since": since})
        if not rows:
            return 0, 0.0
        row = dict(rows[0])
        return int(row["n"] or 0), float(row["usd"] or 0)

    def _rows(self, sql, params):
        """Query, or an empty result with a log line.

        A dashboard that cannot see the table should show "—", not 0. A zero
        gets acted on; a blank gets fixed. Same rule admin/insights.py follows
        for every metric it cannot measure.
        """
        try:
            return self.db.execute(sql, params).mappings().all()
        except Exception as exc:  # noqa: BLE001 -- a panel must not 500 on this
            logger.warning("llm spend query failed (ignored)", exc_info=exc)
            return []
