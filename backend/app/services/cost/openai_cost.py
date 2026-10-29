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

import time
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

#: Buckets per request. Kept at the value the production run proved, rather
#: than raised to shorten the walk: a larger page is a parameter nobody has
#: tested against this endpoint, and a 400 would be a worse outcome than an
#: extra request.
PAGE_SIZE = 7

#: Pause between pages. The endpoint's rate limit is low enough that a
#: back-to-back page walk trips it unaided.
PAGE_PAUSE_SECONDS = 1.0

#: Retry budget for a rate limit or a transient upstream error.
MAX_RETRIES = 4
RETRY_BASE_SECONDS = 2.0
RETRY_MAX_SECONDS = 60.0


def _epoch(day: date) -> int:
    return int(datetime(day.year, day.month, day.day,
                        tzinfo=timezone.utc).timestamp())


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
    `transport` and `sleep` exist for tests: the retry path is the part most
    worth covering and cannot be exercised against the live endpoint.
    """

    def __init__(self, api_key: str, *, timeout: float = 60.0,
                 transport=None, sleep=None) -> None:
        self._api_key = api_key
        self._timeout = timeout
        self._transport = transport
        self._sleep = sleep or time.sleep

    def _get(self, client, params: dict) -> dict:
        """One page, retrying a rate limit rather than crashing on it.

        The first production run of the 14-day window hit HTTP 429. Before this,
        `raise_for_status()` turned that into a failed job -- and discarded the
        `Retry-After` header OpenAI sends saying exactly how long to wait.

        5xx is retried on the same path: a daily job can afford to wait, and a
        transient upstream error is not worth a day's missing figures.
        """
        headers = {"Authorization": f"Bearer {self._api_key}"}
        delay = RETRY_BASE_SECONDS

        for attempt in range(MAX_RETRIES + 1):
            response = client.get(COSTS_URL, headers=headers, params=params)
            if response.status_code != 429 and response.status_code < 500:
                response.raise_for_status()
                return response.json()

            if attempt == MAX_RETRIES:
                # Out of attempts: raise, so the job exits 1 and the scheduler
                # reports it. A partial window written silently would look like
                # a quiet fortnight.
                response.raise_for_status()

            # Retry-After is authoritative when present -- guessing a backoff
            # when the server has told us the number is how a retry storm starts.
            wait = delay
            header = response.headers.get("retry-after")
            if header:
                try:
                    wait = min(float(header), RETRY_MAX_SECONDS)
                except ValueError:
                    pass
            logger.warning("openai cost: HTTP %s, retrying in %.1fs (attempt %s/%s)",
                           response.status_code, wait, attempt + 1, MAX_RETRIES)
            self._sleep(wait)
            delay = min(delay * 2, RETRY_MAX_SECONDS)

        raise AssertionError("unreachable")      # pragma: no cover

    def daily_costs(self, *, start: date, end: date) -> list[CostBucket]:
        import httpx

        params: dict = {
            "start_time": _epoch(start),
            # SENT, and it matters. Without it the endpoint decides where to
            # stop and `has_more` stays true until it reaches the present, so
            # the page walk runs far past the window asked for -- which is how a
            # 14-day sync made enough requests to be rate limited. An earlier
            # comment here argued end_time was unnecessary because future
            # buckets come back empty. Empty buckets still cost a request.
            "end_time": _epoch(end),
            "limit": PAGE_SIZE,
            # Grouping by project keeps a second project visible instead of
            # silently folded into one total. Today the org has one ("Ally"), so
            # every row comes back unattributed -- but the day someone adds
            # another, the page shows it rather than quietly including it.
            "group_by": ["project_id"],
        }

        out: list[CostBucket] = []
        with httpx.Client(timeout=self._timeout,
                          transport=self._transport) as client:
            for page in range(MAX_PAGES):
                body = self._get(client, params)
                out.extend(_parse(body))

                cursor = body.get("next_page")
                if not body.get("has_more") or not cursor:
                    break
                params = {**params, "page": cursor}
                # A beat between pages. The endpoint's limit is low enough that
                # a back-to-back walk trips it on its own, and a daily job has
                # no reason to be in a hurry.
                self._sleep(PAGE_PAUSE_SECONDS)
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
