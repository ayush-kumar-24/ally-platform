"""The question that decides whether the care questions apply is asked first.

From the 16 Oct run, a founder selling reorder software to independent
pharmacies was asked who hands over the money -- "the patient, an employer, an
insurer or the government" -- then how much a patient would pay, then how she
would get patient consent, and only THEN whether her business is a device, a
clinic, a pharmacy or software used by any of those.

That last one is the gate. Her payer, a shop owner, was not an option in the
first question at all.

The cause was ordering. _sort_key ranks by (category, priority,
difficulty_level, question_id); these all sit in Idea & Validation and all are
CORE, so difficulty decided -- and the gate was level 2 while two questions it
gates were level 1.

These tests use the engine's own sort key rather than a copy of it, and read
the questions from the live bank, so they fail if either the key or the data
moves back.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.api.v1.diagnosis.engine import _sort_key
from app.db.session import SessionLocal

GATE = "Is your business a medical device, a clinic, a pharmacy, a consultation service"


@pytest.fixture(scope="module")
def care_questions():
    """Every care-model question in the gate's own category, from the real bank."""
    session = SessionLocal()
    try:
        rows = session.execute(text(
            "SELECT question_id, category, priority, difficulty_level, question_text "
            "FROM questions "
            "WHERE (question_text ILIKE '%patient%' OR question_text ILIKE '%clinic%' "
            "       OR question_text ILIKE '%insurer%' OR question_text LIKE :gate) "
            "  AND category = 'Idea & Validation'"
        ), {"gate": GATE + "%"}).mappings().all()
    finally:
        session.close()
    return [dict(r) for r in rows]


def _as_question(row):
    from types import SimpleNamespace
    return SimpleNamespace(
        question_id=row["question_id"], category=row["category"],
        priority=row["priority"], difficulty_level=row["difficulty_level"],
    )


# --- the regression --------------------------------------------------------

def test_the_gate_is_asked_before_every_question_it_gates(care_questions):
    assert care_questions, "no care-model questions found -- check the bank"
    ordered = sorted(care_questions, key=lambda r: _sort_key(_as_question(r)))
    first = ordered[0]["question_text"]
    assert first.startswith(GATE), (
        "the gate must sort first; got instead: " + first[:80]
    )


def test_the_three_questions_from_the_live_run_all_sort_after_it(care_questions):
    """The specific three she was asked before being asked the gate."""
    by_text = {r["question_text"]: r for r in care_questions}
    gate = next(r for t, r in by_text.items() if t.startswith(GATE))
    gate_key = _sort_key(_as_question(gate))
    for fragment in ("Who actually hands over the money",
                     "How much would your buyer pay for this out of their own pocket",
                     "How will you ask patients for permission"):
        row = next((r for t, r in by_text.items() if t.startswith(fragment)), None)
        assert row is not None, f"missing from the bank: {fragment}"
        assert gate_key < _sort_key(_as_question(row)), f"gate sorts after: {fragment}"


# --- what must not change --------------------------------------------------

def test_no_care_question_was_deleted(care_questions):
    """They are correct for a clinic or a device. Only the order changed."""
    session = SessionLocal()
    try:
        total = session.execute(text(
            "SELECT count(*) FROM questions WHERE question_text ILIKE '%patient%' "
            "OR question_text ILIKE '%clinician%' OR question_text ILIKE '%clinic%'"
        )).scalar()
    finally:
        session.close()
    assert total >= 40, f"care-model questions appear to have been removed: {total}"


def test_the_gate_still_sits_in_its_original_category(care_questions):
    gate = next(r for r in care_questions if r["question_text"].startswith(GATE))
    assert gate["category"] == "Idea & Validation"
    assert gate["priority"] == "CORE"
