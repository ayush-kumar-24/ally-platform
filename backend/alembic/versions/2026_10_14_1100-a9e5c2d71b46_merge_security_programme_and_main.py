"""merge the security programme (Days 2-5) with main's autopay/action-plan heads

Revision ID: a9e5c2d71b46
Revises: f3c8a5d2e714, f4a1c93e72b8
Create Date: 2026-10-14 11:00:00

No schema change. The two branches touch different objects: the security
programme adds founder_data_keys, encrypted sibling columns,
pending_object_deletions, erased_identities and resolve_report_share(); main adds
autopay subscription columns, founder_reports.action_methods and the avatar URL
fix-up.
"""

from typing import Sequence, Union

revision: str = "a9e5c2d71b46"
down_revision: Union[str, Sequence[str], None] = (
    "f3c8a5d2e714",
    "f4a1c93e72b8",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
