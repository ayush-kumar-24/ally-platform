"""What the providers say we spent, read from `provider_spend_daily`.

WHY THIS EXISTS. `admin/llm_spend.py` answers "what is the model costing us, per
job" from our own per-call log. This answers a different question -- "what will
we actually be billed" -- from the providers' own cost APIs, and it covers AWS,
which no log of ours sees at all. Two questions, two services, one page.

THE TWO NUMBERS ARE MEANT TO DISAGREE. Our estimate and the provider's figure
sit side by side on purpose. A gap between them is the only signal we get that
our own costing has drifted -- a model with no price on file, calls nobody
logged. So nothing here reads `llm_call_log`, and nothing here should: a service
that blended the two could not tell you which one was wrong.

NO ROWS IS NOT ZERO SPEND. The distinction this service exists to protect. A
provider with no rows for a window has either never been fetched or has no key
configured; a provider with rows summing to zero genuinely cost nothing. Both
render as "$0.00" unless something keeps them apart, and only one of them means
"nothing to worry about". `missing` names the first kind, and the page is
expected to say so rather than print a total that quietly omits a provider.

FRESHNESS IS PART OF THE ANSWER. All three providers restate recent days, and a
figure read four days ago looks exactly like one read an hour ago. Every total
carries the oldest `fetched_at` behind it, so the page can say how current the
number is instead of implying it is live.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import text

from app.core.logger import logger

#: Every provider the page has a tab for. Kept here as well as in the table's
#: check constraint because the page must show a tab -- and say "nothing fetched
#: yet" -- for a provider that has never written a row. Deriving the tab list
#: from the rows present would hide exactly the provider that is broken.
PROVIDERS: tuple[str, ...] = ("anthropic", "openai", "aws")

#: How old the newest row for a provider may be before its figure is called
#: stale. A day's spend is written by a daily job, so anything past two days
#: means the job has not run, not that spending stopped.
STALE_AFTER_HOURS = 48


def _usd(value: Decimal | float | int | None) -> float:
    return float(round(Decimal(str(value or 0)), 6))


@dataclass(frozen=True)
class ProviderTotal:
    """One provider's share of the window."""

    provider: str
    amount_usd: float
    days_covered: int
    first_date: date | None
    last_date: date | None
    #: The OLDEST fetch behind this total, not the newest: a total is only as
    #: current as its least current row.
    oldest_fetched_at: datetime | None
    newest_fetched_at: datetime | None

    @property
    def is_stale(self) -> bool:
        if self.newest_fetched_at is None:
            return True
        # Postgres hands back an aware datetime for a timestamptz column, but a
        # naive one arrives from SQLite and from some drivers, and subtracting
        # a naive from an aware raises TypeError. Crashing the spend page over
        # a tzinfo detail is a worse outcome than reading a bare timestamp as
        # UTC, which is what it is in every row we write.
        seen = self.newest_fetched_at
        if seen.tzinfo is None:
            seen = seen.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - seen > timedelta(hours=STALE_AFTER_HOURS)


def _as_date(value) -> date | None:
    """A `min(usage_date)` as a date, whatever the driver handed back.

    Normalised here, at the one place rows become objects, because what comes
    back for an AGGREGATE over a date or timestamp column is driver-dependent:
    Postgres returns a real date, SQLite a string. Letting that reach the
    dataclass means every reader -- the page, the alert job, a test -- has to
    re-handle it, and the first one to forget crashes on `.tzinfo`.
    """
    if value is None or isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        logger.warning("provider spend: undatable value %r", value)
        return None


def _as_datetime(value) -> datetime | None:
    """A `min(fetched_at)` as a datetime -- see `_as_date` for why."""
    if value is None or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        logger.warning("provider spend: undatetimeable value %r", value)
        return None


@dataclass(frozen=True)
class ServiceLine:
    """One line of a provider's own breakdown -- a model id, or an AWS service."""

    provider: str
    service: str
    amount_usd: float


@dataclass(frozen=True)
class DayPoint:
    spend_date: date
    amount_usd: float


@dataclass(frozen=True)
class SpendWindow:
    """One answer for one date range, for one tab or for all of them."""

    start: date
    end: date
    provider: str | None          # None = the "All" tab
    total_usd: float
    by_provider: list[ProviderTotal] = field(default_factory=list)
    by_service: list[ServiceLine] = field(default_factory=list)
    daily: list[DayPoint] = field(default_factory=list)
    #: Providers with no rows at all in this window -- never fetched, or no key.
    #: NOT providers that spent nothing.
    missing: list[str] = field(default_factory=list)
    #: Providers whose newest row is older than STALE_AFTER_HOURS.
    stale: list[str] = field(default_factory=list)
    #: True when a query failed. The page shows "—" rather than a total that is
    #: wrong, because a zero gets acted on and a blank gets fixed.
    unavailable: bool = False


class ProviderSpendService:
    """Read-only aggregation over `provider_spend_daily`. Never writes.

    Writing is the daily fetcher's job. Keeping the reader incapable of writing
    means a page load can never mutate a billing figure, however a future
    refactor wires it up.
    """

    def __init__(self, db):
        self.db = db

    # --- public ----------------------------------------------------------

    def window(self, *, start: date, end: date,
               provider: str | None = None) -> SpendWindow:
        """Spend between `start` and `end` inclusive, for one provider or all.

        `provider=None` is the "All" tab. An unknown provider name returns an
        empty window rather than raising: the tab list is ours, so a name that
        is not in it is a bug to see on screen, not a 500 for an admin.
        """
        if provider is not None and provider not in PROVIDERS:
            logger.warning("provider spend asked for unknown provider %r", provider)
            return SpendWindow(start=start, end=end, provider=provider,
                               total_usd=0.0, missing=[provider])

        if end < start:
            start, end = end, start

        rows = self._provider_rows(start, end, provider)
        if rows is None:
            return SpendWindow(start=start, end=end, provider=provider,
                               total_usd=0.0, unavailable=True)

        by_provider = [self._to_total(r) for r in rows]
        present = {t.provider for t in by_provider}
        wanted = (provider,) if provider else PROVIDERS

        services = self._service_rows(start, end, provider) or []
        daily = self._daily_rows(start, end, provider) or []

        return SpendWindow(
            start=start,
            end=end,
            provider=provider,
            total_usd=_usd(sum(Decimal(str(t.amount_usd)) for t in by_provider)),
            by_provider=sorted(by_provider, key=lambda t: t.amount_usd, reverse=True),
            by_service=[ServiceLine(provider=str(r["provider"]),
                                    service=str(r["service"]),
                                    amount_usd=_usd(r["amount_usd"]))
                        for r in services],
            daily=[DayPoint(spend_date=_as_date(r["usage_date"]),
                            amount_usd=_usd(r["amount_usd"]))
                   for r in daily],
            missing=[p for p in wanted if p not in present],
            stale=sorted(t.provider for t in by_provider if t.is_stale),
        )

    # --- queries ----------------------------------------------------------

    def _scope(self, provider: str | None) -> tuple[str, dict]:
        if provider is None:
            return "", {}
        return " and provider = :provider", {"provider": provider}

    def _to_total(self, r: dict) -> ProviderTotal:
        return ProviderTotal(
            provider=str(r["provider"]),
            amount_usd=_usd(r["amount_usd"]),
            days_covered=int(r["days_covered"] or 0),
            first_date=_as_date(r["first_date"]),
            last_date=_as_date(r["last_date"]),
            oldest_fetched_at=_as_datetime(r["oldest_fetched_at"]),
            newest_fetched_at=_as_datetime(r["newest_fetched_at"]),
        )

    def _provider_rows(self, start: date, end: date,
                       provider: str | None) -> list[dict] | None:
        scope, params = self._scope(provider)
        return self._rows(
            "select provider,"
            " coalesce(sum(amount_usd), 0) as amount_usd,"
            " count(distinct usage_date) as days_covered,"
            " min(usage_date) as first_date,"
            " max(usage_date) as last_date,"
            " min(fetched_at) as oldest_fetched_at,"
            " max(fetched_at) as newest_fetched_at"
            " from provider_spend_daily"
            " where usage_date >= :start and usage_date <= :end" + scope +
            " group by provider",
            {"start": start, "end": end, **params},
        )

    def _service_rows(self, start: date, end: date,
                      provider: str | None) -> list[dict] | None:
        scope, params = self._scope(provider)
        # Ordered in SQL so the biggest line is first whichever tab asked, and
        # capped: AWS alone reports dozens of services, and a page that lists
        # every one of them buries the three that cost anything.
        return self._rows(
            "select provider, service, coalesce(sum(amount_usd), 0) as amount_usd"
            " from provider_spend_daily"
            " where usage_date >= :start and usage_date <= :end" + scope +
            " group by provider, service"
            " order by amount_usd desc"
            " limit 50",
            {"start": start, "end": end, **params},
        )

    def _daily_rows(self, start: date, end: date,
                    provider: str | None) -> list[dict] | None:
        scope, params = self._scope(provider)
        return self._rows(
            "select usage_date, coalesce(sum(amount_usd), 0) as amount_usd"
            " from provider_spend_daily"
            " where usage_date >= :start and usage_date <= :end" + scope +
            " group by usage_date"
            " order by usage_date asc",
            {"start": start, "end": end, **params},
        )

    def _rows(self, sql: str, params: dict) -> list[dict] | None:
        """Query, or None with a log line.

        None means "could not read", which the caller turns into `unavailable`
        and the page renders as "—". An empty list means "read fine, nothing
        there". Collapsing those two into `[]` is what makes a broken query
        indistinguishable from a quiet month -- the same rule admin/insights.py
        and admin/llm_spend.py follow.
        """
        try:
            return [dict(r) for r in
                    self.db.execute(text(sql), params).mappings().all()]
        except Exception as exc:  # noqa: BLE001 -- a panel must not 500 on this
            logger.warning("provider spend query failed (ignored)", exc_info=exc)
            return None
