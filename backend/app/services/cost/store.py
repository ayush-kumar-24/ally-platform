"""The one place provider spend is written.

Extracted when the OpenAI fetcher arrived and would otherwise have been a second
copy of the AWS upsert. Two implementations of a money-writing path drift: one
gets the non-USD guard, the other does not, and nothing fails until a total is
quietly wrong. There is one here and both fetchers call it.

WHAT EACH FETCHER STILL OWNS is the part that differs -- talking to its provider
and turning that reply into rows. What they share is what a row MEANS and the
rules for storing one, which is this file.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import text

from app.core.logger import logger


@dataclass(frozen=True)
class SpendRow:
    """One provider's cost for one UTC day, under one label.

    `service` is whatever that provider breaks its own bill down by: an AWS
    service name, an OpenAI line item or project. Not a free-text note -- it is
    a grouping key the page shows, and two spellings of the same thing become
    two rows that look like two costs.
    """

    usage_date: date
    service: str
    amount: Decimal
    currency: str = "USD"


@dataclass(frozen=True)
class StoreResult:
    rows_written: int
    days_covered: int
    total_amount: Decimal
    skipped_non_usd: int = 0


def upsert(db, provider: str, rows: list[SpendRow]) -> StoreResult:
    """Write rows for `provider`, overwriting any already stored for those keys.

    Overwrite, not append. Every provider restates recent days, so each run
    re-reads a trailing window; the primary key is (provider, usage_date,
    service), so a second run corrects a day instead of doubling it. That is the
    whole reason these jobs are safe to run twice without checking first.
    """
    written = 0
    skipped_non_usd = 0
    total = Decimal("0")
    seen_days: set[date] = set()
    now = datetime.now(timezone.utc)

    for row in rows:
        # Case-insensitive because providers disagree: AWS says "USD", OpenAI
        # says "usd". A case-sensitive check here would refuse every OpenAI row
        # and report the bill as zero.
        if (row.currency or "").upper() != "USD":
            # The column is amount_usd and every reader adds it to USD figures
            # from other providers, so a non-USD amount would silently corrupt
            # the combined total. Refused and counted, never converted: we have
            # no rate and inventing one would be worse than the gap.
            skipped_non_usd += 1
            logger.warning("%s cost: %s on %s is in %s, not USD -- not stored",
                           provider, row.service, row.usage_date, row.currency)
            continue

        db.execute(text(
            "insert into provider_spend_daily"
            " (provider, usage_date, service, amount_usd, currency, fetched_at)"
            " values (:provider, :usage_date, :service, :amount, 'USD', :now)"
            " on conflict (provider, usage_date, service) do update set"
            "   amount_usd = excluded.amount_usd,"
            "   currency = excluded.currency,"
            "   fetched_at = excluded.fetched_at"
        ), {"provider": provider, "usage_date": row.usage_date,
            "service": row.service,
            # Bound as a STRING, not a Decimal or a float. Postgres parses the
            # string straight into numeric(14,6) with no float in the path, so
            # no fraction of a cent is lost to binary rounding. OpenAI returns
            # amounts like 0.00000408, where that rounding is the whole figure.
            "amount": str(row.amount),
            "now": now})
        written += 1
        total += row.amount
        seen_days.add(row.usage_date)

    db.commit()
    return StoreResult(rows_written=written, days_covered=len(seen_days),
                       total_amount=total, skipped_non_usd=skipped_non_usd)
