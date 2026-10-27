"""OpenAI spend, read from the organization costs endpoint.

THE SECOND PROVIDER THAT WILL TELL US WHAT WE OWE. Anthropic refuses its cost
API to an individual organization, so our Anthropic figures stay our own
arithmetic; OpenAI and AWS both answer, and those two tabs show the real bill.

WHAT AN EMPTY DAY MEANS HERE, AND WHY IT GETS A ZERO ROW. The endpoint returns
one bucket per day whether or not anything was spent, and a quiet day comes back
with `results: []`. That is OpenAI saying "we looked, it was nothing" -- which is
NOT the same as our never having asked. The table's convention is that a missing
row means not fetched, so a quiet day is stored as an explicit 0.00 rather than
left out. Without that, a month OpenAI confirmed as free and a month nobody
fetched would be the same empty tab, and only one of them is fine.

PAGINATION IS NOT OPTIONAL. The endpoint returns seven buckets a page. A fetcher
that reads the first page and stops would under-report every month to its first
week, while looking like it worked -- so `next_page` is followed to the end, with
a hard page cap so a server-side loop cannot spin forever.

AMOUNTS ARRIVE AS LONG DECIMALS -- 0.00000408 on a real day. They are parsed via
`str()` into Decimal, never through float, because the entire figure lives in
those trailing digits.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Protocol

from app.core.logger import logger
from app.services.cost.store import SpendRow, StoreResult, upsert

PROVIDER = "openai"

COSTS_URL = "https://api.openai.com/v1/organization/costs"

#: How far back each run re-reads. Shorter than the AWS window because OpenAI
#: restates less, and each extra week is another page round-trip.
DEFAULT_WINDOW_DAYS = 14

#: Hard stop on pagination. At seven buckets a page a 90-day window is 13 pages;
#: 40 leaves room and still bounds a server-side loop that kept handing back a
#: cursor. Hit it and we log loudly rather than spinning.
MAX_PAGES = 40

#: What a cost row is labelled with when OpenAI attributes it to nothing. It
#: does this when the organization has a single project: `line_item`,
#: `project_name` and `user_email` all come back null. Named rather than left
#: blank, because the label is a grouping key the page shows.
UNATTRIBUTED = "All usage"


@dataclass(frozen=True)
class CostBucket:
    usage_date: date
    service: str
    amount: Decimal
    currency: str


class OpenAICostClient(Protocol):
    def daily_costs(self, *, start: date, end: date) -> list[CostBucket]: ...


class HttpOpenAICostClient:
    """The real client.

    Takes the admin key at construction so nothing else in the process has to
    hold it, and so a test can pass a fake without an environment variable.
    """

    def __init__(self, api_key: str, *, timeout: float = 60.0) -> None:
        self._api_key = api_key
        self._timeout = timeout

    def daily_costs(self, *, start: date, end: date) -> list[CostBucket]:
        import httpx

        headers = {"Authorization": f"Bearer {self._api_key}"}
        params: dict = {
            "start_time": int(datetime(start.year, start.month, start.day,
                                       tzinfo=timezone.utc).timestamp()),
            # `end_time` is honoured by the endpoint, but buckets past today
            # simply come back empty, so the window is bounded by `start` plus
            # the page walk rather than relying on it.
            "limit": 7,
            # Grouping by project keeps a second project visible instead of
            # silently folded into one total. Today the org has one ("Ally"), so
            # every row comes back unattributed -- but the day someone adds
            # another, the page shows it rather than quietly including it.
            "group_by": ["project_id"],
        }

        out: list[CostBucket] = []
        with httpx.Client(timeout=self._timeout) as client:
            for page in range(MAX_PAGES):
                response = client.get(COSTS_URL, headers=headers, params=params)
                response.raise_for_status()
                body = response.json()
                out.extend(_parse(body))

                cursor = body.get("next_page")
                if not body.get("has_more") or not cursor:
                    break
                params = {**params, "page": cursor}
            else:
                logger.warning(
                    "openai cost: stopped after %s pages with more available; "
                    "the stored window is incomplete", MAX_PAGES)
        return out


def _label(result: dict) -> str:
    """What this cost row is called, in the order OpenAI attributes it."""
    for key in ("line_item", "project_name", "user_email"):
        value = result.get(key)
        if value:
            return str(value)
    return UNATTRIBUTED


def _parse(body: dict) -> list[CostBucket]:
    """One page of buckets, as rows. Tolerant of shape, strict about money.

    A malformed amount is SKIPPED with a log line rather than read as zero: zero
    is a claim about the bill, and a cost page that reports an unreadable figure
    as "nothing" is worse than one missing a row.
    """
    out: list[CostBucket] = []
    for bucket in body.get("data") or []:
        start = bucket.get("start_time")
        if start is None:
            logger.warning("openai cost: bucket with no start_time, skipped")
            continue
        try:
            day = datetime.fromtimestamp(int(start), tz=timezone.utc).date()
        except (TypeError, ValueError, OSError, OverflowError):
            logger.warning("openai cost: unusable start_time %r, skipped", start)
            continue

        results = bucket.get("results") or []
        if not results:
            # OpenAI looked and found nothing. Recorded as an explicit zero so
            # "confirmed free" stays distinguishable from "never fetched".
            out.append(CostBucket(usage_date=day, service=UNATTRIBUTED,
                                  amount=Decimal("0"), currency="USD"))
            continue

        for result in results:
            amount = (result or {}).get("amount") or {}
            raw = amount.get("value")
            currency = str(amount.get("currency") or "USD")
            try:
                # str() first: the value arrives as a JSON number with thirty
                # decimal places, and float() would quietly discard the figure.
                value = Decimal(str(raw))
            except (InvalidOperation, TypeError, ValueError):
                logger.warning("openai cost: unreadable amount %r on %s, skipped",
                               raw, day)
                continue
            out.append(CostBucket(usage_date=day, service=_label(result),
                                  amount=value, currency=currency))
    return out


def sync(db, client: OpenAICostClient, *, days: int = DEFAULT_WINDOW_DAYS,
         today: date | None = None) -> StoreResult:
    """Read the trailing window and overwrite those rows."""
    end = today or datetime.now(timezone.utc).date()
    start = end - timedelta(days=days)

    rows = [SpendRow(usage_date=b.usage_date, service=b.service,
                     amount=b.amount, currency=b.currency)
            for b in client.daily_costs(start=start, end=end)]

    return upsert(db, PROVIDER, rows)
