"""The reconciliation sweep gives up on permanently stuck sessions.

WHY THIS EXISTS

The sweep re-runs "COMPLETED session with no active report" and had no give-up
rule, so a session whose answers can never be classified matched the query
forever and was re-run on every sweep for as long as the row existed. Two
internal test sessions from 16 August did exactly that: measured on a 14-day
Sentry export, 188 of 241 events came from those two dead rows -- 78% of the
entire error inbox, burying everything else. Closing the Sentry issue changed
nothing, because the sweep neither knows nor cares that an issue was closed.

The ordering makes it worse than mere noise: `completed_at ASC` puts the oldest
rows FIRST, so permanently stuck sessions sit at the front of the queue on every
sweep. Enough of them and they fill `limit` and starve the recent sessions the
sweep exists to rescue -- a backlog that can never drain.

Against a real database, not a fake that reads emitted SQL: the condition under
test is a boundary (is a row exactly at the floor still swept?), and a string
match on "completed_at" cannot tell `>=` from `>` or a correct floor from one
computed in the wrong direction.
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.api.v1.reasoning.trigger import (
    _retry_window_floor,
    count_sessions_past_retry_window,
    find_sessions_missing_reports,
)
from app.core.config import settings
from app.db.session import SessionLocal

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def db():
    s = SessionLocal()
    made: list[int] = []
    try:
        yield s, made
    finally:
        s.rollback()
        for fid in made:
            s.execute(text("delete from sessions where founder_id = :f"), {"f": fid})
            s.execute(text("delete from founders where founder_id = :f"), {"f": fid})
        s.commit()
        s.close()


def _stuck_session(db, *, days_ago: float) -> int:
    """A COMPLETED session with no report, finished `days_ago` days ago."""
    s, made = db
    uid = uuid4()
    fid = s.execute(
        text("""insert into founders (user_id, full_name, email)
                values (:u, 'Sweep Test', :e) returning founder_id"""),
        {"u": uid, "e": f"sweep-{uid.hex[:12]}@example.test"},
    ).scalar_one()
    made.append(fid)
    sid = s.execute(
        text("""insert into sessions (founder_id, status, completed_at)
                values (:f, 'completed', :c) returning session_id"""),
        {"f": fid, "c": NOW - timedelta(days=days_ago)},
    ).scalar_one()
    s.commit()
    return sid


def _swept(db, **kw) -> set[int]:
    s, _ = db
    return {sid for _, sid in find_sessions_missing_reports(s, limit=500, **kw)}


# --- the bound itself -------------------------------------------------------


def test_a_recent_stuck_session_is_still_retried(db):
    """The safety net must keep doing its job. This is the case it exists for:
    a container died mid-pipeline an hour ago and the founder has no report."""
    sid = _stuck_session(db, days_ago=1)
    assert sid in _swept(db, max_age_days=14)


def test_a_long_dead_session_is_no_longer_retried(db):
    """The regression. Sessions 5 and 7 were ~100 days old and still being
    re-run every seven hours."""
    sid = _stuck_session(db, days_ago=100)
    assert sid not in _swept(db, max_age_days=14)


def test_the_boundary_is_inclusive_of_the_window(db):
    """A session exactly inside the window is still swept; one just outside is
    not. This is what distinguishes a correct floor from an off-by-one, and it
    is invisible to any test that only greps the generated SQL."""
    inside = _stuck_session(db, days_ago=13.9)
    outside = _stuck_session(db, days_ago=14.1)
    swept = _swept(db, max_age_days=14)
    assert inside in swept
    assert outside not in swept


def test_the_bound_can_be_switched_off(db):
    """0 restores retry-forever. Kept deliberately: the bound is a policy, and a
    deployment that wants the old behaviour should not have to patch code."""
    sid = _stuck_session(db, days_ago=100)
    assert sid in _swept(db, max_age_days=0)
    assert _retry_window_floor(0) is None


def test_the_window_defaults_to_the_configured_setting(db):
    """Passing nothing must read REPORT_RECONCILE_MAX_AGE_DAYS, not a literal
    hidden in the function -- otherwise the setting is decorative."""
    assert settings.REPORT_RECONCILE_MAX_AGE_DAYS > 0
    floor = _retry_window_floor(None)
    # Compared against the clock NOW, not the module-level NOW captured at
    # import. _retry_window_floor reads datetime.now() when it is called, so
    # against an import-time constant the gap is however long the suite has
    # been running -- this test failed in a full-suite run and passed on its
    # own, which is the signature of exactly that.
    expected = datetime.now(timezone.utc) - timedelta(
        days=settings.REPORT_RECONCILE_MAX_AGE_DAYS)
    assert abs((floor - expected).total_seconds()) < 60


# --- giving up stays visible ------------------------------------------------


def test_skipped_sessions_are_counted_not_silently_dropped(db):
    """A row that drops out of the sweep may still have a founder waiting on it.
    A bound nobody can see is indistinguishable from the sweep quietly missing
    rows, which is the exact failure this subsystem was built to prevent."""
    s, _ = db
    before = count_sessions_past_retry_window(s, max_age_days=14)
    _stuck_session(db, days_ago=100)
    _stuck_session(db, days_ago=200)
    assert count_sessions_past_retry_window(s, max_age_days=14) == before + 2


def test_a_recent_session_is_not_counted_as_given_up(db):
    """The counter must mean "past the window", not "pending" -- otherwise the
    log line would report a backlog that is actually being worked."""
    s, _ = db
    before = count_sessions_past_retry_window(s, max_age_days=14)
    _stuck_session(db, days_ago=1)
    assert count_sessions_past_retry_window(s, max_age_days=14) == before


def test_nothing_is_reported_as_given_up_when_the_bound_is_off(db):
    s, _ = db
    _stuck_session(db, days_ago=100)
    assert count_sessions_past_retry_window(s, max_age_days=0) == 0
