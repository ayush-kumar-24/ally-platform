"""revoke unintended DELETE privilege from founder_data_keys

Revision ID: 7a4e2d91c6b3
Revises: f6a2c9d41e73
Create Date: 2026-10-22 16:00:00

The original founder_data_keys migration intentionally granted ally_app only
SELECT, INSERT and UPDATE. Production later drifted to include DELETE as a
direct table grant, even though crypto-shredding is implemented as an UPDATE
that wipes wrapped_dek.

Remove that extra privilege so the runtime role cannot physically delete key
rows. A downgrade deliberately does not restore DELETE: the earlier migration
never required it, and reintroducing an unnecessary destructive privilege
would recreate the security defect this revision fixes.
"""

from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

revision: str = "7a4e2d91c6b3"
down_revision: Union[str, Sequence[str], None] = "f6a2c9d41e73"
branch_labels = None
depends_on = None

TABLE = "founder_data_keys"
ALLY_APP_ROLE = "ally_app"


def _ally_app_exists() -> bool:
    return bool(
        op.get_bind()
        .execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :role"),
            {"role": ALLY_APP_ROLE},
        )
        .scalar()
    )


def upgrade() -> None:
    if not _ally_app_exists():
        return
    op.execute(f'REVOKE DELETE ON TABLE public."{TABLE}" FROM {ALLY_APP_ROLE}')


def downgrade() -> None:
    # Intentionally no-op: DELETE was never part of the intended runtime
    # privilege set, so a downgrade must not reintroduce that privilege.
    pass
