"""Record how many times each LLM prompt was actually sent

The retry loop lives inside the provider; the telemetry wrapper sits outside
it. So one call could send the same prompt up to four times and `llm_call_log`
recorded one row with one call's tokens. Our own spend report read that as the
whole bill, which means the one place we would look for retry waste could not
show any.

`attempts` is every HTTP request the call made. `wasted_attempts` is the subset
the vendor answered with a 200 and a body we could not use -- billed, generated,
thrown away. Retries after a timeout, a 429 or a 5xx processed nothing and are
not counted, because they cost nothing.

Both are nullable with no default. Rows written before this change read NULL,
which says "we never looked" rather than claiming a measured single attempt.

Revision ID: a7f3c92e51d8
Revises: d1a4f8c62b73
"""

from alembic import op
import sqlalchemy as sa

revision = "a7f3c92e51d8"
down_revision = "d1a4f8c62b73"
branch_labels = None
depends_on = None


# Idempotent on purpose: this table is touched by hand during incidents and the
# column may already exist on an environment someone patched ahead of the
# migration. An ALTER that fails on "column already exists" blocks every later
# migration behind it.
def upgrade() -> None:
    op.execute(
        "alter table llm_call_log add column if not exists attempts integer"
    )
    op.execute(
        "alter table llm_call_log add column if not exists wasted_attempts integer"
    )


def downgrade() -> None:
    op.execute("alter table llm_call_log drop column if exists wasted_attempts")
    op.execute("alter table llm_call_log drop column if exists attempts")
