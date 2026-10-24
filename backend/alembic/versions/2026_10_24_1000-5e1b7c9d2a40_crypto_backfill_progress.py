"""Step 9: progress and failure tables for the encryption backfill

Revision ID: 5e1b7c9d2a40
Revises: c9e82d4b6f01
Create Date: 2026-10-24 10:00:00

ADDITIVE ONLY. Two bookkeeping tables for `python -m app.jobs.crypto_backfill`
(app/core/crypto/backfill.py, docs/security/STEP9_BACKFILL_PLAN.md):

    crypto_backfill_progress   one row per (field, mode): keyset cursor,
                               counters, status, timestamps. Lets a stopped or
                               crashed run resume where it committed last.
    crypto_backfill_failures   one row per (field, mode, row_pk) that could
                               not be converted, with the error CLASS only.

Neither table holds founder content, ciphertext or a founder_id: `row_pk` is
the source row's primary key and `error_type` is an exception class name. So
neither is founder-scoped and neither needs an erasure action
(tests/test_erasure_policy.py covers tables with a founder_id).

RLS: enabled. With `ally_app` present, a policy lets ally_app use them only
under the admin RLS context (app.current_admin), which is how the job runs.
Without `ally_app` (local, Supabase) RLS is on with no policy, matching
e2b7c4d9a161.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "5e1b7c9d2a40"
down_revision: Union[str, Sequence[str], None] = "c9e82d4b6f01"
branch_labels = None
depends_on = None

PROGRESS = "crypto_backfill_progress"
FAILURES = "crypto_backfill_failures"
ALLY_APP_ROLE = "ally_app"
POLICY_NAME = "crypto_backfill_system_only"
_ADMIN = "COALESCE(NULLIF(current_setting('app.current_admin', true), '')::boolean, false)"


def _ally_app_exists() -> bool:
    """Duplicated per-migration on purpose -- see the note in 7c4f0f1a9d2e."""
    return bool(op.get_bind().execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": ALLY_APP_ROLE}).scalar())


def _has_table(name: str) -> bool:
    return bool(op.get_bind().execute(
        text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{name}"}).scalar())


def upgrade() -> None:
    if not _has_table(PROGRESS):
        op.create_table(
            PROGRESS,
            sa.Column("field", sa.String(100), nullable=False),
            sa.Column("mode", sa.String(16), nullable=False),
            sa.Column("cursor", sa.Text(), nullable=True),
            sa.Column("rows_converted", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("rows_failed", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("status", sa.String(16), nullable=False, server_default="running"),
            sa.Column("last_error_type", sa.String(100), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("field", "mode", name="crypto_backfill_progress_pkey"),
            sa.CheckConstraint("mode IN ('encrypt','decrypt')",
                               name="ck_crypto_backfill_progress_mode"),
            sa.CheckConstraint("status IN ('running','done','stopped','aborted')",
                               name="ck_crypto_backfill_progress_status"),
        )
    if not _has_table(FAILURES):
        op.create_table(
            FAILURES,
            sa.Column("field", sa.String(100), nullable=False),
            sa.Column("mode", sa.String(16), nullable=False),
            sa.Column("row_pk", sa.String(200), nullable=False),
            sa.Column("error_type", sa.String(100), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("field", "mode", "row_pk",
                                    name="crypto_backfill_failures_pkey"),
            sa.CheckConstraint("mode IN ('encrypt','decrypt')",
                               name="ck_crypto_backfill_failures_mode"),
        )
        op.create_index("idx_crypto_backfill_failures_open", FAILURES, ["field", "mode"],
                        postgresql_where=sa.text("resolved_at IS NULL"))

    for table in (PROGRESS, FAILURES):
        op.execute(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY')
    if not _ally_app_exists():
        print(f"[5e1b7c9d2a40] {ALLY_APP_ROLE} absent: RLS enabled on {PROGRESS}, "
              f"{FAILURES} with no policy (the connection role bypasses RLS).")
        return
    for table in (PROGRESS, FAILURES):
        op.execute(f'DROP POLICY IF EXISTS "{POLICY_NAME}" ON public."{table}"')
        op.execute(f'CREATE POLICY "{POLICY_NAME}" ON public."{table}" '
                   f"AS PERMISSIVE FOR ALL TO {ALLY_APP_ROLE} "
                   f"USING ({_ADMIN}) WITH CHECK ({_ADMIN})")
        op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON public."{table}" TO {ALLY_APP_ROLE}')


def downgrade() -> None:
    for table in (FAILURES, PROGRESS):
        if _has_table(table):
            op.drop_table(table)
