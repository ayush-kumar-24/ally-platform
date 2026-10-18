"""Reconcile two Alembic heads that both shipped to main

main carried TWO heads, both branching off b3e9d1a74c52:

  * c2d8e4f1a937  aws_marketplace_registration
  * c7f2a31d8e04  root_cause_floor_rejects_lone_amber

Alembic refuses `upgrade head` while more than one exists, so the next
deploy to get past the ECR login would have failed at the migration step
with "Multiple head revisions are present for given argument 'head'".

The two do not touch the same objects -- one adds marketplace tables, the
other updates a single scoring_rules row -- so there is nothing to
reconcile in the schema itself. This exists only to rejoin the chain.

How it happened is worth noting: both branches were cut from the same
parent and merged separately, and nothing in CI checks the head count.
A `alembic heads | wc -l` gate would have caught it before the deploy did.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6dc3e8c12a91'
down_revision: Union[str, Sequence[str], None] = ('c2d8e4f1a937', 'c7f2a31d8e04')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
