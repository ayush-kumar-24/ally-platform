"""How to carry out a next step, for steps the intervention library cannot say

Two things, one feature -- the Recommendations page's "Ally recommends" list.

THE COLUMN. founder_reports.action_methods caches the generated methods,
keyed by the next-step text they belong to. Filled lazily, after the response,
the first time a founder opens Recommendations on that report, and only for
steps the curated library has no method for. Nullable with a '{}' default, so
every report that already exists keeps working and simply fills on first view
-- the same lazy-cache shape as narrative_snapshot (e5a19c3b7f42) and the
Founder DNA summaries, and for the same reason: a backfill over the whole
table buys nothing a first view does not.

It holds no founder-authored content. Dropping it loses a cache, not a report.

THE ROUTING ROW. LLMTask.ACTION_PLAN_METHOD has no model without one, and
resolve_task_model raises LLMConfigurationError for a task with no active row
rather than quietly defaulting. Seeded here so that is true by construction on
every environment instead of depending on somebody inserting it by hand --
which is exactly what a7c419d0f2b3 was written to undo for the Founder DNA
task.

Routed to a small model on purpose. The call is given one step, whether it is a
check or a change, and a capability area -- no founder answers, no root causes,
no report -- and writes two or three method names with a line each. That is the
cheapest useful judgement in the product after the daily quote pick, and it
should not inherit the report narrator's frontier model by neighbourhood.

Idempotent insert, in case an environment has already been patched by hand.

Revision ID: a3d7f19c5e84
Revises: 5b8e2f4a7c19
Create Date: 2026-10-12 11:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a3d7f19c5e84"
down_revision: Union[str, Sequence[str], None] = "5b8e2f4a7c19"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TASK = "action_plan_method"


def upgrade() -> None:
    op.add_column(
        "founder_reports",
        sa.Column(
            "action_methods",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.execute(
        sa.text(
            """
            insert into model_task_routing (task, provider, model_id, notes)
            select :task, 'anthropic', 'claude-haiku-4-5-20251001',
                   'how to carry out a next step the intervention library does '
                   'not cover (2-3 method names with a line each)'
            where not exists (
                select 1 from model_task_routing where task = :task
            )
            """
        ).bindparams(task=_TASK)
    )


def downgrade() -> None:
    op.execute(
        sa.text("delete from model_task_routing where task = :task").bindparams(task=_TASK)
    )
    op.drop_column("founder_reports", "action_methods")
