"""Retire unused legacy SECURITY DEFINER database functions.

Revision ID: c9e82d4b6f01
Revises: 7a4e2d91c6b3
Create Date: 2026-10-23 12:00:00

These functions have no runtime callers or database dependencies per the
Day 3 security audit. Application code implements notification creation in
app/notifications/writer.py and conversation creation in
app/ai_chat/services/conversation.py.

In particular, start_conversation inserted plaintext titles directly,
bypassing the application encryption boundary. Do not restore either
legacy database function when downgrading.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "c9e82d4b6f01"
down_revision: Union[str, Sequence[str], None] = "7a4e2d91c6b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # PostgreSQL's default RESTRICT behavior refuses to drop a function
    # if new database dependencies have appeared since the read-only audit.
    op.execute(
        "DROP FUNCTION IF EXISTS public.start_conversation("
        "integer, character varying, character varying)"
    )
    op.execute(
        "DROP FUNCTION IF EXISTS public.send_notification("
        "integer, character varying, character varying, "
        "character varying, text, character varying, jsonb)"
    )


def downgrade() -> None:
    # Deliberately do not recreate obsolete SECURITY DEFINER functions.
    # They bypass the application service layer and are not part of the
    # intended runtime API; restoring them would undo this hardening.
    pass
