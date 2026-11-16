"""What a Free account may do once PUBLIC_LAUNCH is on: the diagnosis, not the report.

WHY THIS IS A TEST AND NOT A COMMENT. Free is not one tier among four. It is
the tier every new signup lands on (`founders.plan_type` defaults to 'free')
and the tier every cancelled subscriber returns to
(payments/subscriptions.py). Anything granted here is granted to everyone who
has never paid and everyone who has stopped paying, for as long as their
account exists, and the bill arrives monthly with nobody having decided to
spend it.

THE LINE IS THE REPORT. Pay-to-reveal: a founder signs up, runs the whole
diagnosis without meeting a price, and pays at the moment the report is ready
to read -- when the value is already in front of them. That makes two
opposite mistakes possible, and this file exists to catch both:

  * DIAGNOSIS leaving the set would put a price at the door, which is the one
    thing the model is designed not to do;
  * REPORTS entering it would give away the thing Rs 199 sells, silently.

Neither shows up in a code review as anything but a one-line edit to a
frozenset, and neither is visible in the product until someone reads an
invoice or a revenue report. So the budgets are checked here too: they meter
chat and planning, which Free does not carry at launch, and a non-zero number
beside an ungranted feature is how "15,700 tokens a day for every signup"
survived into production once already.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

from app.plans.catalog import Feature, PlanTier, sold_plans

#: Read in a subprocess because the catalog resolves settings.PUBLIC_LAUNCH at
#: import: one process cannot hold both answers, and the launch configuration
#: is exactly the one no developer runs locally.
_PROBE = """
import json
from app.plans.catalog import PLANS, PlanTier
f = PLANS[PlanTier.FREE]
print(json.dumps({
    "features": sorted(x.value for x in f.features),
    "signup_credits": f.signup_credits,
    "weekly_token_limit": f.weekly_token_limit,
    "planning_weekly_token_limit": f.planning_weekly_token_limit,
    "diagnosis_lifetime_limit": f.diagnosis_lifetime_limit,
    "tagline": f.tagline,
}))
"""


def _free_plan_at_launch() -> dict:
    env = {**os.environ, "PUBLIC_LAUNCH": "true"}
    out = subprocess.run([sys.executable, "-c", _PROBE], check=True,
                         capture_output=True, text=True, env=env)
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_free_still_gets_the_diagnosis_at_public_launch():
    """Without this the model becomes pay-at-the-door, which it is not."""
    assert Feature.DIAGNOSIS.value in _free_plan_at_launch()["features"], (
        "Free no longer includes the diagnosis, so a founder meets a price "
        "before Ally has shown them anything. That is a pricing decision -- "
        "change this test deliberately."
    )


def test_free_never_gets_the_report():
    """REPORTS is the paywall. Rs 199 buys exactly this."""
    assert Feature.REPORTS.value not in _free_plan_at_launch()["features"], (
        "Free includes the report, which is the thing the Rs 199 tier sells."
    )


def test_free_carries_nothing_beyond_the_diagnosis():
    """Stated as an exact set: a feature added here is revenue given away."""
    assert set(_free_plan_at_launch()["features"]) == {
        Feature.DIAGNOSIS.value,
        Feature.VOICE_DIAGNOSIS.value,
    }


def test_the_one_free_run_is_still_capped_at_one():
    """Pay-to-reveal rests on this: free diagnosis, not unlimited model runs."""
    assert _free_plan_at_launch()["diagnosis_lifetime_limit"] == 1


def test_free_spends_no_chat_or_planning_budget_at_launch():
    """The ceilings meter surfaces Free does not carry there."""
    plan = _free_plan_at_launch()
    assert plan["signup_credits"] == 0
    assert plan["weekly_token_limit"] == 0
    assert plan["planning_weekly_token_limit"] == 0


def test_free_is_never_offered_for_sale():
    """True in both modes: the pricing page shows the three paid tiers only."""
    assert PlanTier.FREE not in {p.tier for p in sold_plans()}
    assert [p.name for p in sold_plans()] == ["Starter", "Plus", "Pro"]
