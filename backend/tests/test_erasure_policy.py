"""Structural guards on the account-erasure table policy (no database needed).

RETENTION_AND_ERASURE_POLICY.md §3 is only as good as the executor's lists. The
historical bugs were all of one shape -- a founder-scoped table nobody put in
any list (admin_notes, rag_retrieval_log, founder_dna_answers, ...) survived
erasure silently. These tests make that shape a CI failure:

  * every table that carries a founder id -- in the ORM, or in any RLS
    migration's founder list -- has exactly one erasure action;
  * the DELETE order never deletes a parent before a child that references it.
"""

from __future__ import annotations

import importlib

import pytest
from app.privacy import deletion_executor as ex

LAZY = ("app.admin.broadcasts", "app.admin.feature_flags", "app.admin.panel_audit",
        "app.credits.db_models", "app.settings.models", "app.plans.reconciliation",
        "app.plans.usage", "app.achievements.db_models", "app.calendar_sync.db_models",
        "app.consents.db_models", "app.founder_goals.db_models",
        "app.framework_usage.db_models", "app.planning.db_models", "app.vision.db_models")


@pytest.fixture(scope="module")
def metadata():
    import app.main
    import app.models  # noqa: F401
    for m in LAZY:
        importlib.import_module(m)
    from app.db.session import Base
    return Base.metadata


def _migration_founder_tables() -> set[str]:
    from tests.day4_pg_harness import migration_module

    out: set[str] = set(migration_module("d91c6e4b72aa").FOUNDER_TABLES)
    out |= set(migration_module("4aa14aee3a4e").FOUNDER_OWNED)
    m = migration_module("c9f41b8e3a07")
    out |= set(m.FOUNDER_TABLES) | {m.MISS_TABLE}
    # Founder tables whose RLS lives in the migration that creates them.
    out |= {"founder_daily_quotes", "founder_data_keys", "founder_goals", "achievements",
            "vision_territories", "vision_summary", "framework_usage",
            "pending_object_deletions"}
    return out


def test_every_founder_scoped_table_has_an_erasure_action(metadata):
    orm = {t.name for t in metadata.tables.values() if "founder_id" in t.c}
    known = orm | _migration_founder_tables() | {"credit_transactions"}
    policy = ex.policy_tables()
    missing = sorted(known - set(policy))
    assert not missing, f"founder-scoped tables with no erasure policy: {missing}"


def test_no_table_has_two_erasure_actions():
    lists = [set(ex._HARD_DELETE_TABLES), set(ex._SCRUB_SQL), set(ex._RETAIN_AS_IS),
             {"founders"}]
    seen: dict[str, int] = {}
    for i, group in enumerate(lists):
        for t in group:
            assert t not in seen, f"{t} is in two erasure lists"
            seen[t] = i
    assert len(ex._HARD_DELETE_TABLES) == len(set(ex._HARD_DELETE_TABLES))


def test_delete_order_is_children_before_parents(metadata):
    order = {t: i for i, t in enumerate(ex._HARD_DELETE_TABLES)}
    problems = []
    for table in metadata.tables.values():
        if table.name not in order:
            continue
        for fk in table.foreign_keys:
            parent = fk.column.table.name
            if parent in order and parent != table.name and order[parent] < order[table.name]:
                problems.append(f"{parent} is deleted before {table.name} which references it")
    assert not problems, problems


def test_the_two_historical_no_ondelete_fks_stay_ordered():
    order = {t: i for i, t in enumerate(ex._HARD_DELETE_TABLES)}
    assert order["file_uploads"] < order["conversations"]
    assert order["admin_notes"] < order["discovery_calls"]


def test_kept_founder_columns_hold_no_identity():
    for col in ("email", "full_name", "user_id", "phone", "avatar_url", "linkedin_url",
                "cognito_sub", "business_name", "admin_notes", "website"):
        assert not ex.AccountDeletionExecutor._kept(col), col
    for col in ("founder_id", "plan_type", "stage_id", "created_at", "deletion_executed_at"):
        assert ex.AccountDeletionExecutor._kept(col), col
