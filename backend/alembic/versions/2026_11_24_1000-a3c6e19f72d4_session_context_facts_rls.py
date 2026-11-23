"""Row-level security on session_context_facts -- the table d91c6e4b72aa missed.

Revision ID: a3c6e19f72d4
Revises: b2f6d81c4e97

d91c6e4b72aa enabled founder isolation on every table whose ownership is a
`founder_id` column. `session_context_facts` (created by 62ebd946ebc0) has no
such column -- it is keyed by `session_id` -- so it was never on that list, and
on production it has RLS disabled and no policy: `ally_app` can read and write
every founder's rows. Found by the AWS team on 23 Nov 2026, comparing a scratch
database built from these migrations against staging, where the policy below
had been applied by hand and so existed only there.

THE POLICY INHERITS ISOLATION FROM `sessions`. A fact is visible exactly when
its session is visible, and `sessions` is itself under ally_founder_isolation
(founder_id = get_founder_id() OR app.current_admin). So a founder sees only
facts for their own sessions, the admin RLS context sees all of them, and a
request with neither sees none -- the same rule as every other founder table,
without duplicating the predicate.

Name and expression match the policy already on staging, so running this there
replaces it with an identical one rather than adding a second.

ERASURE STILL WORKS. deletion_executor deletes session_context_facts BEFORE it
deletes sessions, under the admin RLS context, so every row it targets is still
visible at that point. Reverse that order and this policy would hide the rows
and the completeness check would fail the erasure -- loudly, not silently.

Guarded on `ally_app` existing, as a whole, for the reason d91c6e4b72aa gives:
enabling RLS without the policy would deny the table to every non-BYPASSRLS
role, which is worse than leaving it as it was.
"""

from alembic import op
from sqlalchemy import text


revision = "a3c6e19f72d4"
down_revision = "b2f6d81c4e97"
branch_labels = None
depends_on = None


TABLE = "session_context_facts"
POLICY_NAME = "ally_session_context_isolation"
ALLY_APP_ROLE = "ally_app"

# sessions.session_id and session_context_facts.session_id are not the same
# type, hence the text cast -- the same comparison deletion_executor makes.
_SESSION_VISIBLE = (
    "EXISTS (SELECT 1 FROM public.sessions s "
    f"WHERE s.session_id::text = {TABLE}.session_id::text)"
)


def _ally_app_exists() -> bool:
    """Duplicated per-migration on purpose -- see the note in 7c4f0f1a9d2e."""
    return bool(
        op.get_bind()
        .execute(text("SELECT 1 FROM pg_roles WHERE rolname = :role"),
                 {"role": ALLY_APP_ROLE})
        .scalar()
    )


def _table_exists() -> bool:
    return bool(op.get_bind().execute(text("SELECT to_regclass(:t)"),
                                      {"t": f"public.{TABLE}"}).scalar())


def upgrade() -> None:
    if not _table_exists():
        return
    if not _ally_app_exists():
        print(
            f"WARNING [{revision}]: role {ALLY_APP_ROLE!r} does not exist -- "
            f"SKIPPING RLS on {TABLE}. Expected on Supabase and local "
            "development. NOT expected on RDS: if this is RDS, session facts "
            "are not isolated at the database layer."
        )
        return

    op.execute(f'ALTER TABLE public."{TABLE}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'DROP POLICY IF EXISTS "{POLICY_NAME}" ON public."{TABLE}"')
    op.execute(
        f'CREATE POLICY "{POLICY_NAME}" ON public."{TABLE}" '
        f"AS PERMISSIVE FOR ALL TO {ALLY_APP_ROLE} "
        f"USING ({_SESSION_VISIBLE}) WITH CHECK ({_SESSION_VISIBLE})"
    )


def downgrade() -> None:
    if not _table_exists():
        return
    op.execute(f'DROP POLICY IF EXISTS "{POLICY_NAME}" ON public."{TABLE}"')
    op.execute(f'ALTER TABLE public."{TABLE}" DISABLE ROW LEVEL SECURITY')
