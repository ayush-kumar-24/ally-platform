"""Mark the rest of the questions only an operator can answer -- every industry.

b5d4e31a7c92 added `requires_operating_role` and marked 76 questions, found by
screening the bank for role and premises words. Teaching words were not on that
screen, so only 2 of Education's questions were marked, and a real founder with
an AI career-guidance app for students was asked "If you were unwell for two
weeks, would classes still run?" and "If you personally stopped teaching, how
much of the institute's income would you lose?". They typed back "If you are
mismatching something, I want you to reanalyze."

This pass read all 3,120 industry questions one at a time against one written
rule, and marks the remainder: 557 more operator-only questions and 45 more
that are about a second site. The full list, with the question text and the
reason for each, is docs/drafts/operator-only-questions-second-pass.md.

NOTHING IS REWORDED OR DELETED, and nobody new is affected by this file alone:
the flags are read only for a founder whose own words say they sell a software,
platform or AI product (`business_model_scope.sells_tooling_into_industry`).
Every other founder -- including every one whose description says nothing
either way -- is asked every question exactly as before.

THE 76 EARLIER MARKS ARE LEFT ALONE. The review suggested removing a few that
read as customer questions ("Does a patient hear from you after the first
consult?"), which is true for a telemedicine app and false for booking software
sold to clinics -- the case they were chosen for. One flag cannot serve both, and
removing it would bring back the original defect, so they stand. The same goes
the other way: the three that review judged fine as written (ALREADY_FINE in
tests/test_industry_business_model.py) are not marked here either.

Missing codes are skipped rather than failing the release, exactly as in
b5d4e31a7c92 and for the same reason (a deploy was lost to it once).

Revision ID: b2f6d81c4e97
Revises: c5a92e71f408
Create Date: 2026-11-21 12:00:00.000000
"""
from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "b2f6d81c4e97"
down_revision = "c5a92e71f408"
branch_labels = None
depends_on = None

#: The subject is the industry's own operation -- teaching classes, a kitchen,
#: a fleet, a factory floor, guests, a gym. Asked only of a founder who runs one.
REQUIRES_OPERATING_ROLE: tuple[str, ...] = (
    "S0-AGR-201-2", "S0-AGR-202-1", "S0-AGR-202-2", "S0-AUT-201-1",
    "S0-AUT-202-1", "S0-AUT-203-1", "S0-AUT-203-2", "S0-AUT-204-2",
    "S0-AUT-205-2", "S0-AUT-207-1", "S0-AUT-209-1", "S0-AUT-209-2",
    "S0-BPC-201-1", "S0-BPC-202-1", "S0-BPC-202-2", "S0-BPC-203-1",
    "S0-BPC-203-2", "S0-BPC-204-2", "S0-BPC-207-1", "S0-BPC-208-1",
    "S0-CEL-006", "S0-CEL-007", "S0-CEL-009", "S0-CEL-011", "S0-CEL-305-1",
    "S0-CEL-305-2", "S0-CEL-306-1", "S0-CEL-306-2", "S0-CEL-309-1",
    "S0-CEL-309-2", "S0-DLV-005", "S0-DLV-006", "S0-DLV-007", "S0-DLV-008",
    "S0-DLV-011", "S0-DLV-013", "S0-DLV-014", "S0-DLV-301-1", "S0-DLV-301-2",
    "S0-DLV-302-2", "S0-DLV-303-1", "S0-DLV-303-2", "S0-DLV-305-1",
    "S0-DLV-306-1", "S0-DLV-306-2", "S0-DLV-309-2", "S0-EDU-301-1",
    "S0-EDU-301-2", "S0-EDU-302-1", "S0-EDU-302-2", "S0-EDU-303-1",
    "S0-EDU-303-2", "S0-EDU-304-2", "S0-EDU-306-1", "S0-EDU-307-1",
    "S0-EDU-309-2", "S0-ENR-302-1", "S0-ENR-304-1", "S0-ENR-304-2",
    "S0-ENR-305-1", "S0-ENR-305-2", "S0-ENR-306-1", "S0-ENR-306-2",
    "S0-ENR-309-1", "S0-ENR-309-2", "S0-FNB-003", "S0-FNB-005", "S0-FNB-008",
    "S0-FNB-014", "S0-FNB-302-1", "S0-FNB-309-2", "S0-FSH-001", "S0-FSH-002",
    "S0-FSH-003", "S0-FSH-004", "S0-FSH-005", "S0-FSH-006", "S0-FSH-007",
    "S0-FSH-009", "S0-FSH-010", "S0-FSH-301-2", "S0-FSH-303-1",
    "S0-FSH-304-1", "S0-FSH-307-1", "S0-FSH-307-2", "S0-LGL-014",
    "S0-LGL-015", "S0-LGL-302-1", "S0-LOG-006", "S0-LOG-007", "S0-LOG-008",
    "S0-LOG-014", "S0-LOG-306-2", "S0-MFG-001", "S0-MFG-002", "S0-MFG-003",
    "S0-MFG-005", "S0-MFG-007", "S0-MFG-012", "S0-MFG-013", "S0-MFG-014",
    "S0-MFG-301-2", "S0-MFG-302-2", "S0-MFG-303-1", "S0-MFG-303-2",
    "S0-MFG-305-1", "S0-MFG-305-2", "S0-MFG-306-2", "S0-MFG-307-1",
    "S0-MFG-307-2", "S0-MFG-309-1", "S0-MFG-309-2", "S0-PRP-202-1",
    "S0-PRP-203-1", "S0-PRP-203-2", "S0-PRP-204-1", "S0-PRP-204-2",
    "S0-PRP-205-1", "S0-PRP-205-2", "S0-PRP-206-1", "S0-RTL-003",
    "S0-RTL-006", "S0-RTL-007", "S0-RTL-009", "S0-RTL-011", "S0-RTL-012",
    "S0-RTL-013", "S0-RTL-014", "S0-RTL-015", "S0-RTL-301-1", "S0-RTL-301-2",
    "S0-RTL-302-1", "S0-RTL-302-2", "S0-RTL-303-1", "S0-RTL-303-2",
    "S0-RTL-304-1", "S0-RTL-304-2", "S0-RTL-305-2", "S0-RTL-307-2",
    "S0-SPF-006", "S0-SPF-007", "S0-SPF-008", "S0-SPF-010", "S0-SPF-012",
    "S0-SPF-014", "S0-SPF-015", "S0-SPF-301-2", "S0-SPF-302-1",
    "S0-SPF-303-2", "S0-SPF-305-1", "S0-SPF-306-1", "S0-SPF-306-2",
    "S0-SPF-307-1", "S0-SPF-307-2", "S0-SPF-308-1", "S0-SPF-308-2",
    "S0-SPF-309-2", "S0-TEL-014", "S0-TEL-015", "S0-TEL-301-1", "S0-TRV-014",
    "S0-TRV-015", "S0-TRV-302-2", "S0-TRV-304-1", "S0-TRV-304-2",
    "S0-TXT-007", "S0-TXT-008", "S0-TXT-011", "S0-TXT-012", "S0-TXT-013",
    "S0-TXT-014", "S0-TXT-301-1", "S0-TXT-301-2", "S0-TXT-302-1",
    "S0-TXT-302-2", "S0-TXT-303-1", "S0-TXT-303-2", "S0-TXT-304-1",
    "S0-TXT-304-2", "S0-TXT-305-1", "S0-TXT-305-2", "S0-TXT-307-1",
    "S0-TXT-307-2", "S0-TXT-308-2", "S0-TXT-309-1", "S0-TXT-309-2",
    "S01-AUT-201-2", "S01-AUT-203-1", "S01-AUT-203-2", "S01-AUT-204-1",
    "S01-AUT-206-1", "S01-AUT-209-1", "S01-BPC-202-1", "S01-BPC-203-1",
    "S01-BPC-206-1", "S01-BPC-206-2", "S01-BPC-207-2", "S01-BPC-209-1",
    "S01-CEL-001", "S01-CEL-002", "S01-CEL-003", "S01-CEL-004", "S01-CEL-005",
    "S01-CEL-011", "S01-CEL-012", "S01-CEL-013", "S01-CEL-016", "S01-CEL-017",
    "S01-CEL-018", "S01-CEL-306-1", "S01-CEL-306-2", "S01-CEL-309-1",
    "S01-DLV-005", "S01-DLV-007", "S01-DLV-008", "S01-DLV-009", "S01-DLV-011",
    "S01-DLV-012", "S01-DLV-014", "S01-DLV-015", "S01-DLV-016", "S01-DLV-017",
    "S01-DLV-018", "S01-DLV-301-2", "S01-DLV-302-2", "S01-DLV-304-1",
    "S01-DLV-305-2", "S01-DLV-306-1", "S01-DLV-306-2", "S01-DLV-308-1",
    "S01-DLV-309-1", "S01-ECM-016", "S01-ECM-017", "S01-ECM-018",
    "S01-EDU-011", "S01-EDU-012", "S01-EDU-015", "S01-EDU-302-1",
    "S01-EDU-303-1", "S01-EDU-306-1", "S01-EDU-306-2", "S01-EDU-307-1",
    "S01-EDU-307-2", "S01-ENR-001", "S01-ENR-002", "S01-ENR-011",
    "S01-ENR-012", "S01-ENR-015", "S01-ENR-019", "S01-ENR-020",
    "S01-ENR-302-1", "S01-ENR-302-2", "S01-ENR-304-1", "S01-ENR-304-2",
    "S01-ENR-305-1", "S01-ENR-306-1", "S01-ENR-306-2", "S01-FNB-001",
    "S01-FNB-002", "S01-FNB-007", "S01-FNB-009", "S01-FNB-301-1",
    "S01-FNB-305-2", "S01-FSH-003", "S01-FSH-007", "S01-FSH-009",
    "S01-FSH-010", "S01-FSH-011", "S01-FSH-012", "S01-FSH-013", "S01-FSH-019",
    "S01-FSH-301-1", "S01-FSH-301-2", "S01-FSH-302-2", "S01-FSH-304-2",
    "S01-FSH-305-2", "S01-FSH-307-2", "S01-HLT-012", "S01-LGL-001",
    "S01-LGL-002", "S01-LGL-003", "S01-LGL-011", "S01-LGL-012", "S01-LGL-013",
    "S01-LGL-014", "S01-LGL-019", "S01-LGL-303-1", "S01-LOG-008",
    "S01-LOG-010", "S01-LOG-011", "S01-LOG-014", "S01-LOG-017", "S01-LOG-018",
    "S01-LOG-019", "S01-LOG-020", "S01-LOG-301-1", "S01-LOG-302-2",
    "S01-LOG-306-1", "S01-MFG-001", "S01-MFG-002", "S01-MFG-003",
    "S01-MFG-004", "S01-MFG-005", "S01-MFG-006", "S01-MFG-007", "S01-MFG-008",
    "S01-MFG-009", "S01-MFG-010", "S01-MFG-011", "S01-MFG-012", "S01-MFG-013",
    "S01-MFG-014", "S01-MFG-015", "S01-MFG-018", "S01-MFG-301-2",
    "S01-MFG-302-1", "S01-MFG-302-2", "S01-MFG-303-2", "S01-MFG-304-1",
    "S01-MFG-304-2", "S01-MFG-305-1", "S01-MFG-306-1", "S01-MFG-306-2",
    "S01-MFG-309-1", "S01-MFG-309-2", "S01-NGO-302-2", "S01-PHM-005",
    "S01-PHM-302-2", "S01-PRP-206-1", "S01-PRP-206-2", "S01-RTL-001",
    "S01-RTL-002", "S01-RTL-003", "S01-RTL-005", "S01-RTL-006", "S01-RTL-009",
    "S01-RTL-302-2", "S01-RTL-303-1", "S01-RTL-305-2", "S01-SPF-005",
    "S01-SPF-006", "S01-SPF-007", "S01-SPF-008", "S01-SPF-009", "S01-SPF-010",
    "S01-SPF-011", "S01-SPF-012", "S01-SPF-017", "S01-SPF-019", "S01-SPF-020",
    "S01-SPF-302-1", "S01-SPF-303-1", "S01-SPF-303-2", "S01-SPF-305-1",
    "S01-SPF-306-1", "S01-SPF-306-2", "S01-SPF-308-2", "S01-SPF-309-2",
    "S01-TEL-301-2", "S01-TEL-305-2", "S01-TRV-011", "S01-TRV-014",
    "S01-TRV-018", "S01-TRV-302-2", "S01-TRV-303-1", "S01-TRV-303-2",
    "S01-TRV-304-1", "S01-TXT-001", "S01-TXT-002", "S01-TXT-003",
    "S01-TXT-004", "S01-TXT-005", "S01-TXT-006", "S01-TXT-007", "S01-TXT-009",
    "S01-TXT-012", "S01-TXT-014", "S01-TXT-301-1", "S01-TXT-302-2",
    "S01-TXT-303-2", "S01-TXT-304-1", "S01-TXT-304-2", "S01-TXT-305-1",
    "S01-TXT-306-1", "S01-TXT-307-1", "S01-TXT-308-2", "S01-TXT-309-2",
    "S10-AUT-203-1", "S10-AUT-203-2", "S10-AUT-209-2", "S10-BPC-202-1",
    "S10-BPC-203-1", "S10-BPC-205-1", "S10-BPC-206-1", "S10-BPC-206-2",
    "S10-BPC-209-2", "S10-CEL-002", "S10-CEL-004", "S10-CEL-006",
    "S10-CEL-007", "S10-CEL-008", "S10-CEL-009", "S10-CEL-011", "S10-CEL-012",
    "S10-CEL-013", "S10-CEL-014", "S10-CEL-015", "S10-CEL-020", "S10-CEL-021",
    "S10-CEL-022", "S10-CEL-023", "S10-CEL-306-1", "S10-CEL-306-2",
    "S10-CEL-308-1", "S10-CEL-309-2", "S10-DLV-004", "S10-DLV-007",
    "S10-DLV-008", "S10-DLV-009", "S10-DLV-014", "S10-DLV-016", "S10-DLV-017",
    "S10-DLV-019", "S10-DLV-301-1", "S10-DLV-303-2", "S10-DLV-304-2",
    "S10-DLV-305-1", "S10-DLV-306-2", "S10-DLV-307-1", "S10-DLV-309-2",
    "S10-ECM-001", "S10-ECM-018", "S10-EDU-001", "S10-EDU-002", "S10-EDU-003",
    "S10-EDU-004", "S10-EDU-005", "S10-EDU-006", "S10-EDU-007", "S10-EDU-008",
    "S10-EDU-009", "S10-EDU-302-1", "S10-EDU-302-2", "S10-EDU-303-1",
    "S10-EDU-306-1", "S10-EDU-306-2", "S10-EDU-309-1", "S10-ENR-006",
    "S10-ENR-007", "S10-ENR-008", "S10-ENR-009", "S10-ENR-010", "S10-ENR-012",
    "S10-ENR-013", "S10-ENR-302-1", "S10-ENR-302-2", "S10-ENR-304-1",
    "S10-ENR-304-2", "S10-ENR-306-1", "S10-ENR-306-2", "S10-FNB-011",
    "S10-FNB-012", "S10-FNB-013", "S10-FNB-014", "S10-FSH-004", "S10-FSH-005",
    "S10-FSH-006", "S10-FSH-007", "S10-FSH-009", "S10-FSH-010", "S10-FSH-016",
    "S10-FSH-017", "S10-FSH-018", "S10-HLT-008", "S10-LGL-019", "S10-LOG-005",
    "S10-LOG-006", "S10-LOG-008", "S10-LOG-009", "S10-LOG-010", "S10-LOG-014",
    "S10-LOG-301-1", "S10-LOG-306-2", "S10-MFG-005", "S10-MFG-006",
    "S10-MFG-007", "S10-MFG-008", "S10-MFG-009", "S10-MFG-010", "S10-MFG-011",
    "S10-MFG-012", "S10-MFG-017", "S10-MFG-019", "S10-MFG-020", "S10-MFG-021",
    "S10-MFG-022", "S10-MFG-023", "S10-MFG-302-1", "S10-MFG-302-2",
    "S10-MFG-303-1", "S10-MFG-305-1", "S10-MFG-305-2", "S10-MFG-306-2",
    "S10-MFG-307-2", "S10-MFG-309-1", "S10-PHM-009", "S10-PHM-302-1",
    "S10-PRP-202-2", "S10-RTL-010", "S10-RTL-011", "S10-RTL-013",
    "S10-RTL-014", "S10-RTL-305-2", "S10-RTL-308-2", "S10-SPF-007",
    "S10-SPF-010", "S10-SPF-013", "S10-SPF-014", "S10-SPF-015", "S10-SPF-020",
    "S10-SPF-021", "S10-SPF-022", "S10-SPF-302-1", "S10-SPF-302-2",
    "S10-SPF-305-2", "S10-SPF-306-1", "S10-SPF-306-2", "S10-SPF-308-1",
    "S10-SPF-309-1", "S10-SPF-309-2", "S10-TEL-306-2", "S10-TRV-006",
    "S10-TRV-018", "S10-TRV-020", "S10-TRV-024", "S10-TRV-025",
    "S10-TRV-301-1", "S10-TRV-302-2", "S10-TRV-303-2", "S10-TXT-004",
    "S10-TXT-005", "S10-TXT-006", "S10-TXT-008", "S10-TXT-013", "S10-TXT-014",
    "S10-TXT-016", "S10-TXT-019", "S10-TXT-025", "S10-TXT-301-1",
    "S10-TXT-302-1", "S10-TXT-304-2", "S10-TXT-305-1", "S10-TXT-305-2",
    "S10-TXT-306-1", "S10-TXT-306-2", "S10-TXT-308-1", "S10-TXT-309-1",
)

#: The subject is a SECOND site, branch, outlet or property.
REQUIRES_MULTIPLE_LOCATIONS: tuple[str, ...] = (
    "S0-NGO-309-1", "S0-TRV-307-1", "S0-TRV-307-2", "S01-FNB-307-1",
    "S01-NGO-309-1", "S01-RTL-307-1", "S01-TRV-307-1", "S10-DLV-303-1",
    "S10-FNB-001", "S10-FNB-002", "S10-FNB-003", "S10-FNB-005",
    "S10-FNB-301-1", "S10-FNB-303-1", "S10-FNB-307-1", "S10-FNB-309-2",
    "S10-LOG-303-1", "S10-NGO-014", "S10-NGO-309-2", "S10-PHM-010",
    "S10-PHM-012", "S10-RTL-005", "S10-RTL-006", "S10-RTL-007", "S10-RTL-008",
    "S10-RTL-009", "S10-RTL-015", "S10-RTL-017", "S10-RTL-303-1",
    "S10-RTL-307-1", "S10-RTL-307-2", "S10-SPF-005", "S10-SPF-006",
    "S10-SPF-008", "S10-SPF-009", "S10-SPF-025", "S10-SPF-303-1",
    "S10-TRV-001", "S10-TRV-002", "S10-TRV-003", "S10-TRV-005",
    "S10-TRV-303-1", "S10-TRV-307-1", "S10-TRV-307-2", "S10-TXT-303-1",
)


def _set(column: str, codes: tuple[str, ...], value: bool) -> None:
    """Flip `column` for these codes, skipping any the catalogue does not have.

    Raises only when NONE are present, which means this ran against the wrong
    database, not that the catalogue drifted. See b5d4e31a7c92._set.
    """
    bind = op.get_bind()
    present = {
        row[0]
        for row in bind.execute(
            text("SELECT question_code FROM questions WHERE question_code = ANY(:codes)"),
            {"codes": list(codes)},
        ).all()
    }
    if not present:
        raise RuntimeError(
            f"None of the {len(codes)} questions {column} names are in this "
            "catalogue -- check which database this ran against."
        )
    bind.execute(
        text(
            f"UPDATE questions SET {column} = :value, updated_at = now() "
            "WHERE question_code = ANY(:codes)"
        ),
        {"value": value, "codes": sorted(present)},
    )
    missing = len(set(codes) - present)
    print(f"b2f6d81c4e97: {column} {value} on {len(present)} of {len(codes)}"
          + (f"; {missing} not in this catalogue" if missing else ""))


def upgrade() -> None:
    _set("requires_operating_role", REQUIRES_OPERATING_ROLE, True)
    _set("requires_multiple_locations", REQUIRES_MULTIPLE_LOCATIONS, True)


def downgrade() -> None:
    # Only this file's codes, and none of b5d4e31a7c92's, so the 76 earlier
    # marks survive a downgrade of this one.
    _set("requires_operating_role", REQUIRES_OPERATING_ROLE, False)
    _set("requires_multiple_locations", REQUIRES_MULTIPLE_LOCATIONS, False)
