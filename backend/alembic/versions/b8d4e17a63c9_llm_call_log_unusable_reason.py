"""Record when a reply we paid for could not be used

`status` answers "did the vendor reply". This answers "could we use the reply".
A reply that arrives whole and then fails to parse leaves status 'ok' with the
full cost -- correct, we were billed -- but reads in the spend report as money
well spent. It is not: the caller fell back and the founder got the
deterministic path.

That is how the Founder DNA cards came to read "Emotional Intelligence:
Farhan." with nobody noticing we had paid for a real summary and dropped it.

Indexed because the spend query filters on it. Nullable with no default: NULL
means the reply was used, or that nobody reported either way.

Revision ID: b8d4e17a63c9
Revises: a7f3c92e51d8
"""

from alembic import op

revision = "b8d4e17a63c9"
down_revision = "a7f3c92e51d8"
branch_labels = None
depends_on = None


# Idempotent for the same reason as the attempts migration: this table gets
# touched by hand during incidents, and an ALTER that fails on "already exists"
# blocks every later migration behind it.
def upgrade() -> None:
    op.execute(
        "alter table llm_call_log "
        "add column if not exists unusable_reason varchar(60)"
    )
    op.execute(
        "create index if not exists ix_llm_call_log_unusable_reason "
        "on llm_call_log (unusable_reason)"
    )


def downgrade() -> None:
    op.execute("drop index if exists ix_llm_call_log_unusable_reason")
    op.execute("alter table llm_call_log drop column if exists unusable_reason")
