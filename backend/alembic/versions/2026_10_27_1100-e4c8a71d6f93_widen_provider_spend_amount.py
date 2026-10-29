"""Widen provider_spend_daily.amount_usd so OpenAI's figures survive storage

Revision ID: e4c8a71d6f93
Revises: d7b4f29c1e85
Create Date: 2026-10-27 11:00:00

numeric(14,6) was chosen for AWS, which bills in fractions of a cent. OpenAI
bills in fractions of a millionth: the live cost endpoint returned
0.00000408 for a real day's usage. Stored at 6 decimal places that becomes
0.000004 -- a 2% error on that figure -- and anything below 0.0000005 rounds
to 0.000000 and is stored as ZERO.

That last part is the reason this is a migration and not a rounding footnote.
Everything else in this feature works to keep "we measured nothing" apart from
"we never looked": a quiet day is written as an explicit zero, a missing row
means not fetched, an unreadable amount is skipped rather than zeroed. A column
that silently converts a real, small cost into 0.000000 defeats all of it, and
does so invisibly -- the row is present, the figure looks deliberate, and the
spend simply is not there.

numeric(20,12) holds up to 99,999,999.999999999999, which is eight orders of
magnitude more headroom than the existing sanity check allows, at 12 decimal
places -- four more than OpenAI's smallest observed figure needs.

WIDENING ONLY. Postgres rewrites the column in place and no stored value can
fail to fit a wider numeric, so this cannot lose data and needs no backfill.
The downgrade deliberately does NOT narrow it back: that would round every
stored OpenAI figure, and one of them would land on zero. It is left wide.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "e4c8a71d6f93"
down_revision: Union[str, Sequence[str], None] = "d7b4f29c1e85"
branch_labels = None
depends_on = None

TABLE = "provider_spend_daily"


def _has_table(name: str) -> bool:
    return bool(op.get_bind().execute(
        text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{name}"}).scalar())


def upgrade() -> None:
    if not _has_table(TABLE):
        # The table arrives with d7b4f29c1e85. If it is absent this is a target
        # that migration skipped, and there is nothing to widen.
        print(f"[{revision}] {TABLE} not present -- nothing to widen.")
        return

    op.alter_column(
        TABLE, "amount_usd",
        existing_type=sa.Numeric(14, 6),
        type_=sa.Numeric(20, 12),
        existing_nullable=False,
    )


def downgrade() -> None:
    # Intentionally a no-op. Narrowing back to numeric(14,6) would round every
    # stored OpenAI amount, and the smallest ones to zero -- a downgrade must
    # not be able to turn a recorded cost into "this was free".
    print(f"[{revision}] downgrade is a no-op: narrowing amount_usd would round "
          "stored figures, and the smallest ones to zero.")
