"""Daily spend per provider, as the provider itself reports it

Revision ID: d7b4f29c1e85
Revises: 5e1b7c9d2a40
Create Date: 2026-10-26 12:00:00

ADDITIVE ONLY. One table behind the admin AI-spend page's Anthropic / OpenAI /
AWS / All tabs.

WHY A TABLE AND NOT A LIVE FETCH. The page could call all three cost APIs on
every load. It does not, for three reasons: AWS bills roughly a cent per Cost
Explorer call, a provider outage or an expired key would blank the page instead
of showing last week's figures, and Anthropic asks for no more than one poll a
minute. So a daily job writes here and the page only ever reads here.

WHAT A ROW IS. One provider, one UTC day, one service -- where "service" is
whatever that provider breaks its own bill down by: a model id for Anthropic and
OpenAI, a service name (EC2, RDS, S3) for AWS. The primary key is exactly that
triple, so re-fetching a day overwrites its rows instead of doubling them. That
matters because all three providers RESTATE recent days: a figure read today for
yesterday is not final, and `fetched_at` is what says how fresh a row's number
is.

THIS IS THE PROVIDER'S NUMBER, NOT OURS. `llm_call_log` keeps our own per-call
estimate and stays where it is; the two are meant to sit side by side on the
page precisely so a gap between them is visible. Nothing here is derived from
our own logs, and nothing here should be: a table that mixes the two cannot
answer "is our costing wrong".

NOT FOUNDER DATA. No founder_id, no founder content -- these are
organization-level invoice figures. So the table is not founder-scoped and needs
no erasure action (tests/test_erasure_policy.py covers tables with a
founder_id). Cost per founder is a question for the usage page, answered from
`llm_call_log`, not from here.

RLS: enabled, admin-only, following 5e1b7c9d2a40. With `ally_app` present a
policy lets it read and write only under the admin RLS context
(`app.current_admin`), which is how both the admin panel and the daily job run.
Without `ally_app` (local, Supabase) RLS is on with no policy, matching
e2b7c4d9a161. Spend figures are not something a founder's session should ever
be able to select.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "d7b4f29c1e85"
down_revision: Union[str, Sequence[str], None] = "5e1b7c9d2a40"
branch_labels = None
depends_on = None

TABLE = "provider_spend_daily"
ALLY_APP_ROLE = "ally_app"
POLICY_NAME = "provider_spend_admin_only"
_ADMIN = "COALESCE(NULLIF(current_setting('app.current_admin', true), '')::boolean, false)"

#: The providers this table accepts. A name not on this list is a bug in a
#: fetcher, not a new provider -- adding one is a migration, so that a typo
#: ('Anthropic', 'aws-ce') cannot quietly become its own tab's worth of rows
#: that no tab reads.
PROVIDERS = ("anthropic", "openai", "aws")


def _ally_app_exists() -> bool:
    """Duplicated per-migration on purpose -- see the note in 7c4f0f1a9d2e."""
    return bool(op.get_bind().execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": ALLY_APP_ROLE}).scalar())


def _has_table(name: str) -> bool:
    return bool(op.get_bind().execute(
        text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{name}"}).scalar())


def upgrade() -> None:
    if not _has_table(TABLE):
        providers = ", ".join(f"'{p}'" for p in PROVIDERS)
        op.create_table(
            TABLE,
            sa.Column("provider", sa.String(32), nullable=False),
            sa.Column("usage_date", sa.Date(), nullable=False),
            # The provider's own breakdown label: a model id, or an AWS service
            # name. Long, because AWS spells these out in full ("Amazon Elastic
            # Compute Cloud - Compute").
            sa.Column("service", sa.String(200), nullable=False),
            # 6 decimal places because a day of one cheap model costs fractions
            # of a cent, and rounding those to 2 would report them as zero.
            sa.Column("amount_usd", sa.Numeric(14, 6), nullable=False),
            # Stored even though every provider reports USD today: AWS can be
            # configured otherwise, and a column added later cannot say what
            # currency the rows already in the table were in.
            sa.Column("currency", sa.String(3), nullable=False, server_default="USD"),
            # When this row's number was last read from the provider. Not a
            # created_at: providers restate recent days, so a row is rewritten
            # and this moves with it. The page shows it, because a figure from
            # four days ago looks exactly like a fresh one otherwise.
            sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False,
                      server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("provider", "usage_date", "service",
                                    name="provider_spend_daily_pkey"),
            sa.CheckConstraint(f"provider IN ({providers})",
                               name="ck_provider_spend_daily_provider"),
            # A negative amount is real -- AWS posts credits and refunds as
            # negatives -- so only the impossible is refused.
            sa.CheckConstraint("amount_usd > -1000000 AND amount_usd < 1000000",
                               name="ck_provider_spend_daily_amount_sane"),
        )
        # The "All" tab sums every provider over a date range, so it reads by
        # date with no provider to lead on; the primary key's leading column
        # cannot serve that.
        op.create_index("idx_provider_spend_daily_date", TABLE, ["usage_date"])

    op.execute(f'ALTER TABLE public."{TABLE}" ENABLE ROW LEVEL SECURITY')
    if not _ally_app_exists():
        print(f"[{revision}] {ALLY_APP_ROLE} absent: RLS enabled on {TABLE} "
              "with no policy (the connection role bypasses RLS).")
        return
    op.execute(f'DROP POLICY IF EXISTS "{POLICY_NAME}" ON public."{TABLE}"')
    op.execute(f'CREATE POLICY "{POLICY_NAME}" ON public."{TABLE}" '
               f"AS PERMISSIVE FOR ALL TO {ALLY_APP_ROLE} "
               f"USING ({_ADMIN}) WITH CHECK ({_ADMIN})")
    op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON public."{TABLE}" TO {ALLY_APP_ROLE}')


def downgrade() -> None:
    if _has_table(TABLE):
        op.drop_table(TABLE)
