"""Reports API response models. The owner view carries facts; the shared view is a
strict subset -- prose only, no facts, no IDs, no reasoning internals."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SectionOut(BaseModel):
    key: str
    heading: str
    prose: str
    facts: dict = {}


class ReportView(BaseModel):
    """Owner view -- full report."""

    report_id: int
    variant: str
    tone_persona: str | None = None
    generated_at: datetime | None = None
    exposes_numeric_scores: bool = False
    sections: list[SectionOut]
    unpopulated_sections: list[str] = []
    narrator_provenance: dict = {}


class SectionSlice(BaseModel):
    """A single-section endpoint (founder-dna / business-dna / recommendations)."""

    report_id: int
    section: SectionOut | None


class InsightsView(BaseModel):
    report_id: int
    variant: str
    sections: list[SectionOut]


class PlanFramework(BaseModel):
    """One way to carry out a step. `brief` is a one-line explanation, None
    only when there is none to give.

    `source` says where it came from and the page labels it: "library" is a
    reviewed method off the intervention row, "ally" is generated for a step
    the library has no method for. A founder deciding how much weight to put on
    a suggestion needs to know which they are reading, and the two are
    deliberately not made to look alike.
    """

    name: str
    brief: str | None = None
    source: str = "library"


class PlanStep(BaseModel):
    """One of the founder's next steps, and the one thing to do about it.

    `step` is verbatim the line the Next-steps page shows -- the two views are
    meant to line up item for item, so this is the join key as far as the UI is
    concerned, not a paraphrase of it.

    `method` is chosen for THIS step. The library attaches its methods to the
    whole intervention, which may cover three steps, so "which one fits this
    step" is a judgement the curation never made and the model makes per step.
    None when there is no method yet -- the group's `frameworks` are shown
    instead, which is a list for the whole job rather than nothing.
    """

    step: str
    method: PlanFramework | None = None


class PlanGroup(BaseModel):
    """The steps that came from ONE intervention, and the method behind them.

    Grouped rather than one entry per step, because an intervention carries
    several next-steps and ONE set of methods. Flat, the page repeated the same
    two method cards and the same two tags under all three steps -- seen live
    on 2026-10-13, where all three of a founder's steps came from a single
    intervention and the page read as if Ally had one thing to say three times.

    The grouping is also true: those steps are one piece of work split into
    parts, and showing them together says so.
    """

    steps: list[PlanStep]
    type: str                      # "confirm" (isolate it) | "solve" (change it)
    priority: int | None = None
    focus: str | None = None       # the intervention's capability_domain
    #: The intervention's reviewed methods, for the whole job. A FALLBACK: the
    #: page shows these only while the per-step methods do not exist yet, which
    #: is the first view of a report and any view where the model declined.
    frameworks: list[PlanFramework] = []


class ActionPlanView(BaseModel):
    report_id: int
    groups: list[PlanGroup]


class SharedSection(BaseModel):
    heading: str
    prose: str


class SharedReportView(BaseModel):
    """Public, token-scoped. Strictly less than the owner view: prose + headings
    only. No facts, no scores internals, no intervention IDs, no reasoning."""

    variant: str
    sections: list[SharedSection]


class ShareCreated(BaseModel):
    share_token: str
    share_url: str
    expires_at: datetime


class ShareOut(BaseModel):
    """One live share link, as its owner sees it.

    Carries access_count and last_accessed_at because the founder deciding
    whether to revoke a link needs to know whether it has been opened -- and by
    how many people -- not merely that it exists.
    """

    model_config = ConfigDict(from_attributes=True)

    share_token: str
    share_url: str
    expires_at: datetime
    created_at: datetime | None = None
    access_count: int = 0
    last_accessed_at: datetime | None = None


class ReportStatus(BaseModel):
    """Whether the founder's report exists, and whether their plan opens it.

    Deliberately carries no report CONTENT -- no title, summary or section
    text. It is served to founders who have not paid, so everything here is
    either a yes/no or a count. The counts are what the paywall uses to say
    "your report is ready, with 3 root causes and 6 actions" without giving
    away what they are.
    """

    ready: bool
    unlocked: bool
    report_id: int | None = None
    generated_at: datetime | None = None
    root_cause_count: int = 0
    action_count: int = 0
