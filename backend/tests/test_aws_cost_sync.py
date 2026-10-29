"""AWS spend: the only real invoice figures the AI spend page has.

Anthropic refuses us their cost API on an individual organization and our OpenAI
dollars are our own arithmetic, so AWS is the one provider that tells us what we
are actually billed. That makes three properties load-bearing:

  * A RE-READ CORRECTS A DAY, it does not double it. AWS restates recent days,
    so the job re-reads a trailing window every run. If that appended instead of
    overwriting, running the job twice would report twice the spend.
  * A CREDIT STAYS NEGATIVE. Clamping refunds at zero overstates the bill, the
    one direction a cost page must never err in.
  * AN UNREADABLE FIGURE IS SKIPPED, NOT ZEROED. Zero is a claim about the bill.

No AWS is touched: the Cost Explorer client is a Protocol, so these run against
a fake and a local table.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.cost.aws_cost import METRIC, ServiceDay, _parse, sync


DDL = """
create table provider_spend_daily (
    provider text not null,
    usage_date date not null,
    service text not null,
    amount_usd numeric(20, 12) not null,
    currency text not null default 'USD',
    fetched_at timestamp not null,
    primary key (provider, usage_date, service)
)
"""

DAY = date(2026, 10, 20)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text(DDL))
    session = Session(engine)
    yield session
    session.close()


class FakeCE:
    """Returns what it is given, and records the window it was asked for."""

    def __init__(self, rows):
        self.rows = rows
        self.asked = None

    def daily_cost_by_service(self, *, start, end):
        self.asked = (start, end)
        return self.rows


def _row(service="Amazon Elastic Compute Cloud - Compute", amount="1.25",
         day=DAY, currency="USD"):
    return ServiceDay(usage_date=day, service=service,
                      amount=Decimal(amount), currency=currency)


def _stored(db):
    return [dict(r) for r in db.execute(text(
        "select provider, usage_date, service, amount_usd, currency"
        " from provider_spend_daily order by service")).mappings()]


# --- re-reading a day corrects it ---------------------------------------------

def test_running_the_job_twice_does_not_double_the_spend(db):
    client = FakeCE([_row(amount="1.25")])

    sync(db, client, days=14, today=date(2026, 10, 21))
    sync(db, client, days=14, today=date(2026, 10, 21))

    rows = _stored(db)
    assert len(rows) == 1
    assert Decimal(str(rows[0]["amount_usd"])) == Decimal("1.25")


def test_a_restated_day_is_overwritten_with_the_newer_figure(db):
    sync(db, FakeCE([_row(amount="1.25")]), days=14, today=date(2026, 10, 21))
    # AWS restates: the same day now costs more as usage lands.
    sync(db, FakeCE([_row(amount="3.40")]), days=14, today=date(2026, 10, 21))

    rows = _stored(db)
    assert len(rows) == 1
    assert Decimal(str(rows[0]["amount_usd"])) == Decimal("3.40")


def test_the_window_ends_today_because_cost_explorer_end_is_exclusive(db):
    client = FakeCE([])

    sync(db, client, days=14, today=date(2026, 10, 21))

    start, end = client.asked
    assert end == date(2026, 10, 21)       # exclusive, so today is not included
    assert start == date(2026, 10, 7)
    assert (end - start).days == 14


# --- money ---------------------------------------------------------------------

def test_a_credit_is_stored_as_a_negative(db):
    sync(db, FakeCE([_row(service="Refund", amount="-10.00")]),
         days=14, today=date(2026, 10, 21))

    rows = _stored(db)
    # Clamping this at zero would overstate the bill -- the one direction a cost
    # page must never err in.
    assert Decimal(str(rows[0]["amount_usd"])) == Decimal("-10.00")


def test_a_non_usd_row_is_refused_rather_than_stored_as_dollars(db):
    result = sync(db, FakeCE([_row(amount="5.00", currency="EUR")]),
                  days=14, today=date(2026, 10, 21))

    # The column is amount_usd and every reader adds it to USD from other
    # providers. Writing EUR into it would silently corrupt the "All" total.
    assert _stored(db) == []
    assert result.skipped_non_usd == 1
    assert result.rows_written == 0


def test_fractions_of_a_cent_survive_the_round_trip(db):
    sync(db, FakeCE([_row(service="AWS Data Transfer", amount="0.000412")]),
         days=14, today=date(2026, 10, 21))

    assert Decimal(str(_stored(db)[0]["amount_usd"])) == Decimal("0.000412")


# --- parsing Cost Explorer's reply ----------------------------------------------

def test_parse_reads_day_service_and_amount():
    rows = _parse({"ResultsByTime": [{
        "TimePeriod": {"Start": "2026-10-20", "End": "2026-10-21"},
        "Groups": [
            {"Keys": ["Amazon Relational Database Service"],
             "Metrics": {METRIC: {"Amount": "4.10", "Unit": "USD"}}},
            {"Keys": ["AWS Data Transfer"],
             "Metrics": {METRIC: {"Amount": "0.02", "Unit": "USD"}}},
        ],
    }]})

    assert [(r.service, r.amount) for r in rows] == [
        ("Amazon Relational Database Service", Decimal("4.10")),
        ("AWS Data Transfer", Decimal("0.02")),
    ]
    assert all(r.usage_date == DAY for r in rows)


def test_parse_skips_an_unreadable_amount_rather_than_calling_it_zero():
    rows = _parse({"ResultsByTime": [{
        "TimePeriod": {"Start": "2026-10-20"},
        "Groups": [
            {"Keys": ["Broken"], "Metrics": {METRIC: {"Amount": "not-a-number"}}},
            {"Keys": ["Fine"], "Metrics": {METRIC: {"Amount": "1.00", "Unit": "USD"}}},
        ],
    }]})

    # Zero is a claim about the bill. A missing row is visibly missing; a zeroed
    # one reads as "this service cost nothing".
    assert [r.service for r in rows] == ["Fine"]


def test_parse_handles_an_empty_reply_without_raising():
    assert _parse({}) == []
    assert _parse({"ResultsByTime": []}) == []
    assert _parse({"ResultsByTime": [{"TimePeriod": {"Start": "2026-10-20"}}]}) == []


def test_parse_names_an_ungrouped_cost_rather_than_dropping_it():
    rows = _parse({"ResultsByTime": [{
        "TimePeriod": {"Start": "2026-10-20"},
        "Groups": [{"Keys": [], "Metrics": {METRIC: {"Amount": "0.50", "Unit": "USD"}}}],
    }]})

    # Money with no service attached is still money on the bill.
    assert rows[0].service == "Unattributed"
    assert rows[0].amount == Decimal("0.50")


def test_parse_skips_a_period_with_no_usable_date():
    rows = _parse({"ResultsByTime": [
        {"Groups": [{"Keys": ["X"], "Metrics": {METRIC: {"Amount": "1.00"}}}]},
        {"TimePeriod": {"Start": "nonsense"},
         "Groups": [{"Keys": ["Y"], "Metrics": {METRIC: {"Amount": "1.00"}}}]},
    ]})

    assert rows == []


# --- what the job reports back ---------------------------------------------------

def test_the_result_counts_days_not_rows(db):
    result = sync(db, FakeCE([
        _row(service="A", amount="1.00", day=date(2026, 10, 20)),
        _row(service="B", amount="2.00", day=date(2026, 10, 20)),
        _row(service="A", amount="3.00", day=date(2026, 10, 21)),
    ]), days=14, today=date(2026, 10, 22))

    assert result.rows_written == 3
    assert result.days_covered == 2
    assert result.total_amount == Decimal("6.00")


def test_a_run_that_finds_nothing_writes_nothing_and_does_not_fail(db):
    result = sync(db, FakeCE([]), days=14, today=date(2026, 10, 21))

    assert result.rows_written == 0
    assert result.total_amount == Decimal("0")
    assert _stored(db) == []
