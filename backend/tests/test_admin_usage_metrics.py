"""Usage: what founders consumed, and whether we charged them for it.

The page used to read `daily_token_usage`, which is written from two lines in
the chat endpoint and nowhere else -- so the diagnosis, the reports, the
reasoning engines and the daily quote were all missing from "tokens this month",
with nothing on screen to say so. It reads the per-call log now.

Four properties carry the fix:

  * EVERY CALL COUNTS, not just chat.
  * TOKENS AND CALLS COME FROM THE SAME ROWS. The old average divided chat-only
    tokens by every credit charge -- arithmetic on two different sets.
  * CALLS WITH NO FOUNDER ARE REPORTED ON THEIR OWN. Dropping them understates
    what Ally used; spreading them over founders charges people for work they
    did not do.
  * A COST THAT IS MISSING A MODEL'S PRICE SAYS SO, rather than presenting part
    of a founder's cost as all of it.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.admin.usage_metrics import UsageMetricsService
from app.models.llm import LLMCallLog


MODEL = "claude-sonnet-5"


#: Filled in by `_founders_row` below. NOT a constant, and deliberately not a
#: hard-coded id: see that fixture for what hard-coding one cost.
_FOUNDER: dict[str, int] = {}


def founder() -> int:
    """This file's founder, as the database numbered them."""
    return _FOUNDER["id"]


@pytest.fixture(scope="session", autouse=True)
def _founders_row():
    """The per-founder table joins `founders`, so the join needs a row to find.

    THE ID COMES FROM THE DATABASE, NOT FROM HERE. This fixture used to insert
    `founder_id = 7` outright, which on Postgres does not advance the table's id
    sequence -- so a later real signup was handed 7, hit `founders_pkey`, and
    failed. The whole suite shares one database, and this file runs early
    (test_admin_*), so the damage landed on an unrelated test much later in the
    run (the AWS Marketplace journey, which provisions a founder for real) and
    looked for all the world like a flake: it passed alone, passed in small
    groups, and failed in the full run depending on where the sequence had got
    to. Letting the sequence assign the id removes the collision at its source
    rather than papering over it with a `setval`.

    Two branches, chosen by DIALECT rather than by whether the table is there:
    the real schema has `user_id` NOT NULL and a uuid among its forty columns,
    and a scratch SQLite has whatever a previous run left behind. Branching on
    "does the table exist" got that wrong the moment this fixture's own
    minimal table existed -- it then tried the real schema's INSERT against it.

    Creating the table when it is missing is the bargain `_auth_users_table` in
    conftest strikes, for the same reason: a test file should not require a
    database only one machine can produce.
    """
    from uuid import uuid4

    from sqlalchemy import inspect, text

    from app.db.session import engine

    email = f"usage-metrics-{uuid4().hex[:8]}@example.test"

    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            uid = str(uuid4())
            conn.execute(text("insert into auth.users (id, email) values "
                              "(cast(:uid as uuid), :email)"),
                         {"uid": uid, "email": email})
            _FOUNDER["id"] = conn.execute(
                text("insert into founders"
                     " (user_id, full_name, email, plan_type)"
                     " values (cast(:uid as uuid), 'Usage Metrics Test',"
                     "         :email, 'free')"
                     " returning founder_id"),
                {"uid": uid, "email": email},
            ).scalar_one()
        else:
            if not inspect(conn).has_table("founders"):
                conn.execute(text("""
                    create table founders (
                        founder_id integer primary key,
                        full_name varchar(200),
                        email varchar(200),
                        plan_type varchar(20),
                        credits_balance integer
                    )
                """))
            conn.execute(
                text("insert into founders"
                     " (full_name, email, plan_type, credits_balance)"
                     " values ('Usage Metrics Test', :email, 'free', 100)"),
                {"email": email},
            )
            _FOUNDER["id"] = conn.execute(
                text("select founder_id from founders where email = :email"),
                {"email": email},
            ).scalar_one()

    yield

    # Taken away again: the row exists for this file's joins and nothing else,
    # and a founder left behind is one more piece of shared state for the next
    # test to trip over.
    with engine.begin() as conn:
        conn.execute(text("delete from llm_call_log where founder_id = :fid"),
                     {"fid": _FOUNDER["id"]})
        conn.execute(text("delete from founders where founder_id = :fid"),
                     {"fid": _FOUNDER["id"]})
        if conn.dialect.name == "postgresql":
            conn.execute(text("delete from auth.users where email = :email"),
                         {"email": email})


@pytest.fixture
def db():
    from app.db.session import SessionLocal
    session = SessionLocal()
    session.query(LLMCallLog).delete()
    session.commit()
    yield session
    session.query(LLMCallLog).delete()
    session.commit()
    session.close()


def _call(db, **kw):
    row = LLMCallLog(
        task=kw.pop("task", "diagnosis_reasoning"),
        provider=kw.pop("provider", "anthropic"),
        model_id=kw.pop("model_id", MODEL),
        status=kw.pop("status", "ok"),
        created_at=kw.pop("created_at", datetime.now(timezone.utc)),
        **kw,
    )
    db.add(row)
    db.commit()
    return row


# --- every call counts, not just chat ----------------------------------------

def test_a_diagnosis_call_counts_toward_usage(db):
    """THE POINT. Only chat ever wrote to the old table, so a founder could run a
    whole diagnosis and the page would show them as having used nothing."""
    _call(db, task="diagnosis_reasoning", founder_id=founder(),
          input_tokens=1000, output_tokens=200)

    s = UsageMetricsService(db).summary(days=30)

    assert s.calls_period == 1
    assert s.tokens_period == 1200


def test_tokens_count_the_whole_prompt_including_cache(db):
    """input_tokens is the UNCACHED REMAINDER. Counting it alone would report a
    cached prompt as smaller than it was."""
    _call(db, founder_id=founder(), input_tokens=100, output_tokens=50,
          cache_read_tokens=900, cache_write_tokens=200)

    assert UsageMetricsService(db).summary(days=30).tokens_period == 1250


def test_failed_calls_are_left_out_of_consumption(db):
    """A call that errored delivered nothing to the founder. It is still real
    money, which is the AI spend page's question, not this page's."""
    _call(db, founder_id=founder(), status="error", input_tokens=None, output_tokens=None)
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0)

    assert UsageMetricsService(db).summary(days=30).calls_period == 1


# --- one population, one average ----------------------------------------------

def test_the_average_divides_tokens_by_the_calls_they_came_from(db):
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0)
    _call(db, founder_id=founder(), input_tokens=3000, output_tokens=0)

    s = UsageMetricsService(db).summary(days=30)

    # 4000 over 2, not 4000 over however many credit charges exist elsewhere.
    assert s.avg_tokens_per_call == pytest.approx(2000.0)


def test_an_empty_window_does_not_divide_by_zero(db):
    s = UsageMetricsService(db).summary(days=30)

    assert s.calls_period == 0
    assert s.avg_tokens_per_call == 0.0


# --- usage that belongs to nobody ----------------------------------------------

def test_calls_with_no_founder_are_reported_separately(db):
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0)
    _call(db, task="daily_quote_selection", founder_id=None,
          input_tokens=500, output_tokens=0)

    s = UsageMetricsService(db).summary(days=30)

    # Counted in the system total...
    assert s.calls_period == 2
    assert s.tokens_period == 1500
    # ...and named on their own, so they are neither hidden nor billed to anyone.
    assert s.unattributed_calls == 1
    assert s.unattributed_tokens == 500


def test_unattributed_calls_stay_out_of_the_per_founder_table(db):
    _call(db, founder_id=None, input_tokens=500, output_tokens=0)

    # A null founder grouped into the table renders as a nameless row that looks
    # like a bug.
    assert UsageMetricsService(db).top_consumers(days=30) == []


def test_a_founder_view_does_not_pick_up_system_calls(db):
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0)
    _call(db, founder_id=None, input_tokens=500, output_tokens=0)

    s = UsageMetricsService(db).summary(founder(), days=30)

    assert s.tokens_period == 1000
    # Only meaningful system-wide, so not repeated on a founder's own view.
    assert s.unattributed_calls is None


# --- cost, from the one pricing implementation ---------------------------------

def test_cost_is_summed_from_the_per_call_record(db):
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0,
          estimated_cost_usd=Decimal("0.004"))
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0,
          estimated_cost_usd=Decimal("0.006"))

    s = UsageMetricsService(db).summary(days=30)

    # Not recomputed from a rate of this page's own: one pricing implementation
    # in the codebase, so this page is not a second opinion on the AI spend page.
    assert s.cost_usd == pytest.approx(0.01)
    assert s.calls_without_cost == 0


def test_a_call_with_no_price_makes_the_cost_incomplete_and_says_so(db):
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0,
          estimated_cost_usd=Decimal("0.004"))
    _call(db, founder_id=founder(), model_id="gpt-5.4-nano",
          input_tokens=1000, output_tokens=0, estimated_cost_usd=None)

    s = UsageMetricsService(db).summary(days=30)

    assert s.cost_usd == pytest.approx(0.004)
    # The page needs this to avoid presenting part of the cost as the whole.
    assert s.calls_without_cost == 1


def test_a_founders_cost_is_flagged_incomplete_when_a_model_is_unpriced(db):
    _call(db, founder_id=founder(), model_id="gpt-5.4-nano",
          input_tokens=1000, output_tokens=0, estimated_cost_usd=None)

    row = UsageMetricsService(db).top_consumers(days=30)[0]

    assert row["cost_complete"] is False


def test_a_fully_priced_founder_is_not_flagged(db):
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0,
          estimated_cost_usd=Decimal("0.004"))

    row = UsageMetricsService(db).top_consumers(days=30)[0]

    assert row["cost_complete"] is True
    assert row["cost_usd"] == pytest.approx(0.004)


# --- voice: a paid call with no tokens -------------------------------------------

def _voice(db, **kw):
    """A transcription row, as app/services/voice/telemetry.py writes one."""
    from app.services.voice.telemetry import VOICE_TASK

    return _call(db, task=VOICE_TASK, provider="openai", model_id="whisper-1",
                 input_tokens=None, output_tokens=None, **kw)


def test_voice_clips_are_counted_in_minutes_not_tokens(db):
    """THE POINT. Voice typing used to write no row at all. It is a paid call,
    billed per minute of audio, so it is counted -- in its own unit."""
    _voice(db, founder_id=founder(), audio_seconds=Decimal("12.5"))
    _voice(db, founder_id=founder(), audio_seconds=Decimal("7.5"))

    s = UsageMetricsService(db).summary(days=30)

    assert s.voice_calls == 2
    assert s.voice_seconds == pytest.approx(20.0)


def test_a_voice_clip_does_not_dilute_the_tokens_per_call_average(db):
    """A transcription has no prompt. Counting it among the token calls would
    pull "average tokens per call" toward zero in proportion to how much
    founders talk rather than type -- a real number made meaningless."""
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0)
    _voice(db, founder_id=founder(), audio_seconds=Decimal("30"))

    s = UsageMetricsService(db).summary(days=30)

    assert s.calls_period == 1
    assert s.tokens_period == 1000
    assert s.avg_tokens_per_call == pytest.approx(1000.0)


def test_an_unpriced_voice_clip_keeps_the_cost_from_reading_as_complete(db):
    """No published per-minute rate is on file yet, so a founder who talks has
    an unpriced part to their bill. The page must not show the text-only figure
    as their whole cost."""
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0,
          estimated_cost_usd=Decimal("0.004"))
    _voice(db, founder_id=founder(), audio_seconds=Decimal("30"),
           estimated_cost_usd=None)

    s = UsageMetricsService(db).summary(days=30)

    assert s.cost_usd == pytest.approx(0.004)
    assert s.calls_without_cost == 1
    assert UsageMetricsService(db).top_consumers(days=30)[0]["cost_complete"] is False


def test_a_priced_voice_clip_is_counted_as_money_like_any_other_call(db):
    """When the rate goes in, nothing else has to change: cost spans both units
    because it is what we paid, whatever was being billed."""
    _voice(db, founder_id=founder(), audio_seconds=Decimal("60"),
           estimated_cost_usd=Decimal("0.006"))

    s = UsageMetricsService(db).summary(days=30)

    assert s.cost_usd == pytest.approx(0.006)
    assert s.calls_without_cost == 0
    assert s.calls_period == 0  # still not a token call


def test_voice_appears_against_the_founder_in_the_per_founder_table(db):
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0,
          estimated_cost_usd=Decimal("0.004"))
    _voice(db, founder_id=founder(), audio_seconds=Decimal("45"),
           estimated_cost_usd=Decimal("0.0045"))

    row = UsageMetricsService(db).top_consumers(days=30)[0]

    assert row["calls"] == 1              # token calls
    assert row["voice_calls"] == 1
    assert row["voice_seconds"] == pytest.approx(45.0)
    assert row["tokens"] == 1000


def test_voice_is_left_out_of_the_tokens_per_day_chart(db):
    """The chart is drawn in tokens. A transcription would plot as a call with
    no tokens, which reads as a quiet day rather than as a different unit."""
    _voice(db, founder_id=founder(), audio_seconds=Decimal("30"))

    series = UsageMetricsService(db).daily_series(days=2)

    assert [d["calls"] for d in series] == [0, 0]


def test_a_voice_clip_with_no_duration_still_counts_as_a_call(db):
    """The provider does not always report a duration. The call still happened
    and was still billed -- it is the minutes that are unknown, not the call."""
    _voice(db, founder_id=founder(), audio_seconds=None)

    s = UsageMetricsService(db).summary(days=30)

    assert s.voice_calls == 1
    assert s.voice_seconds == pytest.approx(0.0)


# --- the window ------------------------------------------------------------------

def test_the_daily_series_has_no_gaps(db):
    now = datetime.now(timezone.utc)
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0, created_at=now)
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0,
          created_at=now - timedelta(days=4))

    series = UsageMetricsService(db).daily_series(days=5)

    assert len(series) == 5
    # A chart drawn only from days with usage joins the two ends with a straight
    # line and implies steady consumption through the quiet days.
    assert [d["calls"] for d in series] == [1, 0, 0, 0, 1]


def test_calls_outside_the_window_are_excluded(db):
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0,
          created_at=datetime.now(timezone.utc) - timedelta(days=40))

    assert UsageMetricsService(db).summary(days=7).calls_period == 0


def test_the_period_is_honoured_rather_than_a_calendar_month(db):
    """The old page mixed windows: cards said "this month" (so on the 1st they
    reset to almost nothing) while the chart said "last 30 days", both on screen
    and neither labelled."""
    now = datetime.now(timezone.utc)
    _call(db, founder_id=founder(), input_tokens=1000, output_tokens=0,
          created_at=now - timedelta(days=10))

    assert UsageMetricsService(db).summary(days=7).calls_period == 0
    assert UsageMetricsService(db).summary(days=30).calls_period == 1
