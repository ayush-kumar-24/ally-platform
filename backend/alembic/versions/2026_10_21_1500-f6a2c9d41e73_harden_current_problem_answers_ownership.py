"""Harden current_problem_answers ownership so RLS cannot be bypassed.

Revision ID: f6a2c9d41e73
Revises: d1a4f8c62b73
Create Date: 2026-10-21 15:00:00.000000

Production audit found that public.current_problem_answers was owned by the
runtime role, ally_app. PostgreSQL table owners bypass row-level security
unless FORCE ROW LEVEL SECURITY is enabled, so a runtime role must not own a
founder-scoped table.

Production was repaired manually by transferring both the table and its
identity sequence to the migration/schema owner. This migration codifies that
repair so a rebuilt or drifted RDS environment cannot silently recreate the
owner-bypass condition.

The owner is CURRENT_USER rather than a hard-coded role name. On production
migrations CURRENT_USER is the privileged migration role; on another Postgres
target it remains the role actually responsible for schema ownership.

Changing ownership can remove the implicit privileges ally_app had merely by
being the owner, so the migration explicitly preserves the DML and sequence
privileges the runtime needs. RLS remains the row-level authorization boundary.

On targets without the RDS-only ally_app role, ownership hardening still runs
but the runtime grants are intentionally skipped.

The downgrade is intentionally non-destructive: handing ownership back to
ally_app would reintroduce the security defect this revision exists to remove.
"""

from alembic import op
from sqlalchemy import text


revision = "f6a2c9d41e73"
down_revision = "d1a4f8c62b73"
branch_labels = None
depends_on = None


ALLY_APP_ROLE = "ally_app"
TABLE = 'public."current_problem_answers"'
SEQUENCE = 'public."current_problem_answers_current_problem_answer_id_seq"'


def _role_exists(role: str) -> bool:
    return bool(
        op.get_bind()
        .execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :role"),
            {"role": role},
        )
        .scalar()
    )


def upgrade() -> None:
    # The runtime role must never own this founder-scoped table: PostgreSQL
    # owners bypass ordinary RLS. Use the migration/schema role as owner.
    op.execute(f"ALTER TABLE {TABLE} OWNER TO CURRENT_USER")
    op.execute(f"ALTER SEQUENCE {SEQUENCE} OWNER TO CURRENT_USER")

    # Keep the table behind RLS even on a drifted target.
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")

    # Ownership transfer removes ally_app's implicit owner privileges. Preserve
    # only the explicit runtime capabilities the application needs; existing
    # RLS policies continue to restrict which founder rows are accessible.
    if _role_exists(ALLY_APP_ROLE):
        op.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {TABLE} "
            f"TO {ALLY_APP_ROLE}"
        )
        op.execute(
            f"GRANT USAGE, SELECT ON SEQUENCE {SEQUENCE} "
            f"TO {ALLY_APP_ROLE}"
        )
    else:
        print(
            f"WARNING [{revision}]: role {ALLY_APP_ROLE!r} does not exist; "
            "skipping RDS runtime grants. Ownership hardening still applied."
        )


def downgrade() -> None:
    # Intentionally irreversible. Reassigning this table to ally_app would
    # restore the RLS owner-bypass condition. Application rollback does not
    # require a database ownership rollback.
    pass
