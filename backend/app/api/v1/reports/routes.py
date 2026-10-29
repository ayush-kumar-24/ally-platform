"""Reports APIs.

Ownership is enforced on every founder-scoped endpoint: a missing report is 404,
another founder's report is 403. The shared endpoint is PUBLIC and returns a
strict subset (headings + prose only) -- no facts, IDs, scores internals or
reasoning. internal_intelligence_reports is never reachable from here.
"""

from __future__ import annotations

import secrets

from fastapi import (APIRouter, BackgroundTasks, Depends, HTTPException, Request,
                     Response, status)
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.api.deps import get_founder_record
from dataclasses import replace

from app.api.v1.entitlement_gates import require_recommendations, require_reports
from app.core.container import container
from app.plans.catalog import Feature
from app.api.v1.reports.action_plan import (
    build_action_plan, ensure_action_methods, has_pending_work,
)
from app.api.v1.reports.document import build_report_document
from app.api.v1.reports.dna_summaries import (
    current_reads, current_summaries, ensure_dna_reads, ensure_dna_summaries,
    pending_dimensions, pending_reads,
)
from app.api.v1.reports.generator import ReportNarrative, ReportNarrativeGenerator
from app.api.v1.reports.payload import build_report_payload
from app.api.v1.reports.pdf_delivery import (
    mark_pdf_requested,
    render_and_store,
    stored_pdf,
)
from app.api.v1.reports.repository import reports_repository
from app.core.config import settings
from app.api.v1.reports.schemas import (
    ActionPlanView, InsightsView, ReportStatus, ReportView, SectionOut, SectionSlice,
    ShareCreated, ShareOut, SharedReportView, SharedSection,
)
from app.core.logger import logger
from app.db.session import (
    SessionLocal,
    get_db,
    set_founder_rls_context,
)
from app.models import Founder, FounderReport
from app.repositories import intelligence_repository


#: The public answer for every share failure, whatever the real cause.
_SHARE_UNAVAILABLE = "This shared report is not available."


def _resolve_share_or_404(db: Session, token: str, *, route: str):
    """Resolve a share token, or raise the one public 404 both share routes use.

    The visitor-facing answer is deliberately identical for an unknown token, a
    revoked or expired share, and a share whose report has been deactivated --
    otherwise the endpoint tells a stranger which tokens exist.

    That is right for the response and useless for us. A founder reporting "my
    share link says it is not available" could mean any of three different
    faults, and from the outside they are indistinguishable, so the first step
    of every investigation is a guess. The reason is logged here instead: same
    404 to the visitor, a named cause in our logs. The token itself is never
    logged -- it is the credential.
    """
    # THE SHARE ROUTES HAVE NO FOUNDER IDENTITY, BY DESIGN: a share link is
    # opened by an investor, a co-founder, a stranger -- nobody signed in. Under
    # row-level security (`founder_id = get_founder_id() OR app.current_admin`)
    # such a request sees no rows at all, so these routes used to switch on the
    # ADMIN context: every founder's rows, guarded only by the code that ran
    # after it never widening.
    #
    # D-102: the token is resolved by public.resolve_report_share (SECURITY
    # DEFINER, migration f3c8a5d2e714), which returns the share and its OWNER's
    # identity for an active, unexpired token and nothing otherwise. This
    # request then runs as that founder -- it can read the one founder whose
    # link was opened, and no one else. The token is still the credential and
    # is still never logged.
    share = reports_repository.get_active_share(db, token)
    if share is None:
        # Covers all three of unknown / revoked / expired: get_active_share
        # returns None for each, and looking further to tell them apart would
        # mean a second query on every probe.
        logger.warning("share_link_rejected", extra={
            "reason": "token_unknown_revoked_or_expired", "route": route,
            "token_len": len(token),
        })
        raise HTTPException(status.HTTP_404_NOT_FOUND, _SHARE_UNAVAILABLE)

    report = db.get(FounderReport, share.report_id)
    if report is None or not report.is_active:
        # A live share pointing at a report that has gone. The founder sees the
        # same sentence as a bad token, but this one is our fault, not theirs.
        logger.warning("share_link_rejected", extra={
            "reason": "report_missing" if report is None else "report_inactive",
            "route": route, "share_id": share.share_id, "report_id": share.report_id,
        })
        raise HTTPException(status.HTTP_404_NOT_FOUND, _SHARE_UNAVAILABLE)

    return share, report

# Gated on Feature.REPORTS at the router, so an endpoint added later is
# protected by default rather than by its author remembering -- the same
# reasoning as require_vision. The two share-token endpoints CANNOT live here:
# they are read by whoever the founder sent a link to, who has no founder row
# and no plan, so they sit on public_router below.
router = APIRouter(prefix="/reports", tags=["reports"],
                   dependencies=[Depends(require_reports)])

# PUBLIC. No auth, no entitlement -- a share token is the credential. Included
# BEFORE the gated router in api/v1/router.py so `/reports/shared/{token}`
# keeps the route precedence it has today.
public_router = APIRouter(prefix="/reports", tags=["reports"])


# FOUNDER, NOT GATED. The one report endpoint a founder without
# Feature.REPORTS may call: it says whether a report exists and whether their
# plan opens it, and nothing about what it says. Free runs the diagnosis at
# launch but cannot read the report, so the "building your report" screen and
# the paywall need an answer that is not a 403. Included BEFORE the gated
# router in api/v1/router.py, or `/reports/{report_id}` would claim "status".
status_router = APIRouter(prefix="/reports", tags=["reports"])


@status_router.get("/status", response_model=ReportStatus)
def report_status(founder: Founder = Depends(get_founder_record),
                  db: Session = Depends(get_db)) -> ReportStatus:
    """Readiness and lock state of the founder's current report."""
    unlocked = container.entitlement_service(db).has_feature(founder.plan_type, Feature.REPORTS)
    report = intelligence_repository.get_latest_active_report(db, founder.founder_id)
    if report is None:
        return ReportStatus(ready=False, unlocked=unlocked)
    return ReportStatus(
        ready=True,
        unlocked=unlocked,
        report_id=report.report_id,
        generated_at=report.generated_at,
        root_cause_count=len(report.top_root_cause_ids or []),
        action_count=len(report.confirm_actions or []) + len(report.solve_actions or []),
    )


# --- helpers ----------------------------------------------------------------
def _owned_report(db: Session, founder: Founder, report_id: int) -> FounderReport:
    report = db.get(FounderReport, report_id)
    # Missing and foreign answer identically (D-100): a 403 told the caller the
    # id exists and belongs to somebody else.
    if report is None or report.founder_id != founder.founder_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found.")
    return report


def _report_narrator(db: Session, founder_id: int | None = None):
    """LLM section narrator when REPORT_NARRATIVE_LLM is on and a provider is
    available; otherwise None (the generator defaults to the template). Each
    section still degrades to the template + records it, so quality is never
    silently variable. Provider-build failure (no key/routing) => template.

    `founder_id` is passed on to the telemetry so the seven calls a narrative
    costs are logged against the founder whose report it is. Left optional
    because provider_for_task can also resolve it from the session's founder
    context -- but stating it is cheaper than depending on who happens to own
    the session, which is how a report rebuilt by a server-side job came to be
    logged against nobody.
    """
    from app.core.config import settings
    if not settings.REPORT_NARRATIVE_LLM:
        return None
    try:
        from app.api.v1.reports.narrator import LLMSectionNarrator
        from app.services.llm import LLMTask, provider_for_task
        from app.services.llm.text import make_sync_text
        provider = provider_for_task(db, LLMTask.REPORT_NARRATIVE,
                                     founder_id=founder_id)
        # Two budgets, because two different jobs. 400 is right for one
        # section of prose. The Founder-DNA summariser returns a JSON object
        # covering every dimension the founder answered -- a dozen or more --
        # and at 400 tokens that reply was being cut off mid-object every
        # time, so the parse failed and every card fell back to the founder's
        # raw answer trimmed to its first sentence ("Core Motivation: The
        # bridge."). It is one call per report, so the larger cap costs a
        # fraction of a pipeline that already runs for ~200s.
        return LLMSectionNarrator(
            make_sync_text(provider, max_tokens=400),
            long_llm=make_sync_text(provider, max_tokens=2000),
        )
    except Exception:  # no key / no routing -> template (recorded as 'template')
        from app.core.logger import logger
        logger.warning("report narrative LLM unavailable; using template narrator")
        return None


def _build_narrative(db: Session, report: FounderReport):
    """The report's narrative, generated once and cached forever after.

    A report's underlying facts are fixed at generation time -- nothing
    about session 54's answers changes because someone opened the report
    page twice. Every caller of this function used to trigger a fresh
    narrator run regardless, which with REPORT_NARRATIVE_LLM on meant the
    full LLM section narrator (7 sequential provider calls, ~27s
    live-measured) re-ran on every page view, DNA-tab switch, and PDF
    export of a report nobody had changed. Lazily cached on
    narrative_snapshot instead: first read generates and persists it,
    every read after that is a plain column fetch.

    Admin-triggered regeneration (panel_service.regenerate_report) clears
    narrative_snapshot on the new report row it creates, so a founder whose
    report is intentionally rebuilt still gets a fresh narrative once, not
    forever -- this cache is per report_id, not per founder.
    """
    if report.narrative_snapshot is not None:
        return ReportNarrative.from_dict(report.report_id, report.narrative_snapshot)

    payload = build_report_payload(db, report)
    framing = reports_repository.session_state_framing(db, report.session_state_at_generation)
    distress = None
    if report.distress_acknowledged_first or report.session_state_at_generation == "high_distress":
        distress = reports_repository.distress_protocol_text(db)
    narrative = ReportNarrativeGenerator(
        narrator=_report_narrator(db, report.founder_id)
    ).generate(
        payload, session_framing=framing, distress_protocol=distress,
    )

    report.narrative_snapshot = narrative.as_dict()
    db.commit()

    return narrative


#: Sections carrying Ally's recommendations rather than the founder's own
#: findings. The diagnosis, the report and the founder's next three priorities
#: are on every tier; being TOLD WHAT TO DO about them is Feature.RECOMMENDATIONS.
_RECOMMENDATION_SECTIONS = frozenset({"priority_actions"})


def _visible_to(narrative, founder: Founder, db: Session):
    """The narrative minus any section this founder's plan does not include.

    Applied at every founder-facing door rather than only the endpoint named
    after the feature. `/reports/{id}` returns every section inline and
    `/reports/{id}/document` renders them into the HTML the PDF is made of, so
    gating only `/reports/{id}/recommendations` would leave the same prose
    readable through two other routes -- the exact "other door" failure
    require_reports' own docstring describes.

    Withheld at READ, not at generation. The reasoning pipeline still writes
    recommendations into the report, so an upgrade reveals what was always
    there instead of requiring the report to be rebuilt -- and a founder who
    upgrades, reads, then lapses does not see the section vanish from a report
    they were shown. Generation cost is unchanged by design: this is an
    entitlement boundary, not a cost control.
    """
    if container.entitlement_service(db).has_feature(
            founder.plan_type, Feature.RECOMMENDATIONS):
        return narrative
    return replace(
        narrative,
        sections=tuple(s for s in narrative.sections
                       if s.key not in _RECOMMENDATION_SECTIONS),
        unpopulated_sections=tuple(
            dict.fromkeys((*narrative.unpopulated_sections,
                           *_RECOMMENDATION_SECTIONS))),
    )


def _section(narrative, key: str) -> SectionOut | None:
    for s in narrative.sections:
        if s.key == key:
            return SectionOut(key=s.key, heading=s.heading, prose=s.prose, facts=s.facts)
    return None


def share_url_for(token: str, request: Request) -> str:
    """The public URL for a share token. It must resolve, above all else.

    THIS USED TO BUILD `<PUBLIC_APP_URL>/r/<token>` AND THAT BROKE EVERY SHARE
    LINK -- not because the path was wrong, but because PUBLIC_APP_URL points at
    the MARKETING SITE (goxlally.ai) rather than the app (app.goxlally.ai).

    `/r/:token` is a rewrite declared in frontend/vercel.json, and it works --
    verified against production: app.goxlally.ai/r/<anything> returns this API's
    own "This shared report is not available." So the rewrite was never the
    problem. The host was. Links went to goxlally.ai/r/<token>, which redirects
    to www and lands on the marketing site's 404 page, and the founder sees a
    dead link for a feature whose entire job is handing someone a working URL.

    PUBLIC_APP_URL is deliberately NOT consulted here any more. It has its own
    job -- bouncing a founder back to /app/plan after the calendar OAuth dance --
    and quietly borrowing it for a second purpose is how one wrong value broke
    two unrelated features at once. (It broke that one too: the calendar callback
    returns founders to goxlally.ai/app/plan, which also 404s.)

    THE DEFAULT IS THE DIRECT API URL, which needs no rewrite, no second domain
    and no configuration. Longer than /r/<token>, and it resolves wherever this
    service is reachable.

    SET SHARE_LINK_BASE_URL=https://app.goxlally.ai IN PRODUCTION to get the
    pretty path back, since that rewrite genuinely exists there. It is opt-in
    rather than inferred because the failure mode is silent: a base URL whose
    rewrite is missing produces links that look perfect and 404, and nothing in
    this codebase can detect that.

    The path is reversed out of the route table rather than written as a literal,
    so it follows the router if this module is ever remounted under a different
    prefix. A hardcoded "/api/v1/..." would keep looking correct while pointing
    at nothing.
    """
    path = request.app.url_path_for("shared_report_page", token=token)

    pretty = (settings.SHARE_LINK_BASE_URL or "").strip().rstrip("/")
    if pretty:
        return f"{pretty}/r/{token}"

    base = (settings.PUBLIC_API_URL or "").strip().rstrip("/")
    if base:
        return f"{base}{path}"
    # Last resort: the origin this very request arrived on. Correct whenever the
    # API is reached directly, and wrong only behind a proxy that rewrites Host
    # without forwarding it -- which is exactly what PUBLIC_API_URL is for.
    return f"{str(request.base_url).rstrip('/')}{path}"


# --- public share-token endpoints -------------------------------------------
# Mislabelled "founder-scoped" until the entitlement gate went in: both of these
# take a token and no founder, which is exactly why they must stay ungated.
@public_router.get("/shared/{token}", response_model=SharedReportView)
def shared_report(token: str, db: Session = Depends(get_db)) -> SharedReportView:
    """PUBLIC. Strict subset: headings + prose only."""
    _share, report = _resolve_share_or_404(db, token, route="json")
    narrative = _build_narrative(db, report)
    return SharedReportView(
        variant=narrative.variant.value,
        sections=[SharedSection(heading=s.heading, prose=s.prose)
                  for s in narrative.sections if s.prose],
    )


@public_router.get("/shared/{token}/view", response_class=HTMLResponse)
def shared_report_page(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    """PUBLIC. The shared report as a readable page.

    The share link used to point at the JSON endpoint above, so whoever a founder
    sent it to opened a wall of JSON. This renders the same document the founder
    sees, through the same builder.

    It is the FULL report, by product decision (2026-08-21): a link that shows a
    stripped-down version is not the thing the founder thought they were sharing.
    That means a visitor sees the wellbeing note and the founder's own answers,
    so two guards matter here and are not optional:

      * `noindex, nofollow` -- an unlisted link is not a secret one, and a search
        engine that crawls it would make a founder's psychological state a public
        search result. This is the difference between "anyone I send it to" and
        "anyone at all".
      * No Download or Share controls (`with_actions=False`): both call endpoints
        that require the founder's own session, so to a visitor they are buttons
        that can only fail.

    Access control, expiry and the access counter all live in get_active_share.
    An expired, revoked or unknown token is a 404 -- deliberately the same answer
    for all three, so the endpoint cannot be used to probe which tokens exist.
    """
    _share, report = _resolve_share_or_404(db, token, route="view")

    founder = db.get(Founder, report.founder_id)
    return HTMLResponse(
        build_report_document(
            _build_narrative(db, report),
            report.insights,
            founder_name=getattr(founder, "full_name", None),
            generated_at=report.generated_at,
            with_actions=False,
        ),
        headers={
            "X-Robots-Tag": "noindex, nofollow, noarchive",
            # Shares are revocable and expire; a cached copy in a CDN would
            # outlive the revocation the founder just performed.
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/{report_id}", response_model=ReportView)
def full_report(
    report_id: int,
    founder: Founder = Depends(get_founder_record),
    db: Session = Depends(get_db),
) -> ReportView:
    report = _owned_report(db, founder, report_id)
    n = _visible_to(_build_narrative(db, report), founder, db)
    return ReportView(
        report_id=report.report_id, variant=n.variant.value,
        tone_persona=n.tone_persona, generated_at=report.generated_at,
        exposes_numeric_scores=n.exposes_numeric_scores,
        sections=[SectionOut(key=s.key, heading=s.heading, prose=s.prose, facts=s.facts)
                  for s in n.sections],
        unpopulated_sections=list(n.unpopulated_sections),
        narrator_provenance=n.narrator_provenance,
    )


def _background_report(db: Session, report_id: int, founder_uuid) -> FounderReport | None:
    """The report, read from a background session that can actually see it.

    THE RLS CONTEXT IS THE POINT. Production connects as `ally_app`, for which
    row-level security is on, and `founder_reports` is one of the tables
    migration d91c6e4b72aa covers. A session with no founder context set sees
    ZERO ROWS on it -- not an error, just nothing -- so `db.get(FounderReport,
    id)` in a fresh background session returns None and the whole fill does
    nothing, silently, forever.

    Invisible in dev and CI, which connect as `postgres` and bypass RLS
    entirely: every test passes and the feature never runs in production. That
    is exactly what happened to the action-plan methods and the Founder DNA
    previews -- both landed, both looked correct, and neither had ever
    generated anything live.

    The founder's own context rather than admin: the request that scheduled
    this had a founder and already proved they own this report, so binding
    their identity is the least-privilege way to say so.
    """
    if founder_uuid is None:
        return None
    set_founder_rls_context(db, str(founder_uuid))
    return db.get(FounderReport, report_id)


def _fill_dna_summaries(report_id: int, founder_uuid) -> None:
    """Generate this report's card previews, after its response has been sent.

    Its own session: the request's is closed by the time a background task runs.
    Never raises -- ensure_dna_summaries swallows everything already, and a
    failure here must not reach the founder, who has their page.
    """
    db = SessionLocal()
    try:
        report = _background_report(db, report_id, founder_uuid)
        if report is not None:
            # Reads FIRST: the card leads with the read and the summary is the
            # evidence under it, and a dimension with no read has no card at
            # all -- so summarising one before knowing that is work for a card
            # that will not exist.
            ensure_dna_reads(db, report)
            ensure_dna_summaries(db, report)
    except Exception as exc:  # noqa: BLE001 -- a cache fill, off the request
        # Class name only: the exception text can carry report content.
        logger.warning("founder DNA summary task failed for report %s: %s", report_id,
                       type(exc).__name__)
    finally:
        db.close()


@router.get("/{report_id}/founder-dna", response_model=SectionSlice)
def founder_dna(report_id: int, background: BackgroundTasks,
                      founder: Founder = Depends(get_founder_record),
                      db: Session = Depends(get_db)) -> SectionSlice:
    """The Founder DNA section, with whatever card previews exist right now.

    THE PREVIEWS ARE NOT GENERATED HERE. They were, and it cost 7.7s and 10.1s
    on two calls in a single live page load, against 399ms for the Business DNA
    section beside it -- a synchronous LLM call on a 25-second timeout, sitting
    in front of the response.

    Worse, most of those calls could not affect the page even in principle. The
    narrative is cached on narrative_snapshot the first time a report is opened
    and the previews are baked into it, so once that snapshot exists a preview
    written now reaches nothing. Reading them back from the report at response
    time removes that trap: the cache fills after the response, and the next
    view picks it up without the snapshot having to be rebuilt.

    First view shows the founder's own answers. That is the fallback
    dna_summaries.py already documents for a dimension it cannot summarise, and
    it is a plainer page, never a broken one.
    """
    report = _owned_report(db, founder, report_id)
    n = _build_narrative(db, report)
    section = _section(n, "founder_dna")
    if section is not None:
        summaries = current_summaries(report)
        reads = current_reads(report)
        facts = dict(section.facts or {})
        # Same response-time read-back as the summaries, for the same reason:
        # the narrative is cached on first open with these baked in, so a read
        # written afterwards would never reach the page.
        if reads:
            facts["_reads"] = reads
        else:
            facts.pop("_reads", None)
        # Absent rather than empty: the frontend renders the answers when there
        # is no `_summaries` key, and an empty dict is not the same as "none".
        if summaries:
            facts["_summaries"] = summaries
        else:
            facts.pop("_summaries", None)
        section = SectionOut(key=section.key, heading=section.heading,
                             prose=section.prose, facts=facts)
    if pending_dimensions(report) or pending_reads(report):
        background.add_task(_fill_dna_summaries, report.report_id, founder.user_id)
    return SectionSlice(report_id=report_id, section=section)


@router.get("/{report_id}/business-dna", response_model=SectionSlice)
def business_dna(report_id: int, founder: Founder = Depends(get_founder_record),
                       db: Session = Depends(get_db)) -> SectionSlice:
    n = _build_narrative(db, _owned_report(db, founder, report_id))
    return SectionSlice(report_id=report_id, section=_section(n, "business_dna"))


@router.get("/{report_id}/insights", response_model=InsightsView)
def insights(report_id: int, founder: Founder = Depends(get_founder_record),
                   db: Session = Depends(get_db)) -> InsightsView:
    n = _build_narrative(db, _owned_report(db, founder, report_id))
    return InsightsView(
        report_id=report_id, variant=n.variant.value,
        sections=[SectionOut(key=s.key, heading=s.heading, prose=s.prose, facts=s.facts)
                  for s in n.sections],
    )


@router.get("/{report_id}/recommendations", response_model=SectionSlice,
            dependencies=[Depends(require_recommendations)])
def recommendations(report_id: int, founder: Founder = Depends(get_founder_record),
                          db: Session = Depends(get_db)) -> SectionSlice:
    """Ally's recommendations. A 402 here is clearer than an empty section --
    this endpoint exists for nothing else, so withholding its only content
    would return a success that means failure."""
    n = _build_narrative(db, _owned_report(db, founder, report_id))
    return SectionSlice(report_id=report_id, section=_section(n, "priority_actions"))


def _fill_action_methods(report_id: int, founder_uuid) -> None:
    """Generate methods for this report's uncovered steps, after its response.

    Its own session: the request's is closed by the time a background task
    runs. Never raises -- ensure_action_methods swallows everything already,
    and a failure here must not reach the founder, who has their page.
    """
    db = SessionLocal()
    try:
        report = _background_report(db, report_id, founder_uuid)
        if report is not None:
            ensure_action_methods(db, report)
    except Exception as exc:  # noqa: BLE001 -- a cache fill, off the request
        logger.warning("action-plan method task failed for report %s: %s", report_id, exc)
    finally:
        db.close()


@router.get("/{report_id}/action-plan", response_model=ActionPlanView,
            dependencies=[Depends(require_recommendations)])
def action_plan(report_id: int, background: BackgroundTasks,
                founder: Founder = Depends(get_founder_record),
                db: Session = Depends(get_db)) -> ActionPlanView:
    """How to reach each of the founder's next steps.

    Same entitlement as `/recommendations` and for the same reason: the next
    steps themselves are the diagnosis talking, but being told the method to
    carry one out is Feature.RECOMMENDATIONS. Gating one and not the other
    would make this the other door into the same thing.

    Reads the report row directly rather than the narrative: the plan needs the
    stored action lists and the interventions behind them, and nothing the
    narrator produces.

    GENERATED METHODS ARE NOT WRITTEN HERE. Steps the intervention library has
    no method for are filled by a model AFTER this response, exactly as the
    Founder DNA previews are -- an LLM call on a 25-second timeout in front of
    a page is what cost /app/founder-dna ten seconds a view. First view shows
    the curated methods and, for the rest, the honest line saying there is
    none; the next view picks up what was generated.
    """
    report = _owned_report(db, founder, report_id)
    groups = build_action_plan(db, report)
    if has_pending_work(report, groups):
        background.add_task(_fill_action_methods, report.report_id, founder.user_id)
    return ActionPlanView(report_id=report_id, groups=groups)


@router.get("/{report_id}/document", response_class=HTMLResponse)
def report_document(
    report_id: int,
    founder: Founder = Depends(get_founder_record),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """The report as a rendered HTML document -- the same one the PDF is made of.

    The screen and the PDF are the same builder with one flag between them
    (app/api/v1/reports/document.py), so "the download looks like the page" is a
    property of the code rather than something two implementations have to keep
    agreeing on. The React page mounts this in an isolated frame; Gotenberg
    renders the print variant of the identical markup.

    Not cached at the HTTP layer: the narrative behind it already is
    (narrative_snapshot), so a repeat view is a column fetch plus string
    assembly, and a stale document is worse than a cheap one.
    """
    report = _owned_report(db, founder, report_id)
    narrative = _visible_to(_build_narrative(db, report), founder, db)
    return HTMLResponse(build_report_document(
        narrative,
        report.insights,
        founder_name=founder.full_name,
        generated_at=report.generated_at,
    ))


@router.post("/{report_id}/export")
def export_pdf(report_id: int, founder: Founder = Depends(get_founder_record),
                     db: Session = Depends(get_db)) -> Response:
    """The founder's report as a PDF -- or an honest "not yet", never a substitute.

    This used to fall back to a plain reportlab document whenever Gotenberg was
    unreachable. Both paths return 200 with a real application/pdf body, so a
    founder who downloaded during a blip got the wrong document and nothing ever
    tried again. A missing PDF is recoverable; a wrong one that looks fine is
    not, and it is the founder who carries the cost.

    Order: serve the stored copy, else render and keep it, else say so and put
    the request in the backfill sweep's queue.
    """
    report = _owned_report(db, founder, report_id)

    pdf = stored_pdf(report)
    if pdf is None:
        pdf = render_and_store(db, report, _build_narrative(db, report))

    if pdf is None:
        mark_pdf_requested(db, report)
        # 503 + Retry-After, not 500: nothing is broken about this founder's
        # report, the renderer is momentarily unavailable and the backfill sweep
        # is now holding their place. The message is written for the founder,
        # because this one is shown to them rather than logged.
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Your report PDF is still being prepared. It'll be ready in a few "
            "minutes — try the download again shortly. Nothing is lost; your "
            "report is on screen in the meantime.",
            headers={"Retry-After": "300"},
        )

    return Response(
        content=pdf, media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="clarity-report-{report_id}.pdf"',
            # Kept: it is now always "gotenberg", so anything else in a log means
            # this endpoint grew a second renderer again.
            "X-PDF-Renderer": "gotenberg",
        },
    )


@router.post("/{report_id}/share", response_model=ShareCreated, status_code=status.HTTP_201_CREATED)
def share_report(
    report_id: int, request: Request, response: Response,
    founder: Founder = Depends(get_founder_record),
    db: Session = Depends(get_db),
) -> ShareCreated:
    """The founder's link to this report, minting one only if none is live.

    This used to create a new token on every call, and the Share button calls it
    on every click -- so a founder who pressed it a dozen times had a dozen live
    thirty-day links to a document that opens with no sign-in, eleven of which
    they never sent anyone and could not tell apart from the one they did.
    Sharing twice is not a request to publish twice.

    Reusing the newest live share keeps the link stable, which is also what a
    founder means by "the link to my report": pressing Share again hands them
    the same URL they already sent, rather than quietly widening who can read
    them. Revoking still kills the link outright, and the next Share after a
    revocation or an expiry correctly mints a fresh one.

    The URL is rebuilt from the token rather than read off the row: share_url is
    a cached rendering of configuration (see share_url_for), so a row written
    before SHARE_LINK_BASE_URL was set would otherwise hand back the broken link
    that setting exists to fix.
    """
    _owned_report(db, founder, report_id)  # ownership before creating a public link

    live = reports_repository.list_active_shares(
        db, founder_id=founder.founder_id, report_id=report_id,
    )
    if live:
        existing = live[0]                      # newest first, per the repository
        # 200, not the route's declared 201: nothing was created, and a client
        # that trusts 201 to mean "a new link now exists" should not be told so.
        response.status_code = status.HTTP_200_OK
        return ShareCreated(
            share_token=existing.share_token,
            share_url=share_url_for(existing.share_token, request),
            expires_at=existing.expires_at,
        )

    token = secrets.token_urlsafe(24)
    share = reports_repository.create_share(
        db, founder_id=founder.founder_id, report_id=report_id, token=token,
        share_url=share_url_for(token, request),
    )
    return ShareCreated(
        share_token=share.share_token, share_url=share.share_url, expires_at=share.expires_at,
    )


@router.get("/{report_id}/shares", response_model=list[ShareOut])
def list_shares(
    report_id: int,
    founder: Founder = Depends(get_founder_record),
    db: Session = Depends(get_db),
) -> list[ShareOut]:
    """Every live link to this report.

    A founder cannot decide whether to revoke a link they cannot see. Shares
    were creatable and (as of the endpoint below) revocable, but never
    listable, so the only record of what had been shared was whatever the
    founder remembered sending.
    """
    _owned_report(db, founder, report_id)
    return [
        ShareOut.model_validate(s)
        for s in reports_repository.list_active_shares(
            db, founder_id=founder.founder_id, report_id=report_id,
        )
    ]


@router.delete("/{report_id}/share/{token}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_share(
    report_id: int, token: str,
    founder: Founder = Depends(get_founder_record),
    db: Session = Depends(get_db),
) -> Response:
    """Revoke a share link, immediately and permanently.

    Ownership is checked on the report AND on the share row (the repository
    scopes its update by founder_id), so a token belonging to someone else is a
    404 rather than a revocation. An unknown or already-revoked token is also a
    404 -- deliberately the same answer, so this cannot be used to probe which
    tokens exist, matching the shared endpoints' own rule.
    """
    _owned_report(db, founder, report_id)
    if not reports_repository.revoke_share(db, founder_id=founder.founder_id, token=token):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such share link.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
