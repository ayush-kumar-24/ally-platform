"""A query cannot hold a pooled connection forever, and a dead host fails fast.

WHAT WAS MISSING

`pool_timeout=10` bounds how long a request waits to BORROW a connection.
Nothing bounded how long a query could hold one once it had it. With
DB_POOL_SIZE + DB_POOL_MAX_OVERFLOW = 5 per process, five slow queries are the
entire pool, and every other request then fails at the 10-second checkout --
one bad query taking the whole API down rather than one endpoint. libpq also
defaults to no connect timeout, so an unreachable host hangs rather than errors.

WHAT THESE TESTS GUARD

The statement timeout is deliberately NOT sent on a transaction pooler, where a
startup `options` parameter is either rejected at connect (taking out every
connection) or leaks onto a backend handed to the next client. That omission is
the subtle part and the part most likely to be "tidied up" later, so it is
tested from both directions, including the 5432 URL that gets rewritten to 6543.

The real-database tests at the bottom prove the setting is actually in force
rather than merely present in a dict -- and that batch jobs can still raise it,
which is what keeps the 60-second crypto backfill working.
"""

import time

import pytest
from sqlalchemy import text

from app.core.config import settings
from app.db.session import SessionLocal, build_connect_args, engine

POOLER = "postgresql+psycopg://postgres.abc:pw@aws-1-eu-west-2.pooler.supabase.com"
RDS = "postgresql+psycopg://u:pw@ally.abc123.ap-south-1.rds.amazonaws.com:5432/ally"

DEFAULTS = {"statement_timeout_ms": 30_000, "connect_timeout_seconds": 10}


# --- what a direct connection gets -----------------------------------------


def test_a_direct_connection_carries_the_statement_timeout():
    args = build_connect_args(RDS, **DEFAULTS)
    assert args["options"] == "-c statement_timeout=30000"


def test_a_direct_connection_carries_the_connect_timeout():
    assert build_connect_args(RDS, **DEFAULTS)["connect_timeout"] == 10


def test_a_direct_connection_leaves_prepared_statements_alone():
    """They are a straight win off a pooler; only 6543 disables them."""
    assert "prepare_threshold" not in build_connect_args(RDS, **DEFAULTS)


# --- what a transaction pooler must NOT get --------------------------------


def test_a_transaction_pooler_is_not_sent_a_statement_timeout():
    """The whole point. `options` on a transaction pooler is either refused at
    connect -- every connection, not one -- or applied to a shared backend."""
    args = build_connect_args(f"{POOLER}:6543/postgres", **DEFAULTS)
    assert "options" not in args


def test_a_session_pooler_url_is_also_covered_after_the_rewrite():
    """A *.pooler.supabase.com URL written as 5432 is moved to 6543 before the
    engine is built, so the check must run against the moved URL. Testing only
    the 6543 spelling would pass while production-on-pooler broke."""
    from app.db.session import runtime_database_url

    moved, _ = runtime_database_url(f"{POOLER}:5432/postgres")
    assert "options" not in build_connect_args(moved, **DEFAULTS)


def test_a_transaction_pooler_still_gets_the_connect_timeout():
    """Skipping `options` must not take the handshake bound with it: that one
    is applied before any pooling decision and is safe everywhere."""
    args = build_connect_args(f"{POOLER}:6543/postgres", **DEFAULTS)
    assert args["connect_timeout"] == 10
    assert args["prepare_threshold"] is None


# --- both are switchable ---------------------------------------------------


def test_zero_disables_the_statement_timeout():
    """Kept deliberately: this is a policy, and a deployment that hits a
    legitimately slow query should be able to lift it without a code change."""
    args = build_connect_args(RDS, statement_timeout_ms=0, connect_timeout_seconds=10)
    assert "options" not in args


def test_zero_disables_the_connect_timeout():
    args = build_connect_args(RDS, statement_timeout_ms=30_000, connect_timeout_seconds=0)
    assert "connect_timeout" not in args


def test_the_engine_was_built_from_the_settings_not_from_literals():
    """Otherwise the settings are decorative. Compares what the module actually
    passed to create_engine against what the settings say it should be."""
    from app.db.session import _connect_args

    assert settings.DB_STATEMENT_TIMEOUT_MS > 0
    assert settings.DB_CONNECT_TIMEOUT_SECONDS > 0
    assert _connect_args == build_connect_args(
        str(engine.url),
        statement_timeout_ms=settings.DB_STATEMENT_TIMEOUT_MS,
        connect_timeout_seconds=settings.DB_CONNECT_TIMEOUT_SECONDS,
    )


# --- against a real database ------------------------------------------------


def test_the_timeout_is_actually_in_force_on_a_connection():
    """A dict is not a guarantee. Ask Postgres what it thinks the limit is."""
    with engine.connect() as conn:
        seen = conn.execute(text("show statement_timeout")).scalar()
    assert seen == "30s", seen


def test_a_query_past_the_limit_is_cancelled():
    """The behaviour, not the setting. Uses a sleep just over the limit, so a
    wrong unit (30ms, 30min) fails this rather than passing by luck."""
    with engine.connect() as conn:
        started = time.monotonic()
        with pytest.raises(Exception) as caught:
            conn.execute(text("select pg_sleep(32)"))
        elapsed = time.monotonic() - started
    assert "statement timeout" in str(caught.value).lower(), str(caught.value)[:200]
    assert 25 < elapsed < 40, f"cancelled after {elapsed:.1f}s, expected ~30"


def test_a_batch_job_can_still_raise_it_per_transaction():
    """`SET LOCAL` overrides the connection default. This is what keeps the
    crypto backfill's 60-second batches working, and it is the documented way
    for any future job to ask for more rather than lifting the global."""
    with SessionLocal() as db:
        db.execute(text("SET LOCAL statement_timeout = 60000"))
        assert db.execute(text("show statement_timeout")).scalar() == "1min"
        db.rollback()


def test_the_raise_does_not_outlive_its_transaction():
    """SET LOCAL, not SET: if it leaked, one batch job would silently lift the
    limit for every later request on that pooled connection."""
    with SessionLocal() as db:
        db.execute(text("SET LOCAL statement_timeout = 60000"))
        db.rollback()
        assert db.execute(text("show statement_timeout")).scalar() == "30s"
