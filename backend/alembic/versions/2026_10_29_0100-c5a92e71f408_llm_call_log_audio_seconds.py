"""llm_call_log: record how long a transcribed recording was

Voice typing was the one paid AI call in the product that left no row at all.
It is on five screens -- Ally chat, the diagnosis, the current problem, the
Founder DNA chat and the onboarding profile build -- and it is billed PER
MINUTE OF AUDIO, not by tokens, so there is nothing in the existing columns
that can stand in for it: a transcription with 0 input tokens and 0 output
tokens reads as a call that cost nothing.

This is the one number that makes such a call costable. The provider reports it
(`duration`, in seconds, in a verbose transcription response), so it is
recorded as given rather than derived from the file size, which varies with
codec and bitrate and would be a guess dressed as a measurement.

Nullable, no default and no backfill: every row written before this genuinely
has no duration, and 0 would claim we measured a clip of no length. NULL says
"not recorded". A provider that answers without a duration also lands NULL,
for the same reason.

numeric(10,3) rather than an integer: a two-second "yes" is a real clip, and
rounding every recording up or down to the nearest second before pricing
introduces an error we would have no way to detect later. Three decimals is
what the provider reports.

Revision ID: c5a92e71f408
Revises: b5e1c74a9d30
Create Date: 2026-10-29 01:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c5a92e71f408"
down_revision: Union[str, Sequence[str], None] = "b5e1c74a9d30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMN = "audio_seconds"


def _existing(bind) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_columns("llm_call_log")}


def upgrade() -> None:
    # Drift-tolerant, like the rest of this chain: production has run ahead of
    # the migration history before, so adding a column that is already there
    # must not fail the deploy.
    bind = op.get_bind()
    if _COLUMN not in _existing(bind):
        op.add_column(
            "llm_call_log",
            sa.Column(_COLUMN, sa.Numeric(10, 3), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    if _COLUMN in _existing(bind):
        op.drop_column("llm_call_log", _COLUMN)
