"""b2f6d81c4e97 -- operator-only questions, second pass over every industry."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
VERSIONS = BACKEND / "alembic" / "versions"


def _load(revision):
    (path,) = sorted(VERSIONS.glob(f"*{revision}*.py"))
    spec = importlib.util.spec_from_file_location(f"_mig_{revision}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


NEW = _load("b2f6d81c4e97")
OLD = _load("b5d4e31a7c92")


def _catalogue_codes() -> set[str]:
    sources = [*VERSIONS.glob("*seed_twelve_industry*.py"),
               *VERSIONS.glob("*seed_industry_batch_*.py"),
               *(BACKEND / "data" / "question_batches").glob("batch*_industries_*.sql")]
    codes = set()
    for p in sources:
        codes |= set(re.findall(r"'(S[0-9]+-[A-Z]{3}-[0-9A-Za-z-]+)'", p.read_text("utf-8")))
    return codes


def test_the_questions_the_real_founder_was_asked_are_now_marked():
    for code in ("S01-EDU-012",    # would classes still run?
                 "S0-EDU-302-2",   # if you personally stopped teaching...
                 "S0-EDU-301-1",   # running your institute
                 "S01-EDU-307-2",  # the institute is improving
                 "S01-EDU-015"):   # trained to teach your programme
        assert code in NEW.REQUIRES_OPERATING_ROLE


def test_questions_true_for_an_app_are_not_marked():
    for code in ("S01-EDU-002",    # at which lesson do most learners stop?
                 "S01-EDU-007",    # what share of free users pay?
                 "S10-EDU-015"):   # sales counsellors -- edtech apps have them too
        assert code not in NEW.REQUIRES_OPERATING_ROLE


def test_every_code_exists_and_is_listed_once():
    catalogue = _catalogue_codes()
    for codes in (NEW.REQUIRES_OPERATING_ROLE, NEW.REQUIRES_MULTIPLE_LOCATIONS):
        assert len(codes) == len(set(codes))
        assert set(codes) <= catalogue, sorted(set(codes) - catalogue)[:5]
    assert not set(NEW.REQUIRES_OPERATING_ROLE) & set(NEW.REQUIRES_MULTIPLE_LOCATIONS)


def test_earlier_marks_are_left_to_their_own_migration():
    """Disjoint, so downgrading this one cannot undo any of b5d4e31a7c92."""
    old = set(OLD._REQUIRES_OPERATING_ROLE) | set(OLD._REQUIRES_MULTIPLE_LOCATIONS)
    new = set(NEW.REQUIRES_OPERATING_ROLE) | set(NEW.REQUIRES_MULTIPLE_LOCATIONS)
    assert not old & new


def test_software_industries_lose_nothing():
    for code in (*NEW.REQUIRES_OPERATING_ROLE, *NEW.REQUIRES_MULTIPLE_LOCATIONS):
        assert code.split("-")[1] not in {"SAS", "GAM"}


def test_the_review_document_lists_exactly_these_codes():
    doc = (BACKEND.parent / "docs" / "drafts"
           / "operator-only-questions-second-pass.md").read_text("utf-8")
    listed = set(re.findall(r"^\| `(S[0-9]+-[A-Z]{3}-[0-9A-Za-z-]+)` \|", doc, re.M))
    assert listed == set(NEW.REQUIRES_OPERATING_ROLE) | set(NEW.REQUIRES_MULTIPLE_LOCATIONS)
