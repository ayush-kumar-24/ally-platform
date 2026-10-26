"""AWS spend, read from Cost Explorer and stored per day and per service.

THE ONLY REAL INVOICE FIGURES ON THE AI SPEND PAGE. Anthropic refuses us their
cost API on an individual organization, and our OpenAI figures are our own
arithmetic. AWS is the one provider that tells us what we are actually being
billed, so the AWS tab is the only one whose dollars are not an estimate -- and
the page says so rather than letting all four look equally authoritative.

WHY IT IS STORED AND NOT FETCHED ON PAGE LOAD. Cost Explorer bills roughly a
cent per request. A page nobody is careful with -- refreshed, left open, hit by
four admins -- would turn a reporting screen into a line item. It is also slow,
and a provider outage or a rotated credential would blank the page rather than
show last week's figures. So a daily job writes; the page only reads.

RECENT DAYS ARE NOT FINAL. AWS restates: a figure read today for yesterday can
change tomorrow as usage lands and credits apply. So the job re-reads a trailing
window every run and overwrites what it finds, rather than writing each day once
and trusting it. `fetched_at` moves with the row, which is what lets the page say
how current a number is instead of implying it is live.

CREDITS AND REFUNDS ARE NEGATIVE, and they stay negative. Clamping them at zero
would overstate the bill, which is the one direction a cost page must never err
in.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Protocol

from sqlalchemy import text

from app.core.logger import logger

PROVIDER = "aws"

#: Metric to read. UnblendedCost is what the account is actually charged for the
#: period -- the figure on the bill. AmortizedCost spreads reservation and
#: Savings Plan payments across the term, which answers a different question
#: (what did this month's usage cost) and would not reconcile against an invoice.
#: Ally has no reservations today, so the two agree; naming it explicitly means
#: that stays true on purpose rather than by luck.
METRIC = "UnblendedCost"

#: How far back each run re-reads. AWS restates recent days, so the window has to
#: be wider than the restatement lag or a day gets written once, early, and
#: never corrected. Two weeks is comfortably past it and still one API call.
DEFAULT_WINDOW_DAYS = 14


@dataclass(frozen=True)
class ServiceDay:
    """One AWS service's cost on one UTC day."""

    usage_date: date
    service: str
    amount: Decimal
    currency: str


class CostExplorerClient(Protocol):
    def daily_cost_by_service(self, *, start: date, end: date) -> list[ServiceDay]: ...


class Boto3CostExplorerClient:
    """The real client. Built lazily and once, as boto3 clients are thread-safe
    and building one per call is pure latency.

    Cost Explorer lives only in us-east-1 regardless of where anything else
    runs; pointing it at the app's own region returns an endpoint error that
    reads like a permissions problem and wastes an afternoon.
    """

    REGION = "us-east-1"

    def __init__(self) -> None:
        self._client = None

    def _get(self):
        if self._client is None:
            import boto3
            from botocore.config import Config

            self._client = boto3.client(
                "ce",
                region_name=self.REGION,
                # A daily job, not a request path, but not unbounded either: a
                # hung call would hold the job open until the scheduler killed
                # it, with no row written and nothing in the log to say why.
                config=Config(connect_timeout=10, read_timeout=60,
                              retries={"max_attempts": 3, "mode": "standard"}),
            )
        return self._client

    def daily_cost_by_service(self, *, start: date, end: date) -> list[ServiceDay]:
        # `End` is EXCLUSIVE in Cost Explorer. Passing today's date as End
        # therefore returns nothing for today, which is correct -- today is
        # incomplete and would be restated within hours anyway.
        response = self._get().get_cost_and_usage(
            TimePeriod={"Start": start.isoformat(), "End": end.isoformat()},
            Granularity="DAILY",
            Metrics=[METRIC],
            GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}],
        )
        return list(_parse(response))


def _parse(response: dict) -> list[ServiceDay]:
    """Cost Explorer's reply, as rows. Tolerant of shape, strict about money.

    A malformed amount is SKIPPED with a log line rather than coerced to zero:
    zero is a claim about the bill, and a cost page that quietly reports an
    unreadable figure as "nothing" is worse than one missing a row.
    """
    out: list[ServiceDay] = []
    for period in response.get("ResultsByTime") or []:
        start = (period.get("TimePeriod") or {}).get("Start")
        if not start:
            logger.warning("aws cost: period with no start date, skipped")
            continue
        try:
            day = date.fromisoformat(start)
        except ValueError:
            logger.warning("aws cost: unparseable period start %r, skipped", start)
            continue

        for group in period.get("Groups") or []:
            keys = group.get("Keys") or []
            service = str(keys[0]) if keys else "Unattributed"
            metric = (group.get("Metrics") or {}).get(METRIC) or {}
            raw = metric.get("Amount")
            currency = str(metric.get("Unit") or "USD").upper()
            try:
                amount = Decimal(str(raw))
            except (InvalidOperation, TypeError, ValueError):
                logger.warning("aws cost: unreadable amount %r for %s on %s, skipped",
                               raw, service, day)
                continue
            out.append(ServiceDay(usage_date=day, service=service,
                                  amount=amount, currency=currency))
    return out


@dataclass(frozen=True)
class SyncResult:
    rows_written: int
    days_covered: int
    total_amount: Decimal
    skipped_non_usd: int = 0


def sync(db, client: CostExplorerClient, *, days: int = DEFAULT_WINDOW_DAYS,
         today: date | None = None) -> SyncResult:
    """Read the trailing window from Cost Explorer and overwrite those rows.

    Overwrite, not append: the primary key is (provider, usage_date, service), so
    re-reading a day corrects it instead of doubling it. That is the whole reason
    the job can be run twice without anyone checking first.
    """
    end = today or datetime.now(timezone.utc).date()      # exclusive
    start = end - timedelta(days=days)

    rows = client.daily_cost_by_service(start=start, end=end)

    written = 0
    skipped_non_usd = 0
    total = Decimal("0")
    seen_days: set[date] = set()

    for row in rows:
        if row.currency != "USD":
            # The column is amount_usd and every reader adds it to USD figures
            # from other providers. Writing a EUR amount into it would silently
            # corrupt the "All" total, so the row is refused and counted.
            skipped_non_usd += 1
            logger.warning("aws cost: %s on %s is in %s, not USD -- not stored",
                           row.service, row.usage_date, row.currency)
            continue

        db.execute(text(
            "insert into provider_spend_daily"
            " (provider, usage_date, service, amount_usd, currency, fetched_at)"
            " values (:provider, :usage_date, :service, :amount, 'USD', :now)"
            " on conflict (provider, usage_date, service) do update set"
            "   amount_usd = excluded.amount_usd,"
            "   currency = excluded.currency,"
            "   fetched_at = excluded.fetched_at"
        ), {"provider": PROVIDER, "usage_date": row.usage_date,
            "service": row.service,
            # Bound as a STRING, not a Decimal or a float. Postgres parses the
            # string straight into numeric(14,6) with no float in the path, so
            # no fraction of a cent is lost to binary rounding -- which binding
            # a float would do silently. (Decimal itself is not bindable by
            # every driver, so passing it is not portable either.)
            "amount": str(row.amount),
            "now": datetime.now(timezone.utc)})
        written += 1
        total += row.amount
        seen_days.add(row.usage_date)

    db.commit()
    return SyncResult(rows_written=written, days_covered=len(seen_days),
                      total_amount=total, skipped_non_usd=skipped_non_usd)
