"""Migration c2d8e4f1a937's downgrade, against a real PostgreSQL built by the
Day 4 harness (the real RLS migrations, the ally_app role and its policies).

  * With licence data present the downgrade REFUSES, says what to do instead,
    and changes nothing: both tables, the licence row, its handle and the RLS
    policy are all still there afterwards.
  * With no licence data it drops both tables cleanly, and the upgrade then
    recreates them with RLS and policies -- the round trip still works.

Opt-in: ALLY_DAY4_PG_DSN must name a throwaway database (*test* / *scratch*).
The module rebuilds that database's schema, like every Day 4 module.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import text

DSN = os.environ.get("ALLY_DAY4_PG_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="ALLY_DAY4_PG_DSN not set (needs a throwaway Postgres)")

REVISION = "c2d8e4f1a937"
CUSTOMERS = "aws_marketplace_customers"
HANDLES = "aws_marketplace_registration_handles"


@pytest.fixture(scope="module")
def engine():
    from tests import day4_pg_harness as harness
    eng = harness.build(DSN)
    yield eng
    eng.dispose()


def _state(engine) -> dict:
    with engine.connect() as c:
        tables = {t: c.execute(text("SELECT to_regclass(:t) IS NOT NULL"),
                               {"t": f"public.{t}"}).scalar() for t in (CUSTOMERS, HANDLES)}
        out = {"tables": tables}
        if tables[CUSTOMERS]:
            out["licences"] = c.execute(text(f"SELECT count(*) FROM {CUSTOMERS}")).scalar()
            out["handles"] = c.execute(text(f"SELECT count(*) FROM {HANDLES}")).scalar()
            out["policies"] = sorted(r[0] for r in c.execute(text(
                "SELECT tablename || ':' || policyname FROM pg_policies "
                "WHERE tablename IN (:a, :b)"), {"a": CUSTOMERS, "b": HANDLES}))
            out["rls"] = sorted(r[0] for r in c.execute(text(
                "SELECT relname FROM pg_class WHERE relrowsecurity AND relname IN (:a, :b)"),
                {"a": CUSTOMERS, "b": HANDLES}))
    return out


def test_downgrade_refuses_while_licence_data_exists_and_changes_nothing(engine):
    from tests.day4_pg_harness import run_migration

    with engine.begin() as c:
        cid = c.execute(text(
            f"INSERT INTO {CUSTOMERS} (product_code, customer_aws_account_id, license_arn) "
            "VALUES ('prod-mig', '111122223333', "
            "'arn:aws:license-manager::111122223333:license:l-mig') RETURNING customer_id")
        ).scalar_one()
        c.execute(text(f"INSERT INTO {HANDLES} (customer_id, handle_hash, expires_at) "
                       "VALUES (:c, repeat('a', 64), now() + interval '1 hour')"), {"c": cid})
    before = _state(engine)
    assert before["licences"] == 1 and before["policies"]

    # By name: run_migration loads its own copy of the migration module, so the
    # class object differs from one loaded here.
    with pytest.raises(RuntimeError) as info:
        run_migration(engine, REVISION, "downgrade")
    assert type(info.value).__name__ == "MarketplaceLicenceDataPresent"

    message = str(info.value)
    assert "refusing to downgrade" in message and "1 AWS Marketplace licence" in message
    assert "LEAVE these tables in place" in message
    assert _state(engine) == before            # tables, row, handle, RLS, policies


def test_downgrade_and_upgrade_round_trip_on_an_empty_database(engine):
    from tests.day4_pg_harness import run_migration

    with engine.begin() as c:
        c.execute(text(f"DELETE FROM {CUSTOMERS}"))   # handles cascade
    before = _state(engine)
    assert before["licences"] == 0 and before["handles"] == 0

    run_migration(engine, REVISION, "downgrade")
    assert _state(engine) == {"tables": {CUSTOMERS: False, HANDLES: False}}

    run_migration(engine, REVISION, "upgrade")
    after = _state(engine)
    assert after["tables"] == {CUSTOMERS: True, HANDLES: True}
    assert after["rls"] == [CUSTOMERS, HANDLES]
    assert after["policies"] == before["policies"]
