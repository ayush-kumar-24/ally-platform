"""The action plan behind the founder's next steps -- the HOW, not the WHAT.

Two founder-facing pages read the report's recommendations, and until this
module existed they read the SAME thing: "Next steps" and "Recommendations"
both flattened `priority_actions` into a list of action lines and rendered it,
so a founder clicked between two sidebar entries and was shown one list twice
under two different headings.

The split this module draws:

  * NEXT STEPS answers WHAT TO DO. It is the report's 3+3 plan -- the exact
    lines `priority_actions` shows. Unchanged; that page was already right.
  * RECOMMENDATIONS answers HOW TO GET THERE. For each of those same lines,
    the curated method attached to the intervention that produced it:
    `interventions.recommended_frameworks` (a name and a one-line brief each)
    and `interventions.capability_domain` as the area of the business the move
    belongs to.

`recommended_frameworks` is seeded on every intervention -- four per row, with
briefs written for a founder to read -- and before this it reached no founder
through any endpoint. The recommendation engine selected the intervention and
then threw away everything on it except the step list.

Two properties this is built to keep:

  * The steps here are the SAME steps, computed by the same
    `capped_action_lines` the report section uses -- not a parallel
    re-derivation. A page that explains how to reach step 2 must be explaining
    the step 2 the founder was actually shown.
  * Nothing is invented. A step whose intervention carries no frameworks comes
    back with an empty list and the page says so, rather than filling the card
    with generic advice -- the same rule the rest of the report runs on.

Read-time, by intervention_id: the plan is assembled from the interventions
table on every request rather than frozen into the report at generation, so
reports that already exist get it without being regenerated.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.reports.generator import capped_action_lines
from app.api.v1.reports.payload import action_items
from app.api.v1.reports.schemas import PlanFramework, PlanStep
from app.models import Intervention

#: How many frameworks a single step card carries. The seeded rows hold four
#: and all four are real, but a card that lists four methods for one action
#: reads as a reading list rather than a recommendation -- the founder has up
#: to six steps on this page. The rows are ordered most-applicable-first by the
#: curation, so the head of the list is the one to act on.
_FRAMEWORKS_PER_STEP = 3


def _frameworks(raw) -> list[PlanFramework]:
    """`interventions.recommended_frameworks` -> founder-facing cards.

    Tolerant of shape: the column is jsonb and the seeded rows are
    `{"name", "brief"}`, but a bare string is accepted as a name-only entry
    rather than dropped. Anything with no name at all IS dropped -- a brief
    with nothing to attach it to is not a recommendation.
    """
    out: list[PlanFramework] = []
    for item in (raw or []):
        if isinstance(item, Mapping):
            name = str(item.get("name") or "").strip()
            brief = str(item.get("brief") or "").strip() or None
        else:
            name, brief = str(item or "").strip(), None
        if not name:
            continue
        out.append(PlanFramework(name=name, brief=brief))
        if len(out) >= _FRAMEWORKS_PER_STEP:
            break
    return out


def _intervention_meta(db: Session, ids: Sequence[int]) -> dict[int, dict]:
    """Focus + frameworks per intervention, in one query.

    Two sentinels mean "no library row stands behind this line" and are dropped
    before the query rather than looked up and missed: `None`, written by the
    action-plan balancer for lines it authored to fill the other half of the
    3+3, and `0`, written by the LLM recommendation fallback for a root cause
    the curated library does not cover. Both are deliberate markers that the
    content was generated, not reviewed -- so there is no method to attach, and
    the card says so instead of borrowing one from a neighbouring step.
    """
    wanted = sorted({i for i in ids if i})
    if not wanted:
        return {}
    rows = db.execute(
        select(
            Intervention.intervention_id,
            Intervention.capability_domain,
            Intervention.recommended_frameworks,
        ).where(Intervention.intervention_id.in_(wanted))
    ).all()
    return {
        row.intervention_id: {
            "focus": (row.capability_domain or None),
            "frameworks": _frameworks(row.recommended_frameworks),
        }
        for row in rows
    }


def build_action_plan(db: Session, report) -> list[PlanStep]:
    """One entry per next-step line the founder was shown, carrying its method.

    One line per entry, not one intervention per entry: the 3+3 cap can take
    all three of its lines from a single intervention, so an
    intervention-per-card view would collapse three visible steps into one card
    and leave the other two unexplained.
    """
    sides = (
        ("confirm", capped_action_lines(action_items(report.confirm_actions))),
        ("solve", capped_action_lines(action_items(report.solve_actions))),
    )
    meta = _intervention_meta(
        db, [g["intervention_id"] for _kind, groups in sides for g in groups]
    )

    steps: list[PlanStep] = []
    for kind, groups in sides:
        for group in groups:
            info = meta.get(group["intervention_id"]) or {}
            for line in group["next_actions"]:
                text = str(line).strip()
                if not text:
                    continue
                steps.append(PlanStep(
                    step=text,
                    type=kind,
                    priority=group["priority"],
                    focus=info.get("focus"),
                    frameworks=info.get("frameworks") or [],
                ))
    return steps
