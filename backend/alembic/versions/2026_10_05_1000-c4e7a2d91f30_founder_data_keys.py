"""founder_data_keys: wrapped per-founder, per-domain data encryption keys

Revision ID: c4e7a2d91f30
Revises: b6e82f4d13a7
Create Date: 2026-10-05 10:00:00

Day 2 of the encryption, privacy and memory work: the key-management foundation
for app/core/crypto. Design: docs/security/KEY_MANAGEMENT_DESIGN.md §5.

One row per (founder, data domain, key version). `wrapped_dek` is a 256-bit
data key ENCRYPTED under a master key -- an AWS KMS CMK in staging/production,
the local development master elsewhere. The plaintext data key is never stored.

Lifecycle per (founder, domain):

  active        the one version new values are encrypted with
  decrypt_only  a previous version, kept so older ciphertext still decrypts
  destroyed     crypto-shredded: wrapped_dek wiped, data under it unreadable

Constraints that carry the security rules rather than leaving them to code:

  * PRIMARY KEY (founder_id, domain, key_version)
  * uq_founder_data_keys_one_active -- at most ONE active version per founder
    and domain, so two writers can never encrypt under different "current" keys
  * destroyed <=> wrapped_dek IS NULL -- "destroyed" cannot be a label on a row
    that still holds key material
  * domain / status / provider / version CHECKs

founder_id references founders WITHOUT ON DELETE: erasure anonymises the
founders row rather than deleting it, so a cascade would never fire; erasure
destroys these rows explicitly (Day 4).

Nothing writes this table yet except calendar token encryption, and only when
ALLY_KEY_PROVIDER is configured. No existing table is changed.

RLS follows the repo convention (c9f41b8e3a07, c7a3f92e651b): on targets where
the `ally_app` runtime role exists (RDS), RLS is enabled with the standard
founder-isolation policy and the role gets SELECT/INSERT/UPDATE -- no DELETE,
since destruction is an UPDATE that wipes the key. On targets without
`ally_app` (local, Supabase), RLS is enabled with no policy, which denies
anon/authenticated while leaving the BYPASSRLS connection role unaffected.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "c4e7a2d91f30"
down_revision: Union[str, Sequence[str], None] = "b6e82f4d13a7"
branch_labels = None
depends_on = None

TABLE = "founder_data_keys"
ALLY_APP_ROLE = "ally_app"
POLICY_NAME = "ally_founder_isolation"


def _ally_app_exists() -> bool:
    """Duplicated per-migration on purpose -- see the note in 7c4f0f1a9d2e."""
    return bool(
        op.get_bind()
        .execute(text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": ALLY_APP_ROLE})
        .scalar()
    )


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("founder_id", sa.Integer, sa.ForeignKey("founders.founder_id"),
                  nullable=False),
        sa.Column("domain", sa.String(32), nullable=False),
        sa.Column("key_version", sa.Integer, nullable=False),
        sa.Column("provider", sa.String(16), nullable=False),
        # The master key that wrapped this data key: a KMS key ARN, or a local
        # master fingerprint. Not secret.
        sa.Column("key_ref", sa.Text, nullable=False),
        sa.Column("wrapped_dek", sa.LargeBinary, nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("destroyed_at", sa.DateTime(timezone=True), nullable=True),
        # Audit trail for destruction: who ("system:erasure", "admin:<id>" --
        # never an email) and why.
        sa.Column("destroyed_by", sa.String(200), nullable=True),
        sa.Column("destroy_reason", sa.String(500), nullable=True),
        sa.PrimaryKeyConstraint("founder_id", "domain", "key_version",
                                name="pk_founder_data_keys"),
        sa.CheckConstraint("key_version >= 1", name="ck_founder_data_keys_version"),
        sa.CheckConstraint(
            "domain IN ('profile','chat','memory','diagnosis','report',"
            "'workspace','support','integration')",
            name="ck_founder_data_keys_domain"),
        sa.CheckConstraint("provider IN ('kms','local')", name="ck_founder_data_keys_provider"),
        sa.CheckConstraint("status IN ('active','decrypt_only','destroyed')",
                           name="ck_founder_data_keys_status"),
        sa.CheckConstraint("(status = 'destroyed') = (wrapped_dek IS NULL)",
                           name="ck_founder_data_keys_destroyed_material"),
        sa.CheckConstraint("status <> 'destroyed' OR destroyed_at IS NOT NULL",
                           name="ck_founder_data_keys_destroyed_at"),
    )
    op.create_index(
        "uq_founder_data_keys_one_active", TABLE, ["founder_id", "domain"],
        unique=True, postgresql_where=sa.text("status = 'active'"))

    op.execute(f'ALTER TABLE public."{TABLE}" ENABLE ROW LEVEL SECURITY')
    if not _ally_app_exists():
        print(f"[c4e7a2d91f30] {ALLY_APP_ROLE} absent: RLS enabled on {TABLE} "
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
    op.execute(f'GRANT SELECT, INSERT, UPDATE ON public."{TABLE}" TO {ALLY_APP_ROLE}')


def downgrade() -> None:
    """Drops the table, and with it every wrapped key it holds.

    If any data was encrypted under these keys, a downgrade makes that data
    permanently unreadable. Do not run it on an environment where
    ALLY_KEY_PROVIDER has been enabled without first confirming the table is
    empty.
    """
    op.drop_index("uq_founder_data_keys_one_active", table_name=TABLE)
    op.drop_table(TABLE)
