"""Every application field encrypted by the Day 3 integration, in one place.

The (domain, table, column) triple is bound into each ciphertext's AAD, so it
must be identical at every write and every read -- ORM descriptor, raw-SQL
reader, privacy export. Defining each field once here is what keeps them
identical. Changing an entry makes existing ciphertext for it unreadable.

Classification and rationale: docs/security/ENCRYPTION_BOUNDARY.md.
"""

from __future__ import annotations

from app.core.crypto.domains import DataDomain
from app.core.crypto.fields import EncryptedField

# --- raw chat (L2) ---------------------------------------------------------------
MESSAGE_CONTENT = EncryptedField(DataDomain.CHAT, "messages", "content")
CONVERSATION_TITLE = EncryptedField(DataDomain.CHAT, "conversations", "title")

# --- founder memory (L3) -----------------------------------------------------------
MEMORY_CONTENT = EncryptedField(DataDomain.MEMORY, "founder_memory", "content")

# --- diagnosis free text (L4) ------------------------------------------------------
ANSWER_TEXT = EncryptedField(DataDomain.DIAGNOSIS, "answers", "answer_text")
FOUNDER_DNA_ANSWER_TEXT = EncryptedField(DataDomain.DIAGNOSIS, "founder_dna_answers", "answer_text")
CURRENT_PROBLEM_ANSWER_TEXT = EncryptedField(DataDomain.DIAGNOSIS, "current_problem_answers",
                                             "answer_text")
SESSION_CATEGORY_RISK_SCORES = EncryptedField(DataDomain.DIAGNOSIS, "sessions",
                                              "category_risk_scores")

# --- reports (L4) ------------------------------------------------------------------
REPORT_SUMMARY = EncryptedField(DataDomain.REPORT, "founder_reports", "summary")
REPORT_INSIGHTS = EncryptedField(DataDomain.REPORT, "founder_reports", "insights")
REPORT_FOUNDER_DNA = EncryptedField(DataDomain.REPORT, "founder_reports", "founder_dna")
REPORT_BUSINESS_DNA = EncryptedField(DataDomain.REPORT, "founder_reports", "business_dna")
REPORT_NARRATIVE_SNAPSHOT = EncryptedField(DataDomain.REPORT, "founder_reports",
                                           "narrative_snapshot")
INTERNAL_NOTES = EncryptedField(DataDomain.REPORT, "internal_intelligence_reports",
                                "internal_notes")
INTERNAL_DISTRESS_SIGNALS = EncryptedField(DataDomain.REPORT, "internal_intelligence_reports",
                                           "distress_signals")

# --- attachments (binary envelope; marker in file_uploads.content_encryption) -----
ATTACHMENT_CONTENT = EncryptedField(DataDomain.CHAT, "file_uploads", "content")

#: (field, is_json) per table -- used by readers that see whole rows
#: (`select *`), e.g. the privacy export, to decrypt and drop `_enc` columns.
BY_TABLE: dict[str, tuple[tuple[EncryptedField, bool], ...]] = {
    "messages": ((MESSAGE_CONTENT, False),),
    "conversations": ((CONVERSATION_TITLE, False),),
    "founder_memory": ((MEMORY_CONTENT, False),),
    "answers": ((ANSWER_TEXT, False),),
    "founder_dna_answers": ((FOUNDER_DNA_ANSWER_TEXT, False),),
    "current_problem_answers": ((CURRENT_PROBLEM_ANSWER_TEXT, False),),
    "sessions": ((SESSION_CATEGORY_RISK_SCORES, True),),
    "founder_reports": ((REPORT_SUMMARY, False), (REPORT_INSIGHTS, True),
                        (REPORT_FOUNDER_DNA, True), (REPORT_BUSINESS_DNA, True),
                        (REPORT_NARRATIVE_SNAPSHOT, True)),
    "internal_intelligence_reports": ((INTERNAL_NOTES, False), (INTERNAL_DISTRESS_SIGNALS, True)),
}
