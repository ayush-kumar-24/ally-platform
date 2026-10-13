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
  * Nothing is passed off as reviewed that is not. A curated method is marked
    `source="library"`; a generated one is marked `source="ally"` and the page
    labels it. A step with neither comes back empty and the page says so,
    rather than being padded.

THE GENERATED HALF. 417 interventions do not cover every business, and a step
can arrive with no method at all -- an intervention whose
`recommended_frameworks` is empty, a line the action-plan balancer wrote, or
one from the LLM recommendation fallback. `ensure_action_methods` fills those
from a model (engines/action_method_llm.py) and caches the result on
`founder_reports.action_methods`, keyed by the step text. A curated method is
never sent to the model and never displaced by one: the gap is established
first, and only the gap is asked about.

The fill runs OFF THE REQUEST PATH -- `build_action_plan` only ever reads the
cache. Doing it inline is what cost the Founder DNA page 10 seconds a view
(see reports/dna_summaries.py), and the first view here renders the curated
methods and the honest empty line, which is the page as it was before any of
this. A decline is recorded as an empty list so a step the model cannot help
with is asked about once, not on every view forever.

Read-time, by intervention_id: the plan is assembled from the interventions
table on every request rather than frozen into the report at generation, so
reports that already exist get it without being regenerated.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from sqlalchemy.orm.attributes import flag_modified

from app.api.v1.reasoning.engines.action_method_llm import methods_for_steps, plain_briefs
from app.api.v1.reports.generator import capped_action_lines
from app.api.v1.reports.payload import action_items
from app.api.v1.reports.schemas import PlanFramework, PlanGroup, PlanStep
from app.core.config import settings
from app.core.logger import logger
from app.models import Intervention
from app.services.llm.router import LLMTask
from app.services.llm.tasks import provider_for_task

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
        out.append(PlanFramework(name=name, brief=brief, source="library"))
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


def build_action_plan(db: Session, report) -> list[PlanGroup]:
    """One group per intervention: its steps, and the one method set behind them.

    Grouped, not one entry per step. An intervention carries several
    next-steps and a SINGLE set of recommended frameworks, so a flat
    step-per-card view printed the same two methods and the same two tags
    under every step -- which is what a founder saw on 2026-10-13 when all
    three of their steps came from one intervention.

    Steps keep their order inside the group, and the groups keep the engine's
    order, so the page can number them 1..N straight through and land on
    exactly the lines the Next-steps page shows.
    """
    sides = (
        ("confirm", capped_action_lines(action_items(report.confirm_actions))),
        ("solve", capped_action_lines(action_items(report.solve_actions))),
    )
    meta = _intervention_meta(
        db, [g["intervention_id"] for _kind, groups in sides for g in groups]
    )

    generated = _cached_methods(report)
    plain = _cached_briefs(report)

    out: list[PlanGroup] = []
    for kind, groups in sides:
        for group in groups:
            info = meta.get(group["intervention_id"]) or {}
            lines = [text for text in
                     (str(line).strip() for line in group["next_actions"]) if text]
            if not lines:
                continue
            # One method per step, chosen for that step. The library attaches
            # its methods to the whole intervention, which here covers every
            # line in this group -- so showing the same list under each is the
            # only thing a per-step view could do without this.
            steps = [PlanStep(step=text, method=generated.get(text)) for text in lines]
            out.append(PlanGroup(
                steps=steps,
                type=kind,
                priority=group["priority"],
                focus=info.get("focus"),
                # The whole job's reviewed methods. Shown only while no step
                # has its own yet -- a list for the job beats nothing, and it
                # is what the page showed before per-step methods existed.
                frameworks=_in_plain_english(info.get("frameworks") or [], plain),
            ))
    return out


def _in_plain_english(frameworks: Sequence[PlanFramework],
                      plain: Mapping[str, str]) -> list[PlanFramework]:
    """Swap each curated brief for its plain-English rewrite, where one exists.

    The NAME never changes -- "The Mom Test" is what a founder googles, and
    renaming it would cut them off from everything written about it. Only the
    one-line explanation is rewritten, and only when a rewrite is cached; a
    name with no rewrite keeps the curated wording rather than losing its
    explanation.

    Generated methods are skipped: they were written in plain language to
    begin with, and re-translating them would be a model paraphrasing itself.
    """
    out: list[PlanFramework] = []
    for f in frameworks:
        simple = plain.get(f.name) if f.source == "library" else None
        out.append(f.model_copy(update={"brief": simple}) if simple else f)
    return out


def _cached_methods(report) -> dict[str, PlanFramework]:
    """Generated methods stored on this report, keyed by the step they explain.

    Keyed by TEXT rather than by position: the 3+3 cap and the ordering can
    both change shape when a report is regenerated, and a method attached to
    "step 4" would then be explaining a different step. The text is the thing
    that is actually stable, and a step whose wording changes correctly loses
    its cached method rather than inheriting one written for something else.
    """
    stored = getattr(report, "action_methods", None)
    if not isinstance(stored, dict):
        return {}
    out: dict[str, PlanFramework] = {}
    for step, method in stored.items():
        if str(step).startswith("_"):
            continue                      # reserved keys, e.g. _briefs
        # A list is accepted for reports written before this held one method
        # per step; its first entry is what that step would have shown anyway.
        if isinstance(method, list):
            method = method[0] if method else None
        if not isinstance(method, Mapping):
            continue
        name = str(method.get("name") or "").strip()
        if not name:
            continue
        brief = str(method.get("brief") or "").strip() or None
        source = "library" if method.get("source") == "library" else "ally"
        out[str(step)] = PlanFramework(name=name, brief=brief, source=source)
    return out


#: Where the plain-English briefs live inside `action_methods`.
#:
#: An underscore-prefixed key beside the step entries, rather than a second
#: column or a nested shape. `_cached_methods` skips it for free -- it only
#: accepts values that are lists, and this one is a dict -- so reports written
#: before this existed keep working with no migration and no version flag.
#: Same convention as `founder_dna["_summaries"]`, for the same reason.
_BRIEFS_KEY = "_briefs"


def _cached_briefs(report) -> dict[str, str]:
    """Plain-English rewrites stored on this report, keyed by method name."""
    stored = getattr(report, "action_methods", None)
    if not isinstance(stored, dict):
        return {}
    briefs = stored.get(_BRIEFS_KEY)
    if not isinstance(briefs, Mapping):
        return {}
    return {str(name): str(text).strip()
            for name, text in briefs.items()
            if str(name).strip() and str(text).strip()}


def pending_briefs(report, groups: Sequence[PlanGroup]) -> dict[str, str]:
    """Curated briefs with no rewrite attempt on record -- what a fill sends.

    Only `source == "library"` entries: a generated method was already written
    in plain language, and asking the model to simplify its own prose is both
    pointless and a way to lose meaning on a second pass.

    "No attempt on record" is what stops this running forever. A brief the
    model declines is stored as an empty string, which `_cached_briefs` drops,
    so without checking the raw key a declined one would look identical to a
    never-tried one and be re-sent on every view.
    """
    if not settings.ACTION_PLAN_METHODS_LLM:
        return {}
    stored = getattr(report, "action_methods", None)
    stored = stored if isinstance(stored, dict) else {}
    attempted = stored.get(_BRIEFS_KEY)
    attempted = attempted if isinstance(attempted, Mapping) else {}
    return {
        f.name: f.brief
        for g in groups for f in g.frameworks
        if f.source == "library" and f.brief and f.name not in attempted
    }


def pending_steps(report, groups: Sequence[PlanGroup]) -> list[dict]:
    """Steps with no method of their own yet -- exactly what a fill sends.

    Public so the endpoint can decide whether there is any work AT ALL before
    scheduling a background task that would open a session only to find none.

    EVERY step without one, not only the steps whose intervention has nothing.
    That is the change: a reviewed method list belongs to the intervention, so
    on a job of three steps the library has no opinion about which of its
    methods fits which step. Picking one per step is the judgement the curation
    never made, and the reviewed names are handed over as `options` so the
    answer is a choice among them wherever one fits.

    "No attempt on record" is what stops this running forever: a step the model
    declines is stored as an empty dict, which `_cached_methods` drops, so
    without checking the raw key a declined step would look identical to a
    never-tried one and be re-sent on every view.
    """
    if not settings.ACTION_PLAN_METHODS_LLM:
        return []
    attempted = getattr(report, "action_methods", None)
    attempted = attempted if isinstance(attempted, dict) else {}
    out: list[dict] = []
    for group in groups:
        options = [{"name": f.name, "brief": f.brief} for f in group.frameworks]
        for step in group.steps:
            if step.method is not None or step.step in attempted:
                continue
            out.append({"step": step.step, "type": group.type,
                        "focus": group.focus, "options": options})
    return out


def has_pending_work(report, groups: Sequence[PlanGroup]) -> bool:
    """Whether a background fill has anything to do for this report at all."""
    return bool(pending_steps(report, groups) or pending_briefs(report, groups))


def ensure_action_methods(db: Session, report) -> None:
    """Fill in what this report is missing: methods, and plain-English briefs.

    Never raises.

    Off the request path -- see the module docstring. One call for the whole
    plan, and one plan per report: six steps cost one call, and a founder who
    opens the page fifty times pays for it once.

    A GET THAT WRITES is unusual enough to say out loud: this writes a cache,
    not founder data. Nothing the founder said changes, the answer to the
    request is the same with or without it, and a failure to store is swallowed
    -- the page renders the curated methods and the honest empty line.
    """
    groups = build_action_plan(db, report)
    missing = pending_steps(report, groups)
    briefs = pending_briefs(report, groups)
    if not missing and not briefs:
        return

    stored = getattr(report, "action_methods", None)
    stored = dict(stored) if isinstance(stored, dict) else {}
    changed = False

    try:
        provider = provider_for_task(
            db, LLMTask.ACTION_PLAN_METHOD, founder_id=report.founder_id,
        )
    except Exception as exc:  # noqa: BLE001 -- a cache fill, never a page
        logger.warning("action-plan methods unavailable: %s", exc)
        return

    if missing:
        try:
            produced = methods_for_steps(provider, missing)
        except Exception as exc:  # noqa: BLE001
            logger.warning("action-plan method fill failed: %s", exc)
            produced = {}
        # An empty result means two different things and they must not be
        # confused. A failed CALL returns {} and deserves a retry on the next
        # view; a successful call that produced nothing usable ALSO returns {},
        # and retrying that forever is the bug this rule exists to prevent.
        # There is no way to tell them apart from here, so nothing-at-all is
        # treated as the failure, while a partial result records the declines.
        if produced:
            for i, step in enumerate(missing):
                stored[step["step"]] = produced.get(i, {})
            changed = True

    if briefs:
        try:
            rewritten = plain_briefs(provider, briefs)
        except Exception as exc:  # noqa: BLE001
            logger.warning("plain-language brief fill failed: %s", exc)
            rewritten = {}
        # Same rule, same reason. A name the model passed on is recorded as an
        # empty string so it is asked once; a call that produced nothing at all
        # records nothing and stays retryable.
        if rewritten:
            existing = stored.get(_BRIEFS_KEY)
            existing = dict(existing) if isinstance(existing, Mapping) else {}
            for name in briefs:
                existing[name] = rewritten.get(name, "")
            stored[_BRIEFS_KEY] = existing
            changed = True

    if not changed:
        return

    report.action_methods = stored
    flag_modified(report, "action_methods")
    try:
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("could not store action-plan methods: %s", exc)
