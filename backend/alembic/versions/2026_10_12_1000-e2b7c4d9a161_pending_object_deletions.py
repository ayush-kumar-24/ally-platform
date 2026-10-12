"""Day 4: pending_object_deletions retry queue, erased_identities tombstones

Revision ID: e2b7c4d9a161
Revises: d8a3f1c05b42
Create Date: 2026-10-12 10:00:00

ADDITIVE ONLY: two new tables, one added GRANT (DELETE on support_bot_misses to
ally_app, for erasure) and the missing founder-isolation policy on
founder_daily_quotes; no change to any existing column or row.

`pending_object_deletions` names stored objects (S3 keys / prefixes, local
upload files) whose database rows were deleted by account erasure, conversation
or attachment hard delete, or raw-chat retention. It is written in the same
transaction as the row delete and drained after commit; a row is removed only
once its object is confirmed gone. See app/lifecycle/object_deletions.py.

`erased_identities` holds SHA-256 hashes of erased founders' identity-provider
subjects (random uuids), so auth can refuse a token for an erased account after
founders.user_id has been replaced (D-91). See app/lifecycle/erased_identities.py.

RLS: pending_object_deletions is founder-scoped like every other founder table. With `ally_app` present
(RDS) the standard ally_founder_isolation policy is created; the drain runs as a
system job under the admin RLS context. Without `ally_app` (local, Supabase),
RLS is enabled with no policy, matching c4e7a2d91f30.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "e2b7c4d9a161"
down_revision: Union[str, Sequence[str], None] = "d8a3f1c05b42"
branch_labels = None
depends_on = None

TABLE = "pending_object_deletions"
ALLY_APP_ROLE = "ally_app"
POLICY_NAME = "ally_founder_isolation"


def _ally_app_exists() -> bool:
    """Duplicated per-migration on purpose -- see the note in 7c4f0f1a9d2e."""
    return bool(
        op.get_bind()
        .execute(text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": ALLY_APP_ROLE})
        .scalar()
    )


def _has_table() -> bool:
    return bool(op.get_bind().execute(
        text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{TABLE}"}).scalar())


def upgrade() -> None:
    if not _has_table():
        op.create_table(
            TABLE,
            sa.Column("deletion_id", sa.BigInteger, primary_key=True, autoincrement=True),
            sa.Column("founder_id", sa.Integer, nullable=True),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("ref", sa.String(600), nullable=False),
            sa.Column("reason", sa.String(32), nullable=False),
            sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
            sa.Column("last_error_type", sa.String(100), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
            sa.CheckConstraint(
                "kind IN ('s3_object','s3_prefix','local_file','local_glob')",
                name="ck_pending_object_deletions_kind"),
            sa.CheckConstraint(
                "reason IN ('erasure','conversation_delete','attachment_delete','retention')",
                name="ck_pending_object_deletions_reason"),
        )
        op.create_index("uq_pending_object_deletions_ref", TABLE, ["kind", "ref"], unique=True)
        op.create_index("idx_pending_object_deletions_founder", TABLE, ["founder_id"])

    if not op.get_bind().execute(
            text("SELECT to_regclass('public.erased_identities') IS NOT NULL")).scalar():
        op.create_table(
            "erased_identities",
            sa.Column("identity_hash", sa.String(64), primary_key=True),
            sa.Column("erased_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
        )
    op.execute('ALTER TABLE public."erased_identities" ENABLE ROW LEVEL SECURITY')

    op.execute(f'ALTER TABLE public."{TABLE}" ENABLE ROW LEVEL SECURITY')
    if not _ally_app_exists():
        print(f"[e2b7c4d9a161] {ALLY_APP_ROLE} absent: RLS enabled on {TABLE} "
              "with no policy (the connection role bypasses RLS).")
        return

    predicate = (
        "(founder_id = public.get_founder_id()) OR "
        "(COALESCE(NULLIF(current_setting('app.current_admin', true), '')::boolean, false))"
    )
    op.execute(f'DROP POLICY IF EXISTS "{POLICY_NAME}" ON public."{TABLE}"')
    op.execute(
        f'CREATE POLICY "{POLICY_NAME}" ON public."{TABLE}" '
        f"AS PERMISSIVE FOR ALL TO {ALLY_APP_ROLE} "
        f"USING ({predicate}) WITH CHECK ({predicate})"
    )
    op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON public."{TABLE}" TO {ALLY_APP_ROLE}')
    op.execute(f"GRANT USAGE, SELECT ON SEQUENCE public.{TABLE}_deletion_id_seq "
               f"TO {ALLY_APP_ROLE}")

    # erased_identities holds SHA-256 hashes of random uuids and nothing else:
    # every request's auth check may read it (it has no founder to scope by);
    # only a system actor (the erasure job, admin RLS context) may add to it.
    op.execute('DROP POLICY IF EXISTS "erased_identities_read" ON public."erased_identities"')
    op.execute(f'CREATE POLICY "erased_identities_read" ON public."erased_identities" '
               f"AS PERMISSIVE FOR SELECT TO {ALLY_APP_ROLE} USING (true)")
    op.execute('DROP POLICY IF EXISTS "erased_identities_system_insert" '
               'ON public."erased_identities"')
    op.execute(
        f'CREATE POLICY "erased_identities_system_insert" ON public."erased_identities" '
        f"AS PERMISSIVE FOR INSERT TO {ALLY_APP_ROLE} WITH CHECK "
        "(COALESCE(NULLIF(current_setting('app.current_admin', true), '')::boolean, false))")
    op.execute(f'GRANT SELECT, INSERT ON public."erased_identities" TO {ALLY_APP_ROLE}')

    # Account erasure deletes a founder's support_bot_misses rows (their own
    # questions). c7a3f92e651b granted ally_app SELECT and INSERT only, so the
    # erasure run would be refused there and abort -- correctly, but forever.
    # Founder isolation is unchanged: the RLS policy still scopes the DELETE.
    if op.get_bind().execute(text("SELECT to_regclass('public.support_bot_misses') IS NOT NULL")
                             ).scalar():
        op.execute(f'GRANT DELETE ON public."support_bot_misses" TO {ALLY_APP_ROLE}')

    # founder_daily_quotes (b4f2a91c7e63) is founder-scoped and was created with
    # no RLS at all -- the only founder table without it, found by the Day 4
    # cross-founder RLS test. Same policy as every other founder table. Its two
    # users are already covered: the assign-daily-quotes job runs under the
    # admin RLS context, and the dashboard reads under the founder's own.
    if op.get_bind().execute(text("SELECT to_regclass('public.founder_daily_quotes') IS NOT NULL")
                             ).scalar():
        op.execute('ALTER TABLE public."founder_daily_quotes" ENABLE ROW LEVEL SECURITY')
        op.execute(f'DROP POLICY IF EXISTS "{POLICY_NAME}" ON public."founder_daily_quotes"')
        op.execute(
            f'CREATE POLICY "{POLICY_NAME}" ON public."founder_daily_quotes" '
            f"AS PERMISSIVE FOR ALL TO {ALLY_APP_ROLE} "
            f"USING ({predicate}) WITH CHECK ({predicate})"
        )


def downgrade() -> None:
    """Drops both tables.

    Any object still in the queue is forgotten, so drain it first
    (POST /internal/jobs/drain-object-deletions until `remaining_count` is 0).
    Without erased_identities, a token for an already erased account looks like
    an unprovisioned one again.

    The founder_daily_quotes policy and the support_bot_misses grant are left in
    place: removing founder isolation is never a rollback."""
    op.drop_table("erased_identities")
    op.drop_index("idx_pending_object_deletions_founder", table_name=TABLE)
    op.drop_index("uq_pending_object_deletions_ref", table_name=TABLE)
    op.drop_table(TABLE)
