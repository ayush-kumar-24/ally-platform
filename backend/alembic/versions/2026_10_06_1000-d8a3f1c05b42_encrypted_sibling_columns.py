"""Day 3: encrypted sibling columns, query projections, attachment encryption marker

Revision ID: d8a3f1c05b42
Revises: c4e7a2d91f30
Create Date: 2026-10-06 10:00:00

ADDITIVE ONLY. Every statement adds a nullable column; nothing is dropped,
renamed, rewritten or backfilled, and no constraint is tightened. Existing
plaintext keeps working exactly as before (dual-read, app/core/crypto/fields.py):

    <column>_enc   ally1 envelope written by app/core/crypto when a key
                   provider is configured; NULL on every existing row.

Encrypted siblings (all Text, NULL):

    messages.content_enc                      chat       (partitioned parent on
                                                         Supabase: ADD COLUMN
                                                         propagates to partitions)
    conversations.title_enc                   chat
    founder_memory.content_enc                memory
    answers.answer_text_enc                   diagnosis
    founder_dna_answers.answer_text_enc       diagnosis
    current_problem_answers.answer_text_enc   diagnosis
    founder_reports.{summary,insights,founder_dna,business_dna,
                     narrative_snapshot}_enc  report
    internal_intelligence_reports.{internal_notes,distress_signals}_enc  report
    sessions.category_risk_scores_enc         diagnosis

Plaintext projections, so SQL no longer has to look inside encrypted JSON
(ENCRYPTION_BOUNDARY.md D-14):

    founder_reports.business_health_band  VARCHAR(20)  <- business_dna->>'band'
    founder_reports.has_red_flags         BOOLEAN      <- red_flags non-empty

Readers use COALESCE(projection, legacy JSON expression), so rows written before
this migration still answer correctly without any backfill.

Attachment encryption marker:

    file_uploads.content_encryption  VARCHAR(32)  NULL = plaintext bytes (legacy);
                                     'ally1.chat' = the inline bytes / S3 object
                                     body is a binary ally1 envelope

RLS: column additions do not change any policy. Every table here is already
covered by ally_founder_isolation (d91c6e4b72aa and successors), and policies
are row-level, so the new columns inherit them.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import text

revision: str = "d8a3f1c05b42"
down_revision: Union[str, Sequence[str], None] = "c4e7a2d91f30"
branch_labels = None
depends_on = None

ENCRYPTED_SIBLINGS: tuple[tuple[str, str], ...] = (
    ("messages", "content_enc"),
    ("conversations", "title_enc"),
    ("founder_memory", "content_enc"),
    ("answers", "answer_text_enc"),
    ("founder_dna_answers", "answer_text_enc"),
    ("current_problem_answers", "answer_text_enc"),
    ("founder_reports", "summary_enc"),
    ("founder_reports", "insights_enc"),
    ("founder_reports", "founder_dna_enc"),
    ("founder_reports", "business_dna_enc"),
    ("founder_reports", "narrative_snapshot_enc"),
    ("internal_intelligence_reports", "internal_notes_enc"),
    ("internal_intelligence_reports", "distress_signals_enc"),
    ("sessions", "category_risk_scores_enc"),
)


def _has_column(table: str, column: str) -> bool:
    return bool(op.get_bind().execute(text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = :t AND column_name = :c"),
        {"t": table, "c": column}).scalar())


def _add(table: str, column: sa.Column) -> None:
    # Idempotent: a target that already has the column (a partially applied
    # manual run) is left alone rather than failing the whole upgrade.
    if not _has_column(table, column.name):
        op.add_column(table, column)


def upgrade() -> None:
    for table, column in ENCRYPTED_SIBLINGS:
        _add(table, sa.Column(column, sa.Text(), nullable=True))
    _add("founder_reports", sa.Column("business_health_band", sa.String(20), nullable=True))
    _add("founder_reports", sa.Column("has_red_flags", sa.Boolean(), nullable=True))
    _add("file_uploads", sa.Column("content_encryption", sa.String(32), nullable=True))


def _refuse_if_ciphertext_exists() -> None:
    conn = op.get_bind()
    found = []
    for table, column in ENCRYPTED_SIBLINGS:
        if _has_column(table, column) and conn.execute(text(
                f'SELECT 1 FROM public."{table}" WHERE "{column}" IS NOT NULL '
                f"AND \"{column}\" <> '' LIMIT 1")).scalar():
            found.append(f"{table}.{column}")
    if _has_column("file_uploads", "content_encryption") and conn.execute(text(
            "SELECT 1 FROM public.file_uploads WHERE content_encryption IS NOT NULL "
            "LIMIT 1")).scalar():
        found.append("file_uploads.content_encryption")
    if found:
        raise RuntimeError(
            "d8a3f1c05b42 downgrade refused: encrypted values exist in "
            + ", ".join(found) + ". Dropping these columns would destroy the only copy. "
            "Run `python -m app.jobs.crypto_backfill decrypt` first.")


def downgrade() -> None:
    """Drops the new columns -- and with them any value written ONLY in
    encrypted form. On an environment where ALLY_KEY_PROVIDER has been enabled,
    rows written since then have no plaintext copy: do not downgrade there
    without first decrypting them back (Day 4 tooling).

    Step 9 makes that a hard stop rather than advice: the downgrade refuses
    while any `_enc` value or encrypted attachment exists. Decrypt first with
    `python -m app.jobs.crypto_backfill decrypt` (STEP9_BACKFILL_PLAN.md s5)."""
    _refuse_if_ciphertext_exists()
    for table, column in ("file_uploads", "content_encryption"), \
            ("founder_reports", "has_red_flags"), ("founder_reports", "business_health_band"):
        if _has_column(table, column):
            op.drop_column(table, column)
    for table, column in reversed(ENCRYPTED_SIBLINGS):
        if _has_column(table, column):
            op.drop_column(table, column)
