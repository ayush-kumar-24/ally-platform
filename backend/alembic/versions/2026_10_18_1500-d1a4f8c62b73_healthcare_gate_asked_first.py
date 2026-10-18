"""Ask the healthcare gate before the questions it exists to gate

In a live run a founder selling stock-and-reorder software to independent
pharmacies was asked, in this order:

  1. "Who actually hands over the money, the patient, an employer, an insurer
      or the government?"          -- her payer, a shop owner, was not an option
  2. "How much would your buyer pay out of pocket, whether that is a patient,
      a clinic or an employer?"
  3. "How will you ask patients for permission to use their health
      information?"
  4. "Is your business a medical device, a clinic, a pharmacy, a consultation
      service, or software used by any of those? The rules are different for
      each."

Question 4 is the gate. It exists precisely to establish whether 1-3 apply,
and it was asked last. The bank holds 44 questions that assume a care-delivery
business -- 30 mentioning patients, 16 mentioning clinics or clinicians -- and
none of them fit B2B software sold to a retailer.

The cause is ordering, not content. _sort_key in diagnosis/engine.py ranks
candidates by (category, priority, difficulty_level, question_id). All of these
sit in Idea & Validation and all are CORE, so difficulty decides -- and the
gate was level 2 while two of the questions it gates were level 1:

    1 | 4068  who hands over the money
    1 | 4077  patient permission for health information
    1 | 4556  first group of buyers: doctors, ...
    2 | 4065  THE GATE
    2 | 4071  how much would your buyer pay out of pocket
    2 | 4072  pitching to patients and companies

Moving the gate to level 1 puts it ahead of all of them: equal difficulty, and
it already holds the lowest question_id in the group, which is the tie-break.

Level 1 is also the honest value. It means "easiest, asked while the founder
warms up", and "which of these five things is your business" is a plain factual
question -- easier than either of the level-1 questions now behind it.

NOTHING IS DELETED. The 44 care questions are correct for a clinic or a device
and must keep being asked there. This only ensures the question that decides
whether they apply is asked before, not after, they are.

Revision ID: d1a4f8c62b73
Revises: 6dc3e8c12a91
Create Date: 2026-10-18 15:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d1a4f8c62b73"
down_revision: Union[str, Sequence[str], None] = "6dc3e8c12a91"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

#: Matched on its text, not its id: the ids are seed-order and a rebuilt bank
#: would renumber them, while this sentence is the question.
_GATE = "Is your business a medical device, a clinic, a pharmacy, a consultation service%"


def _move(to_level: int, from_level: int) -> None:
    # Idempotent and drift-tolerant: only moves the row if it is still at the
    # level this migration expects, so a hand-tuned bank is left alone.
    op.execute(
        sa.text(
            "UPDATE questions SET difficulty_level = :to_level, updated_at = now() "
            "WHERE question_text LIKE :gate AND difficulty_level = :from_level"
        ).bindparams(to_level=to_level, from_level=from_level, gate=_GATE)
    )


def upgrade() -> None:
    _move(to_level=1, from_level=2)


def downgrade() -> None:
    _move(to_level=2, from_level=1)
