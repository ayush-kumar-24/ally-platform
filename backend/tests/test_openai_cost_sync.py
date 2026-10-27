"""OpenAI spend: the second provider that tells us what we actually owe.

Anthropic withholds its cost API from an individual organization, so the
Anthropic tab stays our own arithmetic. OpenAI answers, and these figures are the
real bill. Three properties carry that claim:

  * A QUIET DAY IS STORED AS ZERO, not left out. The endpoint returns a bucket
    per day whether or not anything was spent, so an empty `results` is OpenAI
    saying "we looked, it was nothing" -- which the table must not record the
    same way as "nobody ever asked".
  * PAGINATION IS FOLLOWED. Seven buckets a page; a fetcher that read the first
    page and stopped would under-report every month to its first week while
    looking like it worked.
  * TINY AMOUNTS SURVIVE. A real day came back as 0.00000408. Parsed through
    float, that figure is the part that gets lost.

The fixture payloads are the shape the live endpoint actually returned, long
decimals and nulls included.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.cost.openai_cost import UNATTRIBUTED, _parse, sync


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

# 2026-09-27 and 2026-09-28 00:00 UTC, as the live reply gave them.
SEP27 = 1790467200
SEP28 = 1790553600


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text(DDL))
    session = Session(engine)
    yield session
    session.close()


def _bucket(start, results):
    return {"object": "bucket", "start_time": start, "results": results}


def _result(value, **kw):
    """A cost row in the live shape: nulls for every attribution field."""
    base = {"object": "organization.costs.result",
            "amount": {"currency": "usd", "value": value},
            "api_key_id": None, "line_item": None, "project_id": None,
            "project_name": None, "user_email": None}
    base.update(kw)
    return base


class FakeClient:
    def __init__(self, buckets):
        self._buckets = buckets

    def daily_costs(self, *, start, end):
        return _parse({"data": self._buckets})


def _stored(db):
    return [dict(r) for r in db.execute(text(
        "select usage_date, service, amount_usd from provider_spend_daily"
        " order by usage_date, service")).mappings()]


# --- a quiet day is not a missing day ----------------------------------------

def test_a_day_openai_reports_as_empty_is_stored_as_zero(db):
    sync(db, FakeClient([_bucket(SEP27, [])]), days=14, today=date(2026, 9, 28))

    rows = _stored(db)
    # OpenAI looked and found nothing. A missing row would mean "never fetched",
    # and a month confirmed free would look identical to a month nobody read.
    assert len(rows) == 1
    assert Decimal(str(rows[0]["amount_usd"])) == Decimal("0")
    assert rows[0]["service"] == UNATTRIBUTED


def test_a_quiet_day_and_a_spending_day_are_both_recorded(db):
    sync(db, FakeClient([
        _bucket(SEP27, [_result("0.00000408")]),
        _bucket(SEP28, []),
    ]), days=14, today=date(2026, 9, 29))

    assert len(_stored(db)) == 2


# --- money, at the scale OpenAI actually reports ------------------------------

def test_a_figure_of_four_millionths_of_a_cent_is_kept(db):
    # The real value from 27 September. Through float this is the whole figure.
    sync(db, FakeClient([_bucket(SEP27, [_result("0.000004080000000000000000000")])]),
         days=14, today=date(2026, 9, 28))

    # Exact, not rounded. At numeric(14,6) this stored as 0.000004 -- a 2%
    # error -- and a figure one decimal smaller would have stored as zero,
    # which is a claim that the day was free. Widened in e4c8a71d6f93.
    assert Decimal(str(_stored(db)[0]["amount_usd"])) == Decimal("0.00000408")


def test_lowercase_usd_is_accepted(db):
    """OpenAI says "usd"; AWS says "USD". A case-sensitive check would refuse
    every OpenAI row and report the bill as zero."""
    sync(db, FakeClient([_bucket(SEP27, [_result("0.0062")])]),
         days=14, today=date(2026, 9, 28))

    assert Decimal(str(_stored(db)[0]["amount_usd"])) == Decimal("0.0062")


def test_a_non_usd_amount_is_refused_rather_than_stored_as_dollars(db):
    result = sync(db, FakeClient([_bucket(
        SEP27, [_result("5.00", amount={"currency": "eur", "value": "5.00"})])]),
        days=14, today=date(2026, 9, 28))

    assert _stored(db) == []
    assert result.skipped_non_usd == 1


# --- labelling ----------------------------------------------------------------

def test_an_unattributed_cost_is_named_rather_than_left_blank():
    rows = _parse({"data": [_bucket(SEP27, [_result("0.01")])]})

    # With one project, OpenAI returns null for every attribution field. The
    # label is a grouping key the page shows, so it needs a name.
    assert rows[0].service == UNATTRIBUTED


def test_a_named_project_is_used_as_the_label():
    rows = _parse({"data": [_bucket(SEP27, [
        _result("0.01", project_name="Ally")])]})

    # The day a second project appears, the page shows it rather than folding it
    # into one total.
    assert rows[0].service == "Ally"


def test_a_line_item_wins_over_a_project_name():
    rows = _parse({"data": [_bucket(SEP27, [
        _result("0.01", line_item="gpt-4o-mini, input", project_name="Ally")])]})

    assert rows[0].service == "gpt-4o-mini, input"


# --- parsing is tolerant of shape, strict about money ---------------------------

def test_an_unreadable_amount_is_skipped_not_zeroed():
    rows = _parse({"data": [_bucket(SEP27, [
        _result("not-a-number"),
        _result("1.00", line_item="fine"),
    ])]})

    # Zero is a claim about the bill. A missing row is visibly missing.
    assert [r.service for r in rows] == ["fine"]


def test_a_bucket_with_no_start_time_is_skipped():
    rows = _parse({"data": [{"results": [_result("1.00")]},
                            {"start_time": "nonsense", "results": [_result("1.00")]}]})
    assert rows == []


def test_an_empty_reply_does_not_raise():
    assert _parse({}) == []
    assert _parse({"data": []}) == []


# --- re-running corrects, it does not double -------------------------------------

def test_running_twice_does_not_double_the_spend(db):
    client = FakeClient([_bucket(SEP27, [_result("0.0062")])])

    sync(db, client, days=14, today=date(2026, 9, 28))
    sync(db, client, days=14, today=date(2026, 9, 28))

    rows = _stored(db)
    assert len(rows) == 1
    assert Decimal(str(rows[0]["amount_usd"])) == Decimal("0.0062")


def test_a_restated_day_is_overwritten(db):
    sync(db, FakeClient([_bucket(SEP27, [_result("0.0062")])]),
         days=14, today=date(2026, 9, 28))
    sync(db, FakeClient([_bucket(SEP27, [_result("0.0081")])]),
         days=14, today=date(2026, 9, 28))

    assert Decimal(str(_stored(db)[0]["amount_usd"])) == Decimal("0.0081")


def test_the_result_counts_days_not_rows(db):
    result = sync(db, FakeClient([
        _bucket(SEP27, [_result("0.01", line_item="a"),
                        _result("0.02", line_item="b")]),
        _bucket(SEP28, [_result("0.03", line_item="a")]),
    ]), days=14, today=date(2026, 9, 29))

    assert result.rows_written == 3
    assert result.days_covered == 2
    assert result.total_amount == Decimal("0.06")
