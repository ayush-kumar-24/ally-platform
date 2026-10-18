"""Stop a single Amber answer becoming the headline root cause

A test run produced a report whose headline finding was "Every Day
Structured Differently", for a founder who had just described the weekly
routine she keeps -- "on paper on my wall" -- plus a two-day deep work
block, and who had answered Yes to executing consistently.

The engine was not ignoring her answers. It requires non-Green evidence
before a cause opens at all, and it had some: she was asked one question
mapping to this area -- "Do you set aside specific time for this idea, or
does it only get whatever time is left over?" -- and her answer genuinely
contained a negative ("my time is structured and the building time
isn't"). Scoring that Amber is defensible.

The fault is that ONE Amber on a mixed answer was enough to become the
main thing in her way. With the current formula:

    intensity     = 1 / (2 * 1)   = 0.5
    corroboration = 1 / (1 + 1)   = 0.5
    confidence    = 0.25

against a floor of 0.20. It cleared it by 0.05.

Raising the floor to 0.30 draws the line between a lone Amber and
everything we would still want to surface:

    one Amber ................. 0.2500  now dropped
    one Amber + one Green ..... 0.1667  already dropped
    one Red ................... 0.5000  kept -- a clear single signal
    two Ambers ................ 0.3333  kept
    double Red (confirmed) .... 0.6667  kept, and exempt from the floor anyway

So a single clear Red still speaks, and a cause probed twice still
speaks. A single hedged answer no longer gets to name the founder's
central problem.

This does not touch the "not tested yet" framing, which was correct and
is the reason the report was honest about its own uncertainty even while
the finding itself was wrong.

Revision ID: c7f2a31d8e04
Revises: b3e9d1a74c52
Create Date: 2026-10-18 09:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c7f2a31d8e04"
down_revision: Union[str, Sequence[str], None] = "b3e9d1a74c52"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CODE = "ROOT_CAUSE_MIN_DETECTION_CONFIDENCE"
_OLD = "0.2000"
_NEW = "0.3000"


def upgrade() -> None:
    # Drift-tolerant and idempotent: only moves the row if it is still at the
    # old value, so a database already carrying a hand-tuned figure is left
    # alone rather than overwritten by a deploy.
    op.execute(
        sa.text(
            "UPDATE scoring_rules SET rule_value = CAST(:new AS numeric), "
            "updated_at = now() "
            "WHERE rule_code = :code AND rule_value = CAST(:old AS numeric)"
        ).bindparams(new=_NEW, old=_OLD, code=_CODE)
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE scoring_rules SET rule_value = CAST(:old AS numeric), "
            "updated_at = now() "
            "WHERE rule_code = :code AND rule_value = CAST(:new AS numeric)"
        ).bindparams(new=_NEW, old=_OLD, code=_CODE)
    )
