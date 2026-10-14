"""The founder stage list exists in THREE places. They must agree.

  1. founder_stages                       -- the table, dumped to
                                             data/reference/01_founder_stages.sql
  2. frontend/src/data/onboardingQuestions.js (STAGE_GROUPS)
                                          -- the onboarding picker
  3. diagnosis/engine.py (_STAGE_ORDER_TO_GROUP)
                                          -- which question bank a founder gets

They agree today. Nothing makes them agree tomorrow: the frontend file's own
comment says "confirmed against the live table" and "Change both together",
which is a note asking a human to remember, and the engine constant is a third
copy neither of them mentions.

Editing `founder_stages` is the dangerous move. A renamed stage leaves the
picker offering a name that no longer resolves to a stage_id; a reordered one
leaves the engine handing out the wrong question bank while every page still
looks right. Both fail silently, in production, for whoever onboards next.

This is the cheap half of the fix -- it does not remove the duplication, it
just refuses to let the copies drift apart quietly. /reference/stages exists
to remove it properly, but it does not return the per-stage blurbs the picker
shows, so the frontend cannot adopt it as written.
"""

import json
import re

import pytest

from app.api.v1.diagnosis.engine import _STAGE_ORDER_TO_GROUP
from app.core.paths import BACKEND_DIR

SEED = BACKEND_DIR / "data" / "reference" / "01_founder_stages.sql"
PICKER = (BACKEND_DIR.parent / "frontend" / "src" / "data" / "onboardingQuestions.js")


def _seeded_stages() -> list[dict]:
    """(stage_order, stage_name, onboarding_label) from the reference dump.

    Read from the committed dump rather than the database: this has to fail in
    CI, which has no seeded `founder_stages`, and the dump is what a fresh
    environment is actually built from.
    """
    sql = SEED.read_text(encoding="utf-8")
    columns = [c.strip().strip('"') for c in
               re.search(r'insert into "founder_stages" \((.*?)\) values',
                         sql, re.S).group(1).split(",")]
    i_order = columns.index("stage_order")
    i_name = columns.index("stage_name")
    i_label = columns.index("onboarding_label")

    rows = []
    for statement in re.finditer(r"values \((.*?)\) on conflict", sql, re.S):
        values = re.findall(r"'((?:[^']|'')*)'|NULL", statement.group(1))
        rows.append({"order": int(values[i_order]),
                     "name": values[i_name],
                     "label": values[i_label]})
    return sorted(rows, key=lambda r: r["order"])


def _picker_stages() -> list[dict]:
    """(order, name, group) from STAGE_GROUPS in the onboarding file.

    Parsed with a regex rather than a JS engine on purpose: the alternative is
    a node dependency in the Python suite, for a literal array of eight
    objects. If the file's shape ever changes enough to break this, the parse
    fails loudly and someone reads this test -- which is the point.
    """
    js = PICKER.read_text(encoding="utf-8")
    block = js.split("export const STAGE_GROUPS", 1)[1].split("\n];", 1)[0]
    rows = []
    for group_match in re.finditer(
            r"group:\s*'([^']+)'.*?stages:\s*\[(.*?)\]", block, re.S):
        group = group_match.group(1)
        for stage in re.finditer(r"name:\s*'([^']+)',\s*order:\s*(\d+)",
                                 group_match.group(2)):
            rows.append({"order": int(stage.group(2)),
                         "name": stage.group(1),
                         "label": group})
    return sorted(rows, key=lambda r: r["order"])


@pytest.mark.skipif(not PICKER.exists(),
                    reason="frontend not checked out beside the backend")
def test_the_picker_offers_exactly_the_seeded_stages():
    """Same count, same names, same orders, same groups.

    `stage` resolves to a stage_id BY NAME (see STAGE_BY_NAME), so a rename on
    either side does not fail -- it silently stops resolving.
    """
    assert _picker_stages() == _seeded_stages(), (
        "frontend/src/data/onboardingQuestions.js STAGE_GROUPS no longer matches "
        "backend/data/reference/01_founder_stages.sql -- change both together"
    )


def test_the_engine_group_boundaries_match_the_seeded_labels():
    """_STAGE_ORDER_TO_GROUP maps a stage_order to a question bank. Its
    boundaries are the LAST order in each onboarding_label group, so a stage
    inserted mid-list moves a boundary the engine does not know about."""
    seeded = _seeded_stages()
    last_order_per_label: dict[str, int] = {}
    for row in seeded:
        last_order_per_label[row["label"]] = row["order"]

    expected = sorted(last_order_per_label.values())
    actual = sorted(max_order for max_order, _group in _STAGE_ORDER_TO_GROUP)
    assert actual == expected, (
        "_STAGE_ORDER_TO_GROUP in app/api/v1/diagnosis/engine.py no longer "
        f"matches the seeded onboarding_label groups {last_order_per_label}"
    )


def test_every_seeded_stage_falls_in_exactly_one_engine_group():
    """No stage above the last boundary -- it would match no group at all."""
    highest_boundary = max(order for order, _ in _STAGE_ORDER_TO_GROUP)
    unreachable = [r for r in _seeded_stages() if r["order"] > highest_boundary]
    assert not unreachable, f"stages past the last group boundary: {unreachable}"
