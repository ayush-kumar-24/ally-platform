"""llm_call_log: record prompt-cache tokens

Prompt caching bills the same prompt three ways -- stored once at a premium,
read back at a fraction, and the uncached remainder at the full rate -- and
vendors report `input_tokens` as that remainder ALONE. Without these two
columns a working cache looks like a shrinking prompt and nothing else, so the
saving it produces cannot be read back out of our own telemetry.

Nullable, no default and no backfill: rows written before caching existed
genuinely have no cache figures, and 0 would claim they were measured and found
empty. NULL says "not recorded"; 0 says "caching ran and stored or read
nothing". Both occur and they need different fixes.

Revision ID: b3e9d1a74c52
Revises: 9ac17b6e5076
Create Date: 2026-10-16 10:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b3e9d1a74c52"
down_revision: Union[str, Sequence[str], None] = "9ac17b6e5076"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = ("cache_write_tokens", "cache_read_tokens")


def _existing(bind) -> set[str]:
    return {
        c["name"]
        for c in sa.inspect(bind).get_columns("llm_call_log")
    }


def upgrade() -> None:
    # Drift-tolerant, like the rest of this chain: production has run ahead of
    # the migration history before, so adding a column that is already there
    # must not fail the deploy.
    bind = op.get_bind()
    have = _existing(bind)
    for name in _COLUMNS:
        if name not in have:
            op.add_column("llm_call_log", sa.Column(name, sa.Integer(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    have = _existing(bind)
    for name in reversed(_COLUMNS):
        if name in have:
            op.drop_column("llm_call_log", name)
