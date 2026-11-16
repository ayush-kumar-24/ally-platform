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


# ── the pricing comparison table ────────────────────────────────────────────
#
# Billing.jsx draws two things: feature cards, which read the live /plans
# response, and COMPARE_ROWS, which is a hardcoded table. The cards moved to
# weekly tokens by themselves because the backend sends the number; the table
# did not, and sat there advertising "3,500 tokens per day" next to a card
# saying 25,000 per week. Two prices for the same plan on one screen.
#
# Hardcoding it is a reasonable choice -- the table has rows the API knows
# nothing about ("In report", "Basic view") -- so this pins the one row that
# carries a number instead of arguing with the design.

_BILLING_JSX = (Path(__file__).resolve().parents[2]
                / "frontend" / "src" / "pages" / "Billing.jsx")


def _compare_token_row() -> tuple[str, dict[str, str]]:
    """The label and per-tier values of the tokens row in COMPARE_ROWS."""
    source = _BILLING_JSX.read_text(encoding="utf-8")
    match = re.search(r"\{\s*label:\s*'(Tokens[^']*)'\s*,([^}]*)\}", source)
    assert match, "the tokens row is no longer a flat object literal in Billing.jsx"
    return match.group(1), dict(re.findall(r"(\w+)\s*:\s*'([^']*)'", match.group(2)))


@pytest.mark.skipif(not _BILLING_JSX.exists(),
                    reason="frontend not present in this checkout")
def test_the_comparison_table_quotes_the_catalogs_weekly_numbers():
    from app.plans.catalog import PlanTier

    label, values = _compare_token_row()
    assert label == "Tokens per week", (
        f"Billing.jsx still advertises '{label}'. The ceiling is weekly "
        "(app/plans/catalog.py) -- a table saying 'per day' promises a founder "
        "seven times what they get."
    )

    expected = {
        # en-IN grouping, as the rest of the table and the cards use.
        "starter": f"{PLANS[PlanTier.STARTER].weekly_token_limit:,}",
        "pro": f"{PLANS[PlanTier.PRO].weekly_token_limit:,}",
    }
    assert {k: values[k] for k in expected} == expected, (
        "frontend/src/pages/Billing.jsx::COMPARE_ROWS has drifted from "
        "app/plans/catalog.py.\n"
        f"  catalog  : {expected}\n"
        f"  frontend : {values}"
    )
    # Rs 199 has no metered surface at all, so it must not quote a number.
    assert values["basic"] in {"—", "-"}, (
        "Starter (Rs 199) has no chat, so no token allowance to advertise"
    )
