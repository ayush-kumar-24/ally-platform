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
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import text

from app.core.logger import logger
from app.services.llm.telemetry import (
    _PRICING, _MILLION, _SECONDS_PER_MINUTE, audio_rate_per_minute,
    cache_read_multiplier,
)


def _utc_day_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


@dataclass(frozen=True)
class ProviderTab:
    """One provider that actually served calls in the window.

    The page's tabs are built from this rather than from a fixed list, so a tab
    only exists where there are real calls behind it. A hardcoded "AWS" or
    "Gemini" tab sitting permanently empty teaches a reader that empty might
    just mean broken, which is exactly the doubt the panel cannot afford.
    """

    provider: str
    calls: int
    estimated_usd: float
    #: False when any model this provider served has no published rate on file,
    #: so the tab's total is incomplete and must not be shown as if it were not.
    fully_priced: bool


@dataclass(frozen=True)
class TaskSpend:
    """One job's share of the bill."""

    provider: str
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
class DayPoint:
    """One day's spend, for the chart.

    Computed in SQL from the per-call log rather than derived from `by_task`,
    which is already summed over the whole window and cannot be taken apart
    again.
    """

    spend_date: date
    estimated_usd: float
    calls: int


@dataclass(frozen=True)
class WasteRow:
    """Money that bought nothing, by job."""

    task: str
    kind: str                 # "retry" | reason string from unusable_reason
    calls: int
    estimated_usd: float


@dataclass(frozen=True)
class FailureRow:
    """One kind of failure, by job and by what the provider actually said.

    WHY THIS EXISTS. The page reported `failed_calls` as a single number and
    stopped there -- "72 failed" with no way to ask which job, which model, or
    what went wrong. The answer was already in the table: `telemetry._log`
    stores the provider's own error text on every failed row. Nothing read it
    back, so the one question the number provokes was the one question the page
    could not answer, and finding out meant someone writing SQL by hand.

    `paid_attempts` matters as much as `calls`. A 429 or a 5xx is retried up to
    four times before we give up (providers/_base.py), while a 401 or a 404 is
    not retried at all -- so twenty failures can be twenty attempts or eighty,
    and the difference is both the money and the diagnosis.

    `first_seen`/`last_seen` separate the two failure shapes that need
    completely different responses: a burst on one day is an incident that is
    probably over, and the same count spread evenly across thirty days is a
    job that has been broken the whole time and is still broken now.
    """

    task: str
    model_id: str
    #: The provider's own message, truncated. Shapes to expect:
    #: "anthropic: HTTP 401 ..."           -- key revoked or wrong; not retried
    #: "openai: HTTP 404 ..."              -- model id in model_task_routing is
    #:                                        wrong; fails forever, looks like a
    #:                                        trickle
    #: "...failed after 4 attempts: ...429" -- provider busy; retried and lost
    #: "...non-JSON response"              -- answered, billed, unreadable
    error: str
    calls: int
    paid_attempts: int
    first_seen: date | None
    last_seen: date | None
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
    #: Which provider this report covers. None = the "All" tab.
    provider: str | None = None
    #: Every provider with calls in the window -- the tab strip. Always the full
    #: set regardless of which tab is selected, or selecting a tab would hide the
    #: others and there would be no way back.
    providers: list[ProviderTab] = field(default_factory=list)
    by_task: list[TaskSpend] = field(default_factory=list)
    #: Oldest first. Days with no calls are present with zero, so the chart has
    #: no gaps to interpolate across -- a line that skips a quiet day implies
    #: spending continued through it.
    daily: list[DayPoint] = field(default_factory=list)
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
    #: What those failures actually were. Empty when nothing failed, which is
    #: the only time `failed_calls` on its own is a complete answer.
    failures: list[FailureRow] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


#: Providers that are a CHAIN, not a vendor. `auto` is the failover provider
#: (integrations/llm/routing.py): it tries several vendors in order, so a row
#: logged against it says nothing about who actually served the call. Left as-is
#: these show up as a tab literally named "auto" next to "Anthropic", which is
#: how a gpt-4o-mini call came to sit under a provider nobody has an account
#: with.
_CHAIN_PROVIDERS = {"auto", "failover"}

#: Model-id prefix -> the vendor that owns it. This is not a guess: a model id
#: names its vendor, and no other vendor serves a `claude-` or `gpt-` model.
_VENDOR_BY_PREFIX = (
    ("claude-", "anthropic"),
    ("gpt-", "openai"),
    ("o1-", "openai"),
    ("o3-", "openai"),
    ("gemini-", "gemini"),
)


def _vendor(provider: str, model_id: str) -> str:
    """Who actually served this call.

    A row logged against a chain provider is resolved from its model id. A
    provider we cannot resolve is returned UNCHANGED rather than bucketed into
    "other": a vendor appearing under its own odd name is a visible prompt to
    fix the routing, while a silent catch-all is how it stays wrong for months.
    """
    if provider not in _CHAIN_PROVIDERS:
        return provider
    model = (model_id or "").lower()
    for prefix, vendor in _VENDOR_BY_PREFIX:
        if model.startswith(prefix):
            return vendor
    return provider


def _as_date(value) -> date | None:
    """A grouped date, whatever the driver returned for it.

    Postgres gives a real date for `cast(created_at as date)`; SQLite gives a
    string. Normalised here, where rows become objects, so no reader has to
    re-handle it -- the same reason provider_spend.py does it.
    """
    if value is None or (isinstance(value, date) and not isinstance(value, datetime)):
        return value
    if isinstance(value, datetime):
        return value.date()
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        logger.warning("llm spend: undatable day value %r", value)
        return None


def _rate(model_id: str) -> tuple[Decimal, Decimal] | None:
    return _PRICING.get(model_id)


def _audio_cost(model_id: str, seconds) -> Decimal | None:
    """What a group's recorded audio cost, or None when there is no rate.

    Transcription is billed per MINUTE, so its cost cannot come out of the
    token arithmetic the rest of this module does -- a voice row has no tokens
    at all and would price as $0.00 while really costing money. None here means
    "no rate on file", which is a different thing from "no audio", and the
    caller has to keep them apart: one makes the tab's total incomplete, the
    other is simply a row with nothing to add.
    """
    rate = audio_rate_per_minute(model_id)
    if rate is None:
        return None
    return Decimal(str(seconds or 0)) / _SECONDS_PER_MINUTE * rate


def _usd(value: Decimal) -> float:
    return float(round(value, 6))


class LLMSpendService:
    """Read-only aggregation over llm_call_log. Never writes."""

    def __init__(self, db):
        self.db = db

    def report(self, *, days: int = 30, provider: str | None = None) -> SpendReport:
        """One window, for one provider or for all of them.

        `provider` scopes EVERY figure in the report, not just the table: a tab
        whose headline counted all providers while its rows counted one would be
        worse than no tab at all.
        """
        since = _utc_day_start() - timedelta(days=days - 1)
        today = _utc_day_start()
        notes: list[str] = []

        # The tab strip is built before scoping, so it always lists every
        # provider with calls -- otherwise picking a tab would remove the others.
        providers = self._provider_tabs(since)

        rows = self._task_rows(since, provider)
        by_task = [self._to_task_spend(r) for r in rows]
        by_task.sort(key=lambda t: t.estimated_usd, reverse=True)

        unpriced = sorted({t.model_id for t in by_task if not t.priced})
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

        failed_calls, failed_usd = self._failed(since, provider)
        if failed_calls:
            notes.append(
                f"{failed_calls} call(s) failed in this period and are not in the "
                "table below. They are counted on their own because a failed call "
                "still costs whatever the provider generated before it broke."
            )

        return SpendReport(
            generated_at=datetime.now(timezone.utc),
            spend_today_usd=self._spend_since(today, provider),
            spend_month_usd=round(month_usd, 4),
            calls_today=self._count_since(today, provider),
            calls_month=sum(t.calls for t in by_task),
            cache_saved_month_usd=round(saved, 4),
            cached_share_pct=cached_share,
            provider=provider,
            providers=providers,
            by_task=by_task,
            daily=self._daily(since, today, provider),
            waste=self._waste(since, provider),
            unmeasured_calls=self._unmeasured(since, provider),
            failed_calls=failed_calls,
            failed_usd=failed_usd,
            failures=self._failures(since, provider),
            notes=notes,
        )

    # --- queries ----------------------------------------------------------

    def _only(self, provider: str | None) -> tuple[str, dict]:
        """The provider filter, as SQL and params. Empty for the "All" tab.

        One helper rather than the clause written out per query, because the
        failure this guards against is a tab where ONE figure forgot to filter.

        A vendor tab also matches rows logged against a CHAIN provider whose
        model belongs to that vendor -- otherwise clicking "OpenAI" returns
        nothing, because those rows are stored as "auto" and only their model id
        says who served them. The prefixes come from _VENDOR_BY_PREFIX so the
        filter and the labelling can never disagree.
        """
        if provider is None:
            return "", {}

        prefixes = [p for p, vendor in _VENDOR_BY_PREFIX if vendor == provider]
        if not prefixes:
            return " and provider = :provider", {"provider": provider}

        chain = ", ".join(f":chain{i}" for i in range(len(_CHAIN_PROVIDERS)))
        like = " or ".join(f"lower(model_id) like :pfx{i}" for i in range(len(prefixes)))
        params: dict = {"provider": provider}
        for i, name in enumerate(sorted(_CHAIN_PROVIDERS)):
            params[f"chain{i}"] = name
        for i, prefix in enumerate(prefixes):
            params[f"pfx{i}"] = f"{prefix}%"
        return (f" and (provider = :provider"
                f" or (provider in ({chain}) and ({like})))"), params

    def _provider_tabs(self, since: datetime) -> list[ProviderTab]:
        """The tab strip: every provider with calls in the window.

        Cost is recomputed per provider here rather than summing `by_task`,
        because `by_task` is already scoped to the selected tab and the strip has
        to show all of them.
        """
        rows = self._rows(text(
            "select provider, model_id, count(*) as calls,"
            " coalesce(sum(input_tokens), 0) as input_tokens,"
            " coalesce(sum(output_tokens), 0) as output_tokens,"
            " coalesce(sum(cache_read_tokens), 0) as cache_read_tokens,"
            " coalesce(sum(audio_seconds), 0) as audio_seconds"
            " from llm_call_log"
            " where created_at >= :since and status = 'ok'"
            " group by provider, model_id"
        ), {"since": since})

        tabs: dict[str, dict] = {}
        for raw in rows:
            r = dict(raw)
            name = _vendor(str(r["provider"]), str(r["model_id"]))
            tab = tabs.setdefault(name, {"calls": 0, "usd": Decimal("0"),
                                         "fully_priced": True})
            tab["calls"] += int(r["calls"])

            # Audio first, and on its own terms: a transcription is billed per
            # minute and has no tokens, so the token arithmetic below would
            # price it at $0.00 -- a real cost rendered as free.
            seconds = float(r["audio_seconds"] or 0)
            if seconds > 0:
                audio = _audio_cost(str(r["model_id"]), seconds)
                if audio is None:
                    tab["fully_priced"] = False
                else:
                    tab["usd"] += audio

            price = _rate(str(r["model_id"]))
            if price is None:
                # The tab's total is now short by this model's cost, and the tab
                # has to say so rather than presenting a partial sum as a total.
                # Not for an audio-only model, though: it has no token cost to
                # be short OF, and saying "no price on file" for a model we
                # just priced by the minute would be plainly wrong.
                if seconds <= 0:
                    tab["fully_priced"] = False
                continue
            in_rate, out_rate = price
            read_multiplier = cache_read_multiplier(str(r["model_id"]))
            tab["usd"] += (
                Decimal(r["input_tokens"]) * in_rate
                + Decimal(r["output_tokens"]) * out_rate
                + Decimal(r["cache_read_tokens"]) * in_rate * read_multiplier
            ) / _MILLION

        return sorted(
            (ProviderTab(provider=name, calls=t["calls"],
                         estimated_usd=_usd(t["usd"]),
                         fully_priced=bool(t["fully_priced"]))
             for name, t in tabs.items()),
            key=lambda t: t.estimated_usd, reverse=True,
        )

    def _task_rows(self, since: datetime, provider: str | None = None) -> list[dict]:
        only, params = self._only(provider)
        sql = text(
            "select provider, task, model_id, count(*) as calls,"
            " coalesce(sum(input_tokens), 0) as input_tokens,"
            " coalesce(sum(output_tokens), 0) as output_tokens,"
            " coalesce(sum(cache_read_tokens), 0) as cache_read_tokens,"
            " coalesce(sum(cache_write_tokens), 0) as cache_write_tokens,"
            " coalesce(sum(audio_seconds), 0) as audio_seconds,"
            " round(avg(latency_ms)) as avg_ms"
            " from llm_call_log"
            " where created_at >= :since and status = 'ok'" + only +
            " group by provider, task, model_id"
        )
        return [dict(r) for r in self._rows(sql, {"since": since, **params})]

    def _to_task_spend(self, r: dict) -> TaskSpend:
        model_id = str(r["model_id"])
        price = _rate(model_id)
        cost = Decimal("0")
        saved = Decimal("0")

        # Minutes of audio, costed per minute. Kept out of the token
        # arithmetic below rather than folded into it: the two are billed on
        # different units and only the dollars are comparable.
        seconds = float(r.get("audio_seconds") or 0)
        audio = _audio_cost(model_id, seconds) if seconds > 0 else None
        if audio is not None:
            cost += audio

        if price is not None:
            in_rate, out_rate = price
            # Per MODEL, not one global ratio: Anthropic charges a tenth of the
            # input rate for a cache read, OpenAI half.
            read_multiplier = cache_read_multiplier(model_id)
            cost = (
                Decimal(r["input_tokens"]) * in_rate
                + Decimal(r["output_tokens"]) * out_rate
                + Decimal(r["cache_read_tokens"]) * in_rate * read_multiplier
                # The write premium is deliberately NOT added into `cost` here:
                # it is already in the per-call estimated_cost_usd column, and
                # this figure exists to be comparable with it.
            ) / _MILLION
            # What the same text would have cost had it not been cached, minus
            # what it did cost. The gap IS the saving -- the one number the
            # caching work set out to produce.
            saved = (
                Decimal(r["cache_read_tokens"]) * in_rate
                * (Decimal("1") - read_multiplier)
            ) / _MILLION
        return TaskSpend(
            provider=_vendor(str(r["provider"]), model_id),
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
            # Priced if everything this row actually consumed has a rate. An
            # audio-only row is priced by its per-minute rate and has no tokens
            # to price, so demanding a token rate of it would mark a row we
            # costed correctly as unpriced.
            priced=(audio is not None) if seconds > 0 else (price is not None),
        )

    def _daily(self, since: datetime, today: datetime,
               provider: str | None = None) -> list[DayPoint]:
        """Spend per day across the window, oldest first, with no gaps.

        `date(created_at)` rather than `cast(created_at as date)`: CAST to DATE
        has NUMERIC affinity in SQLite and returns the leading number (2026),
        not a date, so every group key failed to parse and the series came back
        all zeroes. Postgres handles the cast fine -- which is the dangerous
        part, since CI would have passed and the chart would have been flat in
        production. `date(x)` is a function in both.

        Both read the day in the session timezone, which is UTC for this app, in
        line with the UTC day boundaries the rest of this module uses.
        """
        only, params = self._only(provider)
        rows = self._rows(text(
            "select date(created_at) as day,"
            " coalesce(sum(estimated_cost_usd), 0) as usd,"
            " count(*) as calls"
            " from llm_call_log"
            " where created_at >= :since and status = 'ok'" + only +
            " group by date(created_at)"
        ), {"since": since, **params})

        by_day: dict[date, tuple[float, int]] = {}
        for raw in rows:
            r = dict(raw)
            day = _as_date(r["day"])
            if day is not None:
                by_day[day] = (float(r["usd"] or 0), int(r["calls"] or 0))

        # Every day in the window, including the quiet ones. A chart drawn only
        # from days that had calls would join 3 October to 11 October with a
        # straight line, which reads as a week of steady spending.
        out: list[DayPoint] = []
        day = since.date()
        last = today.date()
        while day <= last:
            usd, calls = by_day.get(day, (0.0, 0))
            out.append(DayPoint(spend_date=day, estimated_usd=round(usd, 6),
                                calls=calls))
            day += timedelta(days=1)
        return out

    def _waste(self, since: datetime, provider: str | None = None) -> list[WasteRow]:
        """Retries we were billed for, and replies we could not use.

        Two different leaks reported side by side because a reader wants one
        number for "money that bought nothing", not a hunt across two screens.
        """
        only, params = self._only(provider)
        out: list[WasteRow] = []
        retries = self._rows(text(
            "select task, sum(coalesce(wasted_attempts, 0)) as sends,"
            " coalesce(sum(estimated_cost_usd), 0) as usd"
            " from llm_call_log"
            " where created_at >= :since and coalesce(wasted_attempts, 0) > 0" + only +
            " group by task"
        ), {"since": since, **params})
        for r in retries:
            row = dict(r)
            out.append(WasteRow(task=str(row["task"]), kind="retry",
                                calls=int(row["sends"]),
                                estimated_usd=float(row["usd"] or 0)))
        unusable = self._rows(text(
            "select task, unusable_reason, count(*) as calls,"
            " coalesce(sum(estimated_cost_usd), 0) as usd"
            " from llm_call_log"
            " where created_at >= :since and unusable_reason is not null" + only +
            " group by task, unusable_reason"
        ), {"since": since, **params})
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

    def _spend_since(self, since: datetime, provider: str | None = None) -> float:
        only, params = self._only(provider)
        rows = self._rows(text(
            "select coalesce(sum(estimated_cost_usd), 0) as usd from llm_call_log"
            " where created_at >= :since and status = 'ok'" + only
        ), {"since": since, **params})
        return float(dict(rows[0])["usd"] or 0) if rows else 0.0

    def _count_since(self, since: datetime, provider: str | None = None) -> int:
        only, params = self._only(provider)
        rows = self._rows(text(
            "select count(*) as n from llm_call_log"
            " where created_at >= :since and status = 'ok'" + only
        ), {"since": since, **params})
        return int(dict(rows[0])["n"]) if rows else 0

    def _unmeasured(self, since: datetime, provider: str | None = None) -> int:
        only, params = self._only(provider)
        rows = self._rows(text(
            "select count(*) as n from llm_call_log"
            " where created_at >= :since and status = 'ok' and attempts is null" + only
        ), {"since": since, **params})
        return int(dict(rows[0])["n"]) if rows else 0

    def _failed(self, since: datetime,
                provider: str | None = None) -> tuple[int, float]:
        """Calls that did not come back usable, and what they cost anyway.

        `status <> 'ok'` rather than a list of error statuses: a status we have
        not thought of yet is not a success, and defaulting an unknown value into
        the successful column is how a failure mode stays invisible.
        """
        only, params = self._only(provider)
        rows = self._rows(text(
            "select count(*) as n, coalesce(sum(estimated_cost_usd), 0) as usd"
            " from llm_call_log"
            " where created_at >= :since and (status is null or status <> 'ok')" + only
        ), {"since": since, **params})
        if not rows:
            return 0, 0.0
        row = dict(rows[0])
        return int(row["n"] or 0), float(row["usd"] or 0)

    #: How many distinct failure kinds the page will show. A job failing one
    #: way produces one row; a provider echoing a request id into every message
    #: would produce one row per call, so this is capped rather than unbounded.
    #: Ordered by call count, so the cap can only ever hide the rarest kinds.
    _FAILURE_LIMIT = 25

    #: Error text is grouped on its first 160 characters. Long enough to keep
    #: "HTTP 401" apart from "HTTP 404" and from "failed after 4 attempts", and
    #: short enough that a provider appending a request id or a timestamp to an
    #: otherwise identical message does not split one fault into fifty rows.
    _FAILURE_KEY_CHARS = 160

    def _failures(self, since: datetime,
                  provider: str | None = None) -> list[FailureRow]:
        """The breakdown behind `failed_calls`: which job, which model, what the
        provider said, when it started and whether it has stopped.

        Grouped on the error text rather than listing every row: thirty
        identical 401s are one fault, and a page that prints them thirty times
        buries the second fault underneath them.

        Same `status <> 'ok'` rule as `_failed`, so the rows here always sum to
        the number shown above them -- a breakdown that does not add up to its
        own total is worse than no breakdown.
        """
        only, params = self._only(provider)
        rows = self._rows(text(
            "select task, model_id,"
            # substr, not left(): SQLite has no left() and `_rows` swallows a
            # failed query into [], so the divergence would surface as this
            # panel reporting no failures rather than as an error. Same reason
            # the dates below use date(). substr is identical in both.
            " substr(coalesce(error, ''), 1, :keychars) as error,"
            " count(*) as calls,"
            " coalesce(sum(attempts), 0) as paid_attempts,"
            # date(min(...)), never `::date` or `cast(... as date)`. CAST to
            # DATE has NUMERIC affinity in SQLite and yields 2026 instead of a
            # date (see _daily), and `::` is not SQLite syntax at all -- which
            # would be the louder failure if `_rows` did not swallow query
            # errors and return []. It does, so this panel would have shown
            # "no call failed in this period" instead of breaking: a false
            # all-clear on the one table whose job is to report failures.
            " date(min(created_at)) as first_seen,"
            " date(max(created_at)) as last_seen,"
            " coalesce(sum(estimated_cost_usd), 0) as usd"
            " from llm_call_log"
            " where created_at >= :since and (status is null or status <> 'ok')" + only +
            " group by task, model_id, substr(coalesce(error, ''), 1, :keychars)"
            " order by calls desc, task"
            " limit :lim"
        ), {"since": since, "keychars": self._FAILURE_KEY_CHARS,
            "lim": self._FAILURE_LIMIT, **params})

        return [
            FailureRow(
                task=str(r["task"]),
                model_id=str(r["model_id"]),
                # '' rather than None when the row carries no message: there is
                # one path that logs a failure without one (an exception whose
                # repr was empty), and "no message recorded" is a finding of its
                # own, not a reason to drop the row.
                error=str(r["error"] or ""),
                calls=int(r["calls"] or 0),
                paid_attempts=int(r["paid_attempts"] or 0),
                # Through _as_date for the same reason _daily's rows are:
                # Postgres hands back a date object, SQLite a string.
                first_seen=_as_date(r["first_seen"]),
                last_seen=_as_date(r["last_seen"]),
                estimated_usd=round(float(r["usd"] or 0), 6),
            )
            for r in (dict(row) for row in rows)
        ]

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
