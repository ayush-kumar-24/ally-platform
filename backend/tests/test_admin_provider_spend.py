"""The AI spend page's provider tabs: what we will actually be billed.

This reads the providers' own cost figures, not our per-call estimate, so the
properties worth pinning are not arithmetic ones:

  * NO ROWS IS NOT ZERO SPEND. A provider nobody fetched and a provider that
    genuinely cost nothing both total $0.00. Only one of them is fine, and the
    page can only say which if the service keeps them apart.
  * A FAILED QUERY IS NOT A QUIET MONTH. Unreadable means "—", never 0 -- a
    zero gets acted on, a blank gets fixed.
  * A TOTAL IS ONLY AS CURRENT AS ITS OLDEST ROW, because all three providers
    restate recent days and a four-day-old figure looks exactly like a fresh
    one.

These run on their own SQLite table rather than the app's session: the service
is raw SQL over one table with no ORM model, so a self-contained table tests the
real statements without needing Postgres.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.admin.provider_spend import PROVIDERS, ProviderSpendService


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

JAN = date(2026, 10, 1)
FEB = date(2026, 10, 31)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")       # in-memory, per test
    with engine.begin() as conn:
        conn.execute(text(DDL))
    session = Session(engine)
    yield session
    session.close()


def _row(db, provider, day, service, amount, *, fetched_at=None):
    db.execute(
        text("insert into provider_spend_daily"
             " (provider, usage_date, service, amount_usd, currency, fetched_at)"
             " values (:p, :d, :s, :a, 'USD', :f)"),
        {"p": provider, "d": day, "s": service, "a": amount,
         "f": fetched_at or datetime.now(timezone.utc)},
    )
    db.commit()


# --- no rows is not zero spend ----------------------------------------------

def test_a_provider_with_no_rows_is_named_as_missing(db):
    _row(db, "anthropic", JAN, "claude-sonnet-5", 3.0)

    window = ProviderSpendService(db).window(start=JAN, end=FEB)

    assert window.total_usd == 3.0
    # openai and aws were never fetched -- that is not the same as costing $0,
    # and the page has to be able to say so.
    assert sorted(window.missing) == ["aws", "openai"]


def test_a_provider_that_genuinely_spent_nothing_is_not_missing(db):
    _row(db, "anthropic", JAN, "claude-sonnet-5", 3.0)
    _row(db, "openai", JAN, "gpt-5.4-nano", 0)

    window = ProviderSpendService(db).window(start=JAN, end=FEB)

    # openai HAS been fetched and really did cost nothing. Reporting it as
    # missing would send someone to debug a key that is working fine.
    assert window.missing == ["aws"]
    assert [t.provider for t in window.by_provider if t.amount_usd == 0] == ["openai"]


def test_rows_outside_the_window_do_not_count_as_fetched(db):
    _row(db, "openai", date(2026, 9, 1), "gpt-5.4-nano", 12.0)

    window = ProviderSpendService(db).window(start=JAN, end=FEB)

    assert window.total_usd == 0.0
    assert "openai" in window.missing


# --- a failed query is not a quiet month ------------------------------------

def test_an_unreadable_table_reports_unavailable_rather_than_zero(db):
    db.execute(text("drop table provider_spend_daily"))
    db.commit()

    window = ProviderSpendService(db).window(start=JAN, end=FEB)

    assert window.unavailable is True
    # The page renders "—" off this flag. Without it, a dropped table and a
    # month of no spending are the same screen.
    assert window.total_usd == 0.0
    assert window.by_provider == []


# --- the tabs ----------------------------------------------------------------

def test_the_all_tab_sums_every_provider(db):
    _row(db, "anthropic", JAN, "claude-sonnet-5", 3.0)
    _row(db, "openai", JAN, "gpt-5.4-nano", 0.5)
    _row(db, "aws", JAN, "Amazon Elastic Compute Cloud - Compute", 41.25)

    window = ProviderSpendService(db).window(start=JAN, end=FEB)

    assert window.provider is None
    assert window.total_usd == 44.75
    assert window.missing == []
    assert [t.provider for t in window.by_provider] == ["aws", "anthropic", "openai"]


def test_a_provider_tab_excludes_the_others(db):
    _row(db, "anthropic", JAN, "claude-sonnet-5", 3.0)
    _row(db, "aws", JAN, "Amazon RDS Service", 41.25)

    window = ProviderSpendService(db).window(start=JAN, end=FEB, provider="aws")

    assert window.total_usd == 41.25
    assert [t.provider for t in window.by_provider] == ["aws"]
    # Asked about one provider, told about one provider: the others are not
    # "missing" from a tab that never claimed to cover them.
    assert window.missing == []


def test_an_unknown_provider_is_shown_empty_rather_than_raising(db):
    _row(db, "anthropic", JAN, "claude-sonnet-5", 3.0)

    window = ProviderSpendService(db).window(start=JAN, end=FEB, provider="vercel")

    assert window.total_usd == 0.0
    assert window.missing == ["vercel"]
    assert window.unavailable is False


def test_every_tab_the_page_shows_is_a_provider_the_service_knows(db):
    # The page's tabs and the service's provider list are the same list, so a
    # tab can never be added without a fetcher behind it.
    assert PROVIDERS == ("anthropic", "openai", "aws")


# --- freshness ----------------------------------------------------------------

def test_a_total_reports_its_oldest_fetch_not_its_newest(db):
    stale = datetime.now(timezone.utc) - timedelta(days=5)
    fresh = datetime.now(timezone.utc)
    _row(db, "aws", JAN, "Amazon RDS Service", 10.0, fetched_at=stale)
    _row(db, "aws", date(2026, 10, 2), "Amazon RDS Service", 10.0, fetched_at=fresh)

    window = ProviderSpendService(db).window(start=JAN, end=FEB, provider="aws")
    total = window.by_provider[0]

    assert total.oldest_fetched_at is not None
    assert total.oldest_fetched_at < total.newest_fetched_at
    # A $20 total of which half was read five days ago is not a $20 figure
    # anyone should read as current.
    assert (total.newest_fetched_at - total.oldest_fetched_at).days >= 4


def test_a_provider_whose_newest_row_is_old_is_flagged_stale(db):
    old = datetime.now(timezone.utc) - timedelta(hours=72)
    _row(db, "openai", JAN, "gpt-5.4-nano", 2.0, fetched_at=old)
    _row(db, "anthropic", JAN, "claude-sonnet-5", 2.0)

    window = ProviderSpendService(db).window(start=JAN, end=FEB)

    # The daily job has not run for openai. Spending did not stop; fetching did.
    assert window.stale == ["openai"]


# --- shape of the answer ------------------------------------------------------

def test_the_service_breakdown_leads_with_the_biggest_line(db):
    _row(db, "aws", JAN, "AWS Data Transfer", 1.10)
    _row(db, "aws", JAN, "Amazon Elastic Compute Cloud - Compute", 41.25)
    _row(db, "aws", JAN, "Amazon Simple Storage Service", 0.40)

    window = ProviderSpendService(db).window(start=JAN, end=FEB, provider="aws")

    assert [s.service for s in window.by_service] == [
        "Amazon Elastic Compute Cloud - Compute",
        "AWS Data Transfer",
        "Amazon Simple Storage Service",
    ]


def test_the_daily_series_runs_oldest_first(db):
    _row(db, "anthropic", date(2026, 10, 3), "claude-sonnet-5", 3.0)
    _row(db, "anthropic", date(2026, 10, 1), "claude-sonnet-5", 1.0)
    _row(db, "anthropic", date(2026, 10, 2), "claude-sonnet-5", 2.0)

    window = ProviderSpendService(db).window(start=JAN, end=FEB)

    assert [p.amount_usd for p in window.daily] == [1.0, 2.0, 3.0]


def test_a_reversed_date_range_is_read_the_way_it_was_meant(db):
    _row(db, "anthropic", JAN, "claude-sonnet-5", 3.0)

    window = ProviderSpendService(db).window(start=FEB, end=JAN)

    # A swapped range is a caller's slip, not a reason to show an empty month.
    assert window.total_usd == 3.0
    assert window.start == JAN and window.end == FEB


def test_a_credit_is_kept_as_a_negative_rather_than_dropped(db):
    _row(db, "aws", JAN, "Amazon Elastic Compute Cloud - Compute", 41.25)
    _row(db, "aws", JAN, "Refund", -10.00)

    window = ProviderSpendService(db).window(start=JAN, end=FEB, provider="aws")

    # AWS posts credits and refunds as negative amounts. Clamping them at zero
    # would overstate the bill.
    assert window.total_usd == 31.25
    assert min(s.amount_usd for s in window.by_service) == -10.0


def test_fractions_of_a_cent_are_not_rounded_away(db):
    # A day of one cheap model really does cost this little; rounding to cents
    # reports it as free and the provider tab reads $0.00 for live traffic.
    _row(db, "openai", JAN, "gpt-5.4-nano", 0.000412)

    window = ProviderSpendService(db).window(start=JAN, end=FEB, provider="openai")

    assert window.total_usd == 0.000412
    assert "openai" not in window.missing


def test_days_covered_counts_days_not_rows(db):
    _row(db, "aws", JAN, "Amazon RDS Service", 1.0)
    _row(db, "aws", JAN, "AWS Data Transfer", 2.0)
    _row(db, "aws", date(2026, 10, 2), "Amazon RDS Service", 3.0)

    window = ProviderSpendService(db).window(start=JAN, end=FEB, provider="aws")

    # Three rows, two days. The page says "2 days covered" so a half-fetched
    # month cannot read as a full one.
    assert window.by_provider[0].days_covered == 2
    assert window.by_provider[0].first_date == JAN
    assert window.by_provider[0].last_date == date(2026, 10, 2)
