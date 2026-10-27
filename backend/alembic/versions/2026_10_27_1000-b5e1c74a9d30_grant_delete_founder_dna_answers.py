"""grant delete on founder_dna_answers to ally_app

Revision ID: b5e1c74a9d30
Revises: d7b4f29c1e85

`ally_app` holds DELETE on nine of the ten tables the diagnosis reset clears,
and not on `founder_dna_answers`. Confirmed in production on 2026-10-27:

    psycopg2.errors.InsufficientPrivilege:
    permission denied for table founder_dna_answers
    [SQL: delete from founder_dna_answers where founder_id = %(fid)s]

THIS IS NOT ONLY AN ADMIN CONVENIENCE. Two paths delete that table and both
are broken by the gap:

  * admin/users_db_repository.py::reset_diagnosis -- the panel's "Reset
    diagnosis" button, which 500s. It deletes inside one transaction and
    rolls back on the exception, so nothing is half-deleted; the founder's
    diagnosis is simply never reset.
  * privacy/deletion_executor.py -- the account erasure sweep, whose table
    list also carries `founder_dna_answers`. `run()` rolls back and re-raises
    on any failure, so an erasure for a founder who has Founder DNA answers
    does not silently skip the table: it fails outright and the erasure never
    completes. That is a DPDP obligation, not a convenience, which is why this
    is worth a migration of its own rather than waiting to be bundled.

NARROW ON PURPOSE. One table, one privilege. No blanket grant across the
schema, and nothing granted on tables these paths do not delete from -- some
tables lack DELETE deliberately (audit and consent evidence are meant to be
append-only), and a well-meant sweep of "everything the app might need" would
quietly undo that.

The audit below is therefore a REPORT, not a fix: it prints any other table in
either delete path that `ally_app` cannot DELETE from, so the next instance of
this bug is found here rather than in production six weeks later. Deciding
what to do about anything it names is a human's call, not this migration's.

RLS IS UNAFFECTED. Row-level security and table privileges are separate
mechanisms. The admin path already widens RLS correctly -- verified in
production, admin context true -- and this grant does not touch any policy, so
founder isolation is exactly as it was. A GRANT cannot bypass RLS.

GUARDED ON THE ROLE EXISTING, following f2f3d7d7ce11: `ally_app` is
infrastructure provisioned outside Alembic on RDS and absent on Supabase, so
an unguarded GRANT aborts `alembic upgrade head` there -- and the Dockerfile
runs the upgrade on container start, so that blocks every deploy.
"""

from sqlalchemy import text

from alembic import op

revision = "b5e1c74a9d30"
down_revision = "d7b4f29c1e85"
branch_labels = None
depends_on = None

ALLY_APP_ROLE = "ally_app"

#: The one table this migration grants on.
TARGET_TABLE = "founder_dna_answers"

#: Tables checked by the report below. The diagnosis-reset list is complete
#: (kept in step with admin/users_db_repository.py::_DIAGNOSIS_TABLES); the
#: erasure list is the founder-data tables from privacy/deletion_executor.py,
#: not every row it touches. The report is a warning, so a name missing here
#: costs a warning that was not printed, never a wrong grant.
DELETE_PATH_TABLES: tuple[str, ...] = (
    # diagnosis reset
    "report_shares", "internal_intelligence_reports", "founder_reports",
    "detected_root_causes", "answers", "stage_assessments",
    "founder_dna_answers", "current_problem_answers", "rag_retrieval_log",
    "sessions",
    # account erasure (the rest of its list)
    "founder_feedback", "admin_notes", "discovery_calls", "messages",
    "conversations", "file_uploads", "founder_memory", "founder_memory_events",
    "suggestions", "suggestion_feedback", "founder_context",
    "founder_dimension_profile", "planning_reminders", "planning_tasks",
    "planning_goals", "planning_plans", "achievements", "founder_goals",
    "framework_usage", "vision_territories", "vision_summary", "daily_actions",
    "notifications", "founder_visual_choices", "founder_daily_quotes",
    "founder_settings", "feature_flag_overrides", "broadcast_reads",
)


def _ally_app_exists(bind) -> bool:
    return bool(
        bind.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :role"),
                     {"role": ALLY_APP_ROLE}).scalar()
    )


def _report_other_gaps(bind) -> None:
    """Print any other table in a delete path ally_app cannot DELETE from.

    has_table_privilege answers for tables that exist; anything missing from
    this database is skipped rather than failing the migration, since the two
    lists span features that are not all present on every target.
    """
    missing = []
    for table in DELETE_PATH_TABLES:
        if table == TARGET_TABLE:
            continue
        exists = bind.execute(
            text("SELECT to_regclass(:qualified)"),
            {"qualified": f"public.{table}"}).scalar()
        if not exists:
            continue
        allowed = bind.execute(
            text("SELECT has_table_privilege(:role, :qualified, 'DELETE')"),
            {"role": ALLY_APP_ROLE, "qualified": f"public.{table}"}).scalar()
        if not allowed:
            missing.append(table)

    if missing:
        print(f"WARNING [{revision}]: {ALLY_APP_ROLE!r} also lacks DELETE on: "
              f"{', '.join(missing)}. NOT granted here -- this migration is "
              "deliberately one table wide. Each of these will fail the same "
              "way when its delete path runs; decide on them explicitly.")
    else:
        print(f"[{revision}]: every other table in the diagnosis-reset and "
              f"erasure delete paths already allows DELETE for {ALLY_APP_ROLE!r}.")


def upgrade() -> None:
    bind = op.get_bind()
    if not _ally_app_exists(bind):
        # Loud, not silent: on RDS this skipping would leave the panel button
        # and account erasure broken while the deploy reports success.
        print(
            f"WARNING [{revision}]: role {ALLY_APP_ROLE!r} does not exist on "
            "this database -- skipping the DELETE grant. EXPECTED on Supabase "
            "(own native RLS), NOT expected on RDS, where the role is "
            "provisioned as infrastructure. If this is RDS, investigate before "
            "trusting the diagnosis reset or account erasure."
        )
        return

    op.execute(f"GRANT DELETE ON TABLE public.{TARGET_TABLE} TO {ALLY_APP_ROLE}")
    print(f"[{revision}]: granted DELETE on public.{TARGET_TABLE} "
          f"to {ALLY_APP_ROLE}.")
    _report_other_gaps(bind)


def downgrade() -> None:
    bind = op.get_bind()
    if not _ally_app_exists(bind):
        return
    op.execute(f"REVOKE DELETE ON TABLE public.{TARGET_TABLE} FROM {ALLY_APP_ROLE}")
