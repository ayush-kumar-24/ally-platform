"""The weekly window against a real database, not the in-memory stand-in.

WHY THIS FILE EXISTS SEPARATELY FROM test_plans.py

Every other plan test runs on InMemoryUsageRepository, which is a dict
comprehension -- it cannot be wrong in the way raw SQL can. The weekly ceiling
is hand-written SQL (`coalesce(sum(tokens_used)) ... between`), and that is the
query production actually runs, so the gate's correctness in the deployed
system rests on text no in-memory test can reach. This was found by sabotage:
replacing the `:s` source parameter with a hardcoded 'chat' in the SQL
repository broke nothing in the whole suite.

SQLite, not Postgres: the window query is ANSI (`sum`, `coalesce`, `between`,
an equality filter) and behaves identically on both. The INSERT is not -- it
uses `on conflict ... do update` with a Postgres-qualified column reference --
so the rows here are written through the ORM instead of through add_tokens.
What is under test is the READ, and it is the real one.
"""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.plans.usage import DailyTokenUsageRow, SqlAlchemyUsageRepository

# Monday 2026-08-03 to Sunday 2026-08-09, and the days either side of it.
WEEK = (date(2026, 8, 3), date(2026, 8, 9))
SUNDAY_BEFORE = date(2026, 8, 2)
MONDAY_AFTER = date(2026, 8, 10)
UID = 7


@pytest.fixture()
def repo():
    """A real session over a real table -- only the engine is a stand-in.

    DailyTokenUsageRow has a foreign key to founders, so the one table is
    created from its own metadata entry rather than create_all(): the founders
    table and the rest of the schema are not what is being tested, and pulling
    them in would make this file fail for reasons that have nothing to do with
    the window query.
    """
    engine = create_engine("sqlite://")
    DailyTokenUsageRow.__table__.create(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield SqlAlchemyUsageRepository(session)
    finally:
        session.close()


def _seed(repo, rows):
    for day, source, tokens in rows:
        repo.db.add(DailyTokenUsageRow(founder_id=UID, usage_date=day,
                                       source=source, tokens_used=tokens))
    repo.db.commit()


def test_the_window_sums_every_day_in_the_week(repo):
    _seed(repo, [(date(2026, 8, 3), "chat", 4_000),
                 (date(2026, 8, 5), "chat", 1_500),
                 (date(2026, 8, 9), "chat", 500)])
    assert repo.get_window_total(UID, *WEEK) == 6_000


def test_the_window_is_inclusive_at_both_ends_and_excludes_the_days_outside(repo):
    """The off-by-one that `between` makes easy, and that would be invisible on
    any seed that avoided the boundary days."""
    _seed(repo, [(SUNDAY_BEFORE, "chat", 9_000),      # last week
                 (date(2026, 8, 3), "chat", 10),      # Monday, counts
                 (date(2026, 8, 9), "chat", 20),      # Sunday, counts
                 (MONDAY_AFTER, "chat", 9_000)])      # next week
    assert repo.get_window_total(UID, *WEEK) == 30


def test_the_window_filters_by_source(repo):
    """Chat and planning are separately budgeted, so one must not see the
    other's spending. This is the case the sabotage run proved nothing covered."""
    _seed(repo, [(date(2026, 8, 4), "chat", 2_000),
                 (date(2026, 8, 4), "planning", 7_000)])
    assert repo.get_window_total(UID, *WEEK, source="chat") == 2_000
    assert repo.get_window_total(UID, *WEEK, source="planning") == 7_000


def test_the_window_filters_by_founder(repo):
    """One founder's week must not be charged to another's ceiling."""
    _seed(repo, [(date(2026, 8, 4), "chat", 1_000)])
    repo.db.add(DailyTokenUsageRow(founder_id=UID + 1, usage_date=date(2026, 8, 4),
                                   source="chat", tokens_used=50_000))
    repo.db.commit()
    assert repo.get_window_total(UID, *WEEK) == 1_000


def test_a_week_with_no_rows_reads_zero_not_none(repo):
    """A founder who has not chatted yet this week has a budget, not an error.

    `sum()` over no rows is NULL in SQL, and `None >= limit` raises a TypeError
    inside the gate -- which would 500 every founder on the first message of
    their week. TWO things stop that: the `coalesce` in the query and the
    `int(used or 0)` around it. Removing either one alone leaves this test
    green, which is the honest statement of what it covers: the repository's
    contract (an int, and 0 for an empty window), not which of the two guards
    is carrying it. Both are deliberate; the call site is entitled to assume
    an int without knowing why.
    """
    assert repo.get_window_total(UID, *WEEK) == 0
    assert isinstance(repo.get_window_total(UID, *WEEK), int)


def test_a_missing_table_reads_zero_rather_than_raising():
    """Same tolerance the rest of the repository has: the usage tables arrive
    with a migration that may not have run yet, and a founder must still be
    able to use the product. Enforcement is gated separately
    (PLAN_ENFORCEMENT_ENABLED), so degrading here cannot unlock a live limit."""
    session = sessionmaker(bind=create_engine("sqlite://"))()   # no tables at all
    try:
        assert SqlAlchemyUsageRepository(session).get_window_total(UID, *WEEK) == 0
    finally:
        session.close()
