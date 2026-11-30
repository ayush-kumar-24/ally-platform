"""Shared PostgreSQL schema for the Day 4 lifecycle and security tests.

Builds a THROWAWAY database that is as close to production's founder-isolation
setup as the repo can reproduce:

  * every ORM table (Base.metadata.create_all -- the real migration chain cannot
    build from empty: its baseline adopts a pre-existing Supabase schema), plus
    the founder-scoped tables that exist only in migrations, created with the
    column shapes those migrations use;
  * the `ally_app` runtime role (NOBYPASSRLS) and get_founder_id();
  * the REAL RLS migrations, executed through Alembic's Operations -- not a
    copy of their policies -- so a table those migrations miss is missed here
    too, and the cross-founder test catches it:
        d91c6e4b72aa  enable founder RLS (47 tables + credit_transactions)
        4aa14aee3a4e  RLS on remaining public tables
        8f6c2a1d9b7e  ally_app policies for those
        c9f41b8e3a07  coupon_redemptions, support_bot_misses
        c4e7a2d91f30  founder_data_keys            (policy part, see below)
        e2b7c4d9a161  pending_object_deletions, founder_daily_quotes (Day 4)
        f3c8a5d2e714  resolve_report_share SECURITY DEFINER lookup (Day 5)
        c2d8e4f1a937  aws_marketplace_customers / registration handles
    Tables whose policy is created by the same migration that creates the
    table (founder_data_keys, support_bot_misses' isolation policy) get that
    migration's exact policy statement here, because re-running the table
    creation over create_all's table is not possible.

`build()` also refuses a schema in which `ally_app` could read past those
policies regardless of their text -- BYPASSRLS, superuser, or ownership of a
founder table without FORCE ROW LEVEL SECURITY (D-102). See
rls_bypass_violations(), including what it cannot say about staging.

GRANTS ARE [UNKNOWN] IN PRODUCTION (J-2): most legacy tables were granted to
ally_app by infrastructure, not by a migration. This harness grants DML on every
table, so it proves row isolation, not privileges. The privilege gap it cannot
see is documented in RETENTION_AND_ERASURE_POLICY.md §6.

Opt-in: the DSN must name a database whose name contains "test" or "scratch".
The `public` schema is DROPPED.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"

RLS_MIGRATIONS = ("d91c6e4b72aa", "4aa14aee3a4e", "8f6c2a1d9b7e", "c9f41b8e3a07",
                  "e2b7c4d9a161", "f3c8a5d2e714", "c2d8e4f1a937",
                  "a3c6e19f72d4")  # session_context_facts, isolated through sessions

ADMIN = "COALESCE(NULLIF(current_setting('app.current_admin', true), '')::boolean, false)"

# Founder-scoped tables created only by migrations (no ORM model), in the column
# shapes of those migrations; plus columns migrations added to founders.
_EXTRA_DDL = (
    "ALTER TABLE founders ADD COLUMN IF NOT EXISTS phone varchar(20)",
    "ALTER TABLE founders ADD COLUMN IF NOT EXISTS business_name varchar(200)",
    "ALTER TABLE founders ADD COLUMN IF NOT EXISTS status varchar(20) NOT NULL DEFAULT 'active'",
    "ALTER TABLE founders ADD COLUMN IF NOT EXISTS last_active_at timestamptz",
    "ALTER TABLE founders ADD COLUMN IF NOT EXISTS admin_notes text",
    """CREATE TABLE IF NOT EXISTS founder_settings (
        founder_id int PRIMARY KEY REFERENCES founders(founder_id) ON DELETE CASCADE,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        daily_reminders boolean NOT NULL DEFAULT true,
        reminder_time varchar(5) NOT NULL DEFAULT '09:00')""",
    """CREATE TABLE IF NOT EXISTS founder_dimension_profile (
        profile_id serial PRIMARY KEY,
        founder_id int NOT NULL REFERENCES founders(founder_id) ON DELETE CASCADE,
        dimension_id int NOT NULL, is_current boolean NOT NULL DEFAULT true,
        display_value text, recorded_at timestamptz NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS feature_flags (key varchar(60) PRIMARY KEY,
        description text NOT NULL DEFAULT '', enabled boolean NOT NULL DEFAULT false,
        updated_by int, updated_at timestamptz NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS feature_flag_overrides (
        key varchar(60) REFERENCES feature_flags(key) ON DELETE CASCADE,
        founder_id int REFERENCES founders(founder_id) ON DELETE CASCADE,
        enabled boolean NOT NULL, updated_by int,
        updated_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (key, founder_id))""",
    """CREATE TABLE IF NOT EXISTS unbilled_usage (id serial PRIMARY KEY, founder_id int NOT NULL,
        tokens int NOT NULL, credits_owed int NOT NULL, source varchar(30) NOT NULL
        DEFAULT 'chat', error text NOT NULL, resolved boolean NOT NULL DEFAULT false,
        resolved_at timestamptz, created_at timestamptz NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS credit_transactions (id serial PRIMARY KEY,
        user_id int NOT NULL REFERENCES founders(founder_id), admin_id int NOT NULL,
        type varchar(20) NOT NULL, amount int NOT NULL, balance_before int NOT NULL,
        balance_after int NOT NULL, reason text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS coupons (coupon_id serial PRIMARY KEY, code varchar(40) NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS coupon_redemptions (redemption_id serial PRIMARY KEY,
        coupon_id int NOT NULL REFERENCES coupons(coupon_id),
        founder_id int NOT NULL REFERENCES founders(founder_id),
        payment_id int NOT NULL, status varchar(10) NOT NULL DEFAULT 'pending',
        discount_inr int NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        confirmed_at timestamptz)""",
    """CREATE TABLE IF NOT EXISTS support_bot_answers (answer_id serial PRIMARY KEY, body text)""",
    """CREATE TABLE IF NOT EXISTS notification_types (type_key varchar(60) PRIMARY KEY)""",
    """CREATE TABLE IF NOT EXISTS support_bot_misses (miss_id serial PRIMARY KEY,
        founder_id int NOT NULL REFERENCES founders(founder_id) ON DELETE CASCADE,
        question text NOT NULL, reason varchar(40) NOT NULL,
        asked_at timestamptz NOT NULL DEFAULT now(),
        created_at timestamptz NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS founder_daily_quotes (
        founder_id int NOT NULL REFERENCES founders(founder_id) ON DELETE CASCADE,
        quote_date date NOT NULL, surface varchar(20) NOT NULL, quote_id varchar(64) NOT NULL,
        source varchar(20) NOT NULL DEFAULT 'model',
        created_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (founder_id, quote_date, surface))""",
    """CREATE TABLE IF NOT EXISTS session_context_facts (id serial PRIMARY KEY,
        session_id varchar NOT NULL, token varchar NOT NULL, value varchar NOT NULL,
        learned_from_answer_id int, created_at timestamptz NOT NULL DEFAULT now())""",
)


# Model modules the app imports only inside functions. Without them create_all
# would skip their tables.
_LAZY_MODEL_MODULES = (
    "app.admin.broadcasts", "app.admin.feature_flags", "app.admin.panel_audit",
    "app.credits.db_models", "app.settings.models", "app.plans.reconciliation",
    "app.plans.usage", "app.achievements.db_models", "app.calendar_sync.db_models",
    "app.consents.db_models", "app.founder_goals.db_models", "app.framework_usage.db_models",
    "app.planning.db_models", "app.vision.db_models",
)


def migration_module(revision: str):
    path = next(VERSIONS.glob(f"*{revision}_*.py"))
    spec = importlib.util.spec_from_file_location(f"mig_{revision}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_migration(engine, revision: str, fn: str = "upgrade") -> None:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    module = migration_module(revision)
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        getattr(module, fn)()


def _standard_policy(conn, table: str, column: str = "founder_id") -> None:
    predicate = f"({column} = public.get_founder_id()) OR ({ADMIN})"
    conn.execute(text(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY'))
    conn.execute(text(f'DROP POLICY IF EXISTS ally_founder_isolation ON public."{table}"'))
    conn.execute(text(
        f'CREATE POLICY ally_founder_isolation ON public."{table}" AS PERMISSIVE FOR ALL '
        f"TO ally_app USING ({predicate}) WITH CHECK ({predicate})"))


def build(dsn: str):
    """Drop and rebuild `public`; return an engine connected as the owner."""
    if not any(w in (make_url(dsn).database or "") for w in ("test", "scratch")):
        raise RuntimeError("refusing to rebuild a database not named *test* / *scratch*")
    import importlib

    import app.main  # noqa: F401 -- registers every table the app imports eagerly
    for module in _LAZY_MODEL_MODULES:  # ... and the ones it imports lazily
        importlib.import_module(module)
    from app.db.session import Base

    eng = create_engine(dsn)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        c.execute(text("CREATE SCHEMA IF NOT EXISTS auth"))
        # Same five columns tests/conftest.py creates, so the suite's own
        # database tests can run against this schema too.
        c.execute(text("DROP TABLE IF EXISTS auth.users"))
        c.execute(text("CREATE TABLE auth.users (id uuid PRIMARY KEY, "
                       "instance_id uuid, aud varchar(255), role varchar(255), "
                       "email varchar(255))"))
    Base.metadata.create_all(eng)
    with eng.begin() as c:
        for ddl in _EXTRA_DDL:
            c.execute(text(ddl))
        c.execute(text("""DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ally_app') THEN
              CREATE ROLE ally_app NOLOGIN NOBYPASSRLS; END IF; END $$"""))
        c.execute(text("GRANT ally_app TO CURRENT_USER"))
        c.execute(text("""CREATE OR REPLACE FUNCTION public.get_founder_id() RETURNS integer
            LANGUAGE sql STABLE SECURITY DEFINER AS $$
              SELECT founder_id FROM founders WHERE user_id =
                NULLIF(current_setting('app.current_founder_uuid', true), '')::uuid $$"""))
    for revision in RLS_MIGRATIONS:
        run_migration(eng, revision)
    with eng.begin() as c:
        # Policies created by the same migration that creates the table.
        _standard_policy(c, "founder_data_keys")              # c4e7a2d91f30
        _standard_policy(c, "support_bot_misses")             # c7a3f92e651b
        c.execute(text("GRANT USAGE ON SCHEMA public TO ally_app"))
        c.execute(text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public "
                       "TO ally_app"))
        c.execute(text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ally_app"))

    # Refuse to hand back a schema where ally_app can read past the policies it
    # is about to be tested against -- see rls_bypass_violations().
    violations = rls_bypass_violations(eng)
    if violations:
        raise RuntimeError(
            "ally_app can bypass RLS in this schema, so every isolation test "
            "built on it would pass without proving anything: " + "; ".join(violations))
    return eng


def founder_scoped_tables(engine) -> dict[str, str]:
    """table -> founder column, for every table in the built schema that holds a
    founder id (founder_id, or credit_transactions.user_id)."""
    with engine.connect() as c:
        rows = c.execute(text(
            "SELECT table_name FROM information_schema.columns WHERE table_schema='public' "
            "AND column_name='founder_id' ORDER BY table_name")).all()
    out = {r[0]: "founder_id" for r in rows}
    out["credit_transactions"] = "user_id"
    return out


# =============================================================================
# role invariants: the two ways a correct policy can still be inert
# =============================================================================

_BYPASS_ATTRS = text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'ally_app'")

_OWNERSHIP = text("""
    SELECT c.relname, pg_get_userbyid(c.relowner), c.relforcerowsecurity
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname = ANY(:tables)
     ORDER BY c.relname
""")


def rls_bypass_violations(engine) -> list[str]:
    """Reasons `ally_app` could read past founder isolation whatever the policy says.

    Neither of them is visible in `pg_policies`, so a policy can be present,
    correct, and completely inert:

      * `rolbypassrls` (or `rolsuper`) -- the role skips every policy on every
        table;
      * table ownership -- an owner is exempt from its OWN table's policies
        unless the table carries FORCE ROW LEVEL SECURITY.

    This is the check behind D-102's "`ally_app` is `NOBYPASSRLS` and does not
    own founder tables". `build()` refuses to hand back an engine that violates
    it, because every isolation test in this directory would then pass by
    bypassing the thing it claims to prove.

    WHAT THIS CANNOT TELL YOU: in this harness the owner is the migrating role
    by construction, so the ownership arm only fires if something reassigns it
    -- a migration running `ALTER TABLE ... OWNER TO ally_app`, or an edit to
    `build()`. Ownership and role attributes in staging and production are set
    by infrastructure, not by the migration chain, which is the same J-2 gap
    this module's header records for grants. Run these two queries against
    those targets directly as part of final validation; a green harness is not
    evidence about them.
    """
    tables = sorted(founder_scoped_tables(engine))
    out: list[str] = []
    with engine.connect() as c:
        row = c.execute(_BYPASS_ATTRS).first()
        if row is None:
            return ["role ally_app does not exist"]
        is_super, bypasses_rls = row
        if is_super:
            out.append("ally_app is SUPERUSER, so it bypasses every RLS policy")
        if bypasses_rls:
            out.append("ally_app has BYPASSRLS, so it bypasses every RLS policy")
        for table, owner, forced in c.execute(_OWNERSHIP, {"tables": tables}).all():
            if owner == "ally_app" and not forced:
                out.append(
                    f"ally_app owns {table} without FORCE ROW LEVEL SECURITY, and an "
                    "owner is exempt from its own table's policies")
    return out
