"""let the runtime role delete an unused coupon

Revision ID: 9ac17b6e5076
Revises: a9e5c2d71b46
Create Date: 2026-10-14 10:00:00.000000

The admin panel can now delete a coupon nobody has taken to checkout
(DELETE /admin/coupons/{id}). a7f2c81d94e3 granted `ally_app` SELECT, INSERT
and UPDATE on `coupons` and nothing else, because at the time there was no
delete path. Without this grant the new route works on Supabase (the app
connects as `postgres`) and fails with a permission error on RDS.

WHAT STILL PROTECTS A USED COUPON. Not this grant. The repository deletes only
when no redemption row and no payment names the coupon, and both foreign keys
(coupon_redemptions.coupon_id, payments.coupon_id) have no ON DELETE, so the
database refuses the delete of a referenced coupon whatever role asks.
`coupon_redemptions` gets no DELETE here: its rows are the payment history and
nothing removes them.

The RLS policy on `coupons` (c9f41b8e3a07) is FOR ALL with `true`, so it
already covers DELETE; only the table privilege was missing.
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import text

revision: str = "9ac17b6e5076"
down_revision: Union[str, Sequence[str], None] = "a9e5c2d71b46"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


ALLY_APP_ROLE = "ally_app"


def _ally_app_exists() -> bool:
    """Whether the RDS-only `ally_app` runtime role exists on this target.
    Duplicated per-migration on purpose -- see the note in 7c4f0f1a9d2e."""
    return bool(op.get_bind().execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": ALLY_APP_ROLE}
    ).scalar())


def upgrade() -> None:
    if _ally_app_exists():
        op.execute(f'GRANT DELETE ON public."coupons" TO {ALLY_APP_ROLE}')


def downgrade() -> None:
    if _ally_app_exists():
        op.execute(f'REVOKE DELETE ON public."coupons" FROM {ALLY_APP_ROLE}')
