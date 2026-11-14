"""The frontend's offline plan-name table must agree with the catalog.

WHAT THIS PROTECTS. `PlanTier` ids and founder-facing names are deliberately
different words, and the two that differ are the expensive ones:

    basic   -> "Starter"   (Rs 199)
    starter -> "Plus"      (Rs 499)

The ids are database values -- renaming one means migrating every
`founders.plan_type` row, both CHECK constraints and the Razorpay plan
mapping -- so they stay as they are and `Plan.name` carries the word marketing
edits.

THE FRONTEND KEEPS ITS OWN COPY (services/plans.js, PLAN_NAMES) so a label is
right offline and before any request resolves. The server's name wins when it
is available; the table is the fallback. That is a sound design and this is
its one failure mode: rename a plan in the catalog, and the table silently
keeps serving the old word to anyone whose `/plans/me` has not come back yet.

That exact class of bug has already shipped once, which is why the table's own
comment records it: PlatformLayout built a label from the tier id, so the
Rs 499 and Rs 199 plans both rendered as "Ally Starter" -- two plans, one
label, and no way for support to tell them apart from a screenshot.

Lives in the backend suite because that is the side that changes: a rename
happens in catalog.py, and this fails there rather than in a frontend test
nobody runs when editing Python.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.plans.catalog import PLANS

_PLANS_JS = (Path(__file__).resolve().parents[2]
             / "frontend" / "src" / "services" / "plans.js")


def _frontend_plan_names() -> dict[str, str]:
    """Parse `export const PLAN_NAMES = { ... }` without running JavaScript."""
    source = _PLANS_JS.read_text(encoding="utf-8")
    match = re.search(r"export const PLAN_NAMES\s*=\s*\{([^}]*)\}", source)
    assert match, "PLAN_NAMES is no longer a flat object literal in plans.js"
    return dict(re.findall(r"(\w+)\s*:\s*'([^']*)'", match.group(1)))


@pytest.mark.skipif(not _PLANS_JS.exists(),
                    reason="frontend not present in this checkout")
def test_frontend_plan_names_match_the_catalog():
    frontend = _frontend_plan_names()
    backend = {tier.value: plan.name for tier, plan in PLANS.items()}

    assert frontend == backend, (
        "frontend/src/services/plans.js::PLAN_NAMES has drifted from "
        "app/plans/catalog.py.\n"
        f"  catalog  : {backend}\n"
        f"  frontend : {frontend}\n"
        "Until /plans/me resolves, founders would be shown the stale word."
    )


@pytest.mark.skipif(not _PLANS_JS.exists(),
                    reason="frontend not present in this checkout")
def test_the_two_tiers_whose_id_and_name_differ_still_do():
    """Guards the mapping itself, so a 'tidy-up' that aligns them is loud."""
    frontend = _frontend_plan_names()
    assert frontend["basic"] == "Starter", "Rs 199 is shown as Starter"
    assert frontend["starter"] == "Plus", "Rs 499 is shown as Plus"
