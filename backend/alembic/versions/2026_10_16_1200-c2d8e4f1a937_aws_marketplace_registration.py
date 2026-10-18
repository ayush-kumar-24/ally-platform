"""AWS Marketplace: buyer licence identity and registration handles

Revision ID: c2d8e4f1a937
Revises: b3e9d1a74c52
Create Date: 2026-10-16 12:00:00

ADDITIVE ONLY: two new tables. No existing table, column, constraint or row is
touched -- in particular nothing on founders, subscriptions, payments or
webhook_logs, so every Razorpay record is exactly as it was.

aws_marketplace_customers
    One AWS Marketplace licence, keyed the way AWS says new SaaS integrations
    must key it: CustomerAWSAccountId + LicenseArn (UNIQUE). founder_id is NULL
    until a signed-in founder explicitly claims it; the CHECK keeps founder_id
    and linked_at set or unset together. It records identity and ownership only
    -- no subscription state and no access, which come later from lifecycle
    events and entitlement sync. capacity_exemption_claimed_at records the one
    time this licence let a first-time buyer past direct-signup capacity
    (AWS_MARKETPLACE_CAPACITY_EXEMPTION); it is never reset once used.

aws_marketplace_registration_handles
    Short-lived single-use handles that carry a resolved registration from the
    AWS form POST to the link confirmation. SHA-256 of the handle only; the
    handle itself lives in the buyer's HttpOnly cookie. No raw AWS registration
    token is stored anywhere.

RLS, following e2b7c4d9a161:
    customers  -- ally_founder_isolation, the standard founder predicate. A
                  founder reads their own linked licences; registration and the
                  claim itself run under the admin RLS context, because at that
                  point the row has no founder to match.
    handles    -- admin context only. No founder ever reads this table; only the
                  registration and link service, as a system actor, by hash.
    Without ally_app (local, Supabase) RLS is enabled with no policy, as in the
    other migrations: the connection role bypasses RLS, anon is denied.

Rollback: downgrade() drops both tables ONLY while they hold no licence. With
any row in aws_marketplace_customers it refuses and changes nothing: those rows
are the record of which AWS licence belongs to which founder, and dropping them
cannot be undone. Rolling back the application does not need the downgrade at
all -- the tables are additive and nothing older reads them. See downgrade().
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "c2d8e4f1a937"
down_revision: Union[str, Sequence[str], None] = "b3e9d1a74c52"
branch_labels = None
depends_on = None

CUSTOMERS = "aws_marketplace_customers"
HANDLES = "aws_marketplace_registration_handles"
ALLY_APP_ROLE = "ally_app"
FOUNDER_POLICY = "ally_founder_isolation"
SYSTEM_POLICY = "ally_app_system_only"

ADMIN = "COALESCE(NULLIF(current_setting('app.current_admin', true), '')::boolean, false)"


def _ally_app_exists() -> bool:
    """Duplicated per-migration on purpose -- see the note in 7c4f0f1a9d2e."""
    return bool(
        op.get_bind()
        .execute(text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": ALLY_APP_ROLE})
        .scalar()
    )


def _has_table(table: str) -> bool:
    return bool(op.get_bind().execute(
        text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{table}"}).scalar())


def upgrade() -> None:
    if not _has_table(CUSTOMERS):
        op.create_table(
            CUSTOMERS,
            sa.Column("customer_id", sa.BigInteger, primary_key=True, autoincrement=True),
            sa.Column("product_code", sa.String(255), nullable=False),
            sa.Column("customer_aws_account_id", sa.String(32), nullable=False),
            sa.Column("license_arn", sa.String(2048), nullable=False),
            sa.Column("customer_identifier", sa.String(255), nullable=True),
            sa.Column("founder_id", sa.Integer,
                      sa.ForeignKey("founders.founder_id", ondelete="RESTRICT"),
                      nullable=True),
            sa.Column("linked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("capacity_exemption_claimed_at", sa.DateTime(timezone=True),
                      nullable=True),
            sa.Column("first_registered_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.Column("last_registered_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.UniqueConstraint("customer_aws_account_id", "license_arn",
                                name="uq_aws_marketplace_customers_account_license"),
            sa.CheckConstraint("(founder_id IS NULL) = (linked_at IS NULL)",
                               name="ck_aws_marketplace_customers_link_pair"),
        )
        op.create_index("idx_aws_marketplace_customers_founder", CUSTOMERS, ["founder_id"])

    if not _has_table(HANDLES):
        op.create_table(
            HANDLES,
            sa.Column("handle_id", sa.BigInteger, primary_key=True, autoincrement=True),
            sa.Column("customer_id", sa.BigInteger,
                      sa.ForeignKey(f"{CUSTOMERS}.customer_id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("handle_hash", sa.String(64), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
        )
        op.create_index("uq_aws_marketplace_registration_handles_hash", HANDLES,
                        ["handle_hash"], unique=True)
        op.create_index("idx_aws_marketplace_registration_handles_customer", HANDLES,
                        ["customer_id"])
        op.create_index("idx_aws_marketplace_registration_handles_expires", HANDLES,
                        ["expires_at"])

    op.execute(f'ALTER TABLE public."{CUSTOMERS}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE public."{HANDLES}" ENABLE ROW LEVEL SECURITY')
    if not _ally_app_exists():
        print(f"[c2d8e4f1a937] {ALLY_APP_ROLE} absent: RLS enabled on {CUSTOMERS} and "
              f"{HANDLES} with no policy (the connection role bypasses RLS).")
        return

    predicate = f"(founder_id = public.get_founder_id()) OR ({ADMIN})"
    op.execute(f'DROP POLICY IF EXISTS "{FOUNDER_POLICY}" ON public."{CUSTOMERS}"')
    op.execute(
        f'CREATE POLICY "{FOUNDER_POLICY}" ON public."{CUSTOMERS}" '
        f"AS PERMISSIVE FOR ALL TO {ALLY_APP_ROLE} "
        f"USING ({predicate}) WITH CHECK ({predicate})"
    )
    op.execute(f'DROP POLICY IF EXISTS "{SYSTEM_POLICY}" ON public."{HANDLES}"')
    op.execute(
        f'CREATE POLICY "{SYSTEM_POLICY}" ON public."{HANDLES}" '
        f"AS PERMISSIVE FOR ALL TO {ALLY_APP_ROLE} "
        f"USING ({ADMIN}) WITH CHECK ({ADMIN})"
    )
    for table, pk in ((CUSTOMERS, "customer_id"), (HANDLES, "handle_id")):
        op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON public."{table}" TO {ALLY_APP_ROLE}')
        op.execute(f"GRANT USAGE, SELECT ON SEQUENCE public.{table}_{pk}_seq TO {ALLY_APP_ROLE}")


class MarketplaceLicenceDataPresent(RuntimeError):
    """Raised by downgrade() rather than drop licence records."""


def downgrade() -> None:
    """Drop both tables -- but never while they hold licence data.

    Counted under the system RLS context, so on RDS (where ally_app is subject
    to RLS) no row can hide from the check behind a policy; the context is
    transaction-local and ends with the migration's transaction.
    """
    if _has_table(CUSTOMERS):
        bind = op.get_bind()
        bind.execute(text("SELECT set_config('app.current_admin', 'true', true)"))
        licences = bind.execute(text(f'SELECT count(*) FROM public."{CUSTOMERS}"')).scalar()
        if licences:
            raise MarketplaceLicenceDataPresent(
                f"[c2d8e4f1a937] refusing to downgrade: {CUSTOMERS} holds {licences} AWS "
                "Marketplace licence row(s), and dropping the table would delete which licence "
                "belongs to which founder for good. Nothing was changed. To roll back the "
                "application, revert the code and LEAVE these tables in place -- they are "
                "additive and nothing older reads them. Only if the licence data must really "
                "go: export it, have the owner approve its deletion, delete the rows "
                f"(DELETE FROM {CUSTOMERS}; handles cascade), then run the downgrade again."
            )
    op.drop_table(HANDLES)
    op.drop_index("idx_aws_marketplace_customers_founder", table_name=CUSTOMERS)
    op.drop_table(CUSTOMERS)
