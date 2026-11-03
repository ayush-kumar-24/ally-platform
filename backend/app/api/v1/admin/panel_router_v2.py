"""Admin Panel, second wave -- bulk credits, flags, broadcasts, metrics, timeline,
conversation viewer, report regeneration.

Kept in its own module so the original panel_router stays readable; both are mounted
under the same /admin prefix with distinct paths.

    POST   /admin/credits/bulk              cohort credit operation (Super Admin)
    GET    /admin/metrics                   dashboard cards
    GET    /admin/users/{id}/timeline       chronological history
    GET    /admin/users/{id}/conversations  list (Support may view)
    GET    /admin/conversations/{cid}       read-only transcript
    GET    /admin/founder-feedback          star ratings + written notes (Support may view)
    GET    /admin/founder-feedback/stats    counts + average rating

Named /founder-feedback, not /feedback: the Phase 12 admin router (app/api/v1/
admin/router.py) already owns GET /admin/feedback, registered earlier in
router.py, so a second /admin/feedback here would be silently shadowed and
never reached -- the exact same collision /admin/audit-log below was already
renamed to avoid. That older route also targets a different, never-built
"suggestion feedback" shape (FeedbackSummary has a suggestion_id, not
rating/outcome_text), not the real founder_feedback table this reads.
    POST   /admin/users/{id}/regenerate-report
    GET    /admin/flags                     list feature flags
    PUT    /admin/flags/{key}               set a global flag (Super Admin)
    PUT    /admin/flags/{key}/users/{id}    per-founder override (Super Admin)
    GET    /admin/broadcasts                list
    POST   /admin/broadcasts                publish (Super Admin)
    DELETE /admin/broadcasts/{id}           deactivate (Super Admin)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from pydantic import BaseModel, ConfigDict, Field

from app.admin.broadcasts import Audience, Severity
from app.admin.rbac import Capability, require
from app.admin.users_models import UserFilters, UserStatus
from app.api.v1.admin.panel_dependencies import (
    PanelAdmin,
    client_ip,
    get_panel_admin,
    get_panel_service,
)
from app.api.v1.admin.panel_schemas import ConfirmRequest
from app.core.container import container
from app.credits.models import CreditOperation
from app.core.logger import logger
from app.db.session import get_db
from app.middleware.error_handler import AppError
from app.services.llm.telemetry import PRICES_CHECKED_ON

router = APIRouter(prefix="/admin", tags=["admin-panel"])


class NotConfiguredError(AppError):
    def __init__(self, what: str):
        super().__init__(f"{what} is not configured in this environment.", status_code=503)


# --- schemas ----------------------------------------------------------------

class BulkCreditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: CreditOperation
    amount: int = Field(ge=0, le=1_000_000)
    reason: str = Field(min_length=1, max_length=500)
    founder_ids: list[int] | None = Field(default=None, max_length=5000)
    # Cohort filters -- mutually exclusive with founder_ids (enforced in the service).
    subscription: str | None = Field(default=None, max_length=30)
    status: UserStatus | None = None
    dry_run: bool = False


class FlagRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    description: str = Field(default="", max_length=500)


class OverrideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # null clears the override so the founder falls back to the global value.
    enabled: bool | None = None


class BroadcastRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=5000)
    severity: Severity = Severity.INFO
    audience: Audience = Audience.ALL
    audience_plan: str | None = Field(default=None, max_length=30)
    starts_at: datetime | None = None
    ends_at: datetime | None = None


# --- bulk credits -----------------------------------------------------------

@router.post("/credits/bulk", response_model=dict,
             summary="Apply a credit operation to a cohort (Super Admin only)")
def bulk_credits(payload: BulkCreditRequest, ip: str | None = Depends(client_ip),
                 admin: PanelAdmin = Depends(get_panel_admin),
                 service=Depends(get_panel_service)) -> dict:
    filters = None
    if payload.founder_ids is None:
        filters = UserFilters(subscription=payload.subscription, status=payload.status)
    return service.bulk_adjust_credits(
        admin, operation=payload.operation, amount=payload.amount, reason=payload.reason,
        founder_ids=payload.founder_ids, filters=filters, dry_run=payload.dry_run, ip=ip)


# --- metrics / timeline -----------------------------------------------------

@router.get("/metrics", response_model=dict, summary="Dashboard metric cards")
def metrics(admin: PanelAdmin = Depends(get_panel_admin), db=Depends(get_db)) -> dict:
    require(admin.role, Capability.VIEW_USERS)
    cards = container.insights_service(db).dashboard_metrics()
    return {"metrics": [
        {"key": m.key, "label": m.label, "value": m.value, "unit": m.unit,
         "available": m.available, "unavailable_reason": m.unavailable_reason}
        for m in cards]}


@router.get("/llm-spend", response_model=dict,
            summary="What the model costs us, per job")
def llm_spend(days: int = Query(default=30, ge=1, le=90),
              provider: str | None = Query(
                  default=None, max_length=30,
                  description="Scope every figure to one provider; omit for all."),
              admin: PanelAdmin = Depends(get_panel_admin), db=Depends(get_db)) -> dict:
    """Read-only. No audit entry: this is aggregate spend across the whole
    organisation, with no founder in it -- there is no one whose record was
    read, which is what audit_read exists to log."""
    require(admin.role, Capability.VIEW_USERS)
    report = container.llm_spend_service(db).report(days=days, provider=provider)
    return {
        "generated_at": report.generated_at,
        "window_days": days,
        # Which tab this payload answers for, echoed back so a reader can never
        # render figures for one provider under another one's heading.
        "provider": report.provider,
        # The whole tab strip, independent of the selected tab -- a provider only
        # appears here if it actually served calls in the window.
        "providers": [
            {"provider": p.provider, "calls": p.calls,
             "estimated_usd": p.estimated_usd, "fully_priced": p.fully_priced}
            for p in report.providers
        ],
        # Said on the payload, not only in the UI copy, so anything else that
        # ever consumes this endpoint inherits the caveat rather than having to
        # know it. These dollars are our arithmetic, never an invoice.
        "cost_basis": "estimated",
        "cost_basis_note": (
            "Token counts are measured -- recorded in production by the app "
            "itself as each call finishes. Dollars are those counts multiplied "
            "by a price list kept by hand, so they are an estimate. Covers "
            "Ally's own calls only, which is why a provider console total, "
            "including its playground and anything else on the account, will "
            "be higher."
        ),
        # Where the figures come from, on the payload rather than only in UI
        # copy, so anything else that consumes this endpoint inherits the
        # provenance instead of having to know it.
        "source_table": "llm_call_log",
        "source_note": (
            "One row per AI call, written by app/services/llm/telemetry.py at "
            "the moment the call returns. Nothing here is typed in by hand or "
            "fetched from a provider's website."
        ),
        # The weakest link in the arithmetic, said out loud: measured tokens
        # times a hand-kept list. A stale list is wrong without looking wrong.
        "prices_checked_on": PRICES_CHECKED_ON,
        "spend_today_usd": report.spend_today_usd,
        "spend_month_usd": report.spend_month_usd,
        "calls_today": report.calls_today,
        "calls_month": report.calls_month,
        "cache_saved_usd": report.cache_saved_month_usd,
        "cached_share_pct": report.cached_share_pct,
        "unmeasured_calls": report.unmeasured_calls,
        # Every count above is successful calls only. These two are the rest,
        # kept apart rather than folded in so the per-job table below always
        # adds up to the totals above it.
        "failed_calls": report.failed_calls,
        "failed_usd": report.failed_usd,
        # The breakdown behind that count. `failed_calls` on its own provokes
        # exactly one question -- which job, and why -- and the error text
        # needed to answer it has been stored on every failed row all along
        # without anything reading it back. Sums to `failed_calls`.
        "failures": [
            {"task": f.task, "model_id": f.model_id, "error": f.error,
             "calls": f.calls,
             # Up to 4 per failed call for a 429/5xx, exactly 1 for a 401/404
             # (providers/_base.py does not retry 4xx). The ratio to `calls` is
             # the money and half the diagnosis.
             "paid_attempts": f.paid_attempts,
             "first_seen": f.first_seen.isoformat() if f.first_seen else None,
             "last_seen": f.last_seen.isoformat() if f.last_seen else None,
             "estimated_usd": f.estimated_usd}
            for f in report.failures
        ],
        "notes": report.notes,
        # Oldest first, no gaps: a quiet day is present with zero rather than
        # omitted, so a chart cannot draw a straight line across it and imply
        # spending continued.
        "daily": [
            {"date": d.spend_date.isoformat() if d.spend_date else None,
             "estimated_usd": d.estimated_usd, "calls": d.calls}
            for d in report.daily
        ],
        "by_task": [
            {"provider": t.provider,
             "task": t.task, "model_id": t.model_id, "calls": t.calls,
             "input_tokens": t.input_tokens, "output_tokens": t.output_tokens,
             "cache_read_tokens": t.cache_read_tokens,
             "cache_write_tokens": t.cache_write_tokens,
             "estimated_usd": t.estimated_usd,
             "cache_saved_usd": t.cache_saved_usd,
             "avg_ms": t.avg_ms,
             # False = no published rate on file. The reader must show "—",
             # not "$0.00": the tokens are real, the money is unknown.
             "priced": t.priced}
            for t in report.by_task
        ],
        "waste": [
            {"task": w.task, "kind": w.kind, "calls": w.calls,
             "estimated_usd": w.estimated_usd}
            for w in report.waste
        ],
    }


@router.get("/provider-spend", response_model=dict,
            summary="What the providers themselves say we spent")
def provider_spend(days: int = Query(default=30, ge=1, le=90),
                   provider: str | None = Query(
                       default=None, max_length=30,
                       description="Scope to one provider; omit for all."),
                   admin: PanelAdmin = Depends(get_panel_admin),
                   db=Depends(get_db)) -> dict:
    """Read-only. Organisation-level billing figures with no founder in them, so
    no audit entry -- there is no one whose record was read.

    Separate endpoint from /llm-spend on purpose. That one reports our own count
    of our own AI calls; this reports figures a provider issued. Serving both
    through one response would make them look like the same kind of number, and
    the difference between a measured invoice and our arithmetic is the whole
    basis on which a reader is asked to trust this page."""
    require(admin.role, Capability.VIEW_USERS)
    end = datetime.now(timezone.utc).date()
    window = container.provider_spend_service(db).window(
        start=end - timedelta(days=days - 1), end=end, provider=provider)

    return {
        "window_days": days,
        "provider": window.provider,
        # "measured" where /llm-spend says "estimated": these came from the
        # provider's own cost API, not from our price list.
        "cost_basis": "provider_reported",
        "cost_basis_note": (
            "Figures as the provider's own cost API reported them, stored daily. "
            "Recent days are not final -- providers restate them -- so each total "
            "carries the oldest fetch behind it."
        ),
        "total_usd": window.total_usd,
        "by_provider": [
            {"provider": p.provider, "amount_usd": p.amount_usd,
             "days_covered": p.days_covered,
             "first_date": p.first_date.isoformat() if p.first_date else None,
             "last_date": p.last_date.isoformat() if p.last_date else None,
             "oldest_fetched_at": (p.oldest_fetched_at.isoformat()
                                   if p.oldest_fetched_at else None),
             "newest_fetched_at": (p.newest_fetched_at.isoformat()
                                   if p.newest_fetched_at else None),
             "is_stale": p.is_stale}
            for p in window.by_provider
        ],
        "by_service": [
            {"provider": s.provider, "service": s.service,
             "amount_usd": s.amount_usd}
            for s in window.by_service
        ],
        "daily": [
            {"date": d.spend_date.isoformat() if d.spend_date else None,
             "amount_usd": d.amount_usd}
            for d in window.daily
        ],
        # Never fetched, or no credential configured -- NOT "spent nothing".
        # The page is expected to say so rather than print a total that quietly
        # omits a provider.
        "missing": window.missing,
        "stale": window.stale,
        # True = the query could not be read. The page shows "—", because a zero
        # gets acted on and a blank gets fixed.
        "unavailable": window.unavailable,
    }


@router.get("/users/{founder_id}/timeline", response_model=dict,
            summary="Chronological history for a user")
def timeline(founder_id: int, limit: int = Query(default=200, ge=1, le=500),
             admin: PanelAdmin = Depends(get_panel_admin), db=Depends(get_db),
             service=Depends(get_panel_service), ip: str | None = Depends(client_ip),
             x_admin_reason: str | None = Header(default=None, max_length=500)) -> dict:
    require(admin.role, Capability.VIEW_USERS)
    service.audit_read(admin, action="user.timeline", resource=f"founder:{founder_id}",
                       target_user_id=founder_id, reason=x_admin_reason, ip_address=ip)
    events = container.insights_service(db).user_timeline(founder_id, limit=limit)
    return {"founder_id": founder_id, "total": len(events), "events": [
        {"at": e.at, "kind": e.kind, "title": e.title, "detail": e.detail, "meta": e.meta}
        for e in events]}


# --- conversation viewer ----------------------------------------------------

@router.get("/users/{founder_id}/conversations", response_model=dict,
            summary="List a user's conversations (read-only)")
def list_conversations(founder_id: int, limit: int = Query(default=50, ge=1, le=200),
                       offset: int = Query(default=0, ge=0),
                       admin: PanelAdmin = Depends(get_panel_admin),
                       service=Depends(get_panel_service),
                       ip: str | None = Depends(client_ip),
                       x_admin_reason: str | None = Header(default=None, max_length=500)) -> dict:
    if service.conversations is None:
        raise NotConfiguredError("Conversation viewing")
    items, total = service.list_conversations(admin, founder_id, limit=limit, offset=offset,
                                              reason=x_admin_reason, ip_address=ip)
    return {"total": total, "items": [
        {"conversation_id": c.conversation_id, "title": c.title,
         "created_at": c.created_at, "message_count": c.message_count} for c in items]}


@router.get("/conversations/{conversation_id}", response_model=dict,
            summary="Read a conversation transcript (read-only)")
def view_conversation(conversation_id: str,
                      admin: PanelAdmin = Depends(get_panel_admin),
                      service=Depends(get_panel_service),
                      ip: str | None = Depends(client_ip),
                      x_admin_reason: str | None = Header(default=None, max_length=500)) -> dict:
    if service.conversations is None:
        raise NotConfiguredError("Conversation viewing")
    view = service.view_conversation(admin, conversation_id, reason=x_admin_reason,
                                     ip_address=ip)
    if view is None:
        return {"conversation_id": conversation_id, "found": False, "messages": []}
    return {"conversation_id": view.conversation_id, "founder_id": view.founder_id,
            "title": view.title, "created_at": view.created_at, "found": True,
            "message_count": view.message_count,
            "messages": [{"message_id": m.message_id, "role": m.role,
                          "content": m.content, "created_at": m.created_at}
                         for m in view.messages]}


# --- feedback (read-only) ----------------------------------------------------

@router.get("/founder-feedback", response_model=dict,
            summary="Star ratings and written notes from founders (read-only)")
def list_feedback(feedback_type: str | None = Query(default=None, max_length=30),
                  limit: int = Query(default=50, ge=1, le=200),
                  offset: int = Query(default=0, ge=0),
                  admin: PanelAdmin = Depends(get_panel_admin),
                  service=Depends(get_panel_service)) -> dict:
    if service.feedback is None:
        raise NotConfiguredError("Feedback review")
    items, total = service.list_feedback(
        admin, feedback_type=feedback_type, limit=limit, offset=offset)
    return {"total": total, "items": [
        {"feedback_id": f.feedback_id, "founder_id": f.founder_id,
         "founder_name": f.founder_name, "founder_email": f.founder_email,
         "feedback_type": f.feedback_type, "rating": f.rating, "comment": f.comment,
         "session_id": f.session_id, "report_id": f.report_id,
         "collected_at": f.collected_at} for f in items]}


@router.get("/founder-feedback/stats", response_model=dict,
            summary="Feedback counts and average rating")
def feedback_stats(feedback_type: str | None = Query(default=None, max_length=30),
                   admin: PanelAdmin = Depends(get_panel_admin),
                   service=Depends(get_panel_service)) -> dict:
    if service.feedback is None:
        raise NotConfiguredError("Feedback review")
    stats = service.feedback_stats(admin, feedback_type=feedback_type)
    return {"total": stats.total, "rated_count": stats.rated_count,
            "average_rating": stats.average_rating, "by_type": stats.by_type}


# --- support bot misses (read-only) -----------------------------------------

@router.get("/support-misses", response_model=dict,
            summary="Questions the help bot could not answer")
def list_support_misses(limit: int = Query(default=100, ge=1, le=500),
                        admin: PanelAdmin = Depends(get_panel_admin),
                        db: Session = Depends(get_db)) -> dict:
    """Grouped by question, most-asked first.

    Grouped rather than listed: fifteen founders asking the same thing is one
    answer to write, and a flat list buries that under whatever was asked most
    recently. `founders` counts distinct people, not repeats -- one founder
    trying the same phrasing five times is not five founders wanting it.

    VIEW_USERS, not a new capability. This is aggregate product feedback about
    our own help content, at the same tier as the rest of the read-only panel.
    """
    require(admin.role, Capability.VIEW_USERS)
    try:
        rows = db.execute(text("""
            select question,
                   count(*)                  as times_asked,
                   count(distinct founder_id) as founders,
                   max(asked_at)             as last_asked,
                   max(reason)               as reason
              from support_bot_misses
             group by question
             order by times_asked desc, last_asked desc
             limit :limit
        """), {"limit": limit}).fetchall()
    except SQLAlchemyError as exc:
        # Reported, not answered with an empty list: "the help bot answered
        # everything" is what an empty panel says, and it would be false.
        db.rollback()
        logger.warning("support_bot_misses unavailable", exc_info=True)
        from app.admin.errors import AdminDataUnavailableError
        raise AdminDataUnavailableError("unanswered help-bot questions") from exc
    return {"total": len(rows), "items": [
        {"question": r[0], "times_asked": r[1], "founders": r[2],
         "last_asked": r[3], "reason": r[4]} for r in rows]}


# --- report regeneration ----------------------------------------------------

@router.post("/users/{founder_id}/regenerate-report", response_model=dict,
             summary="Re-run report generation for a user")
def regenerate_report(founder_id: int, payload: ConfirmRequest,
                      ip: str | None = Depends(client_ip),
                      admin: PanelAdmin = Depends(get_panel_admin),
                      service=Depends(get_panel_service)) -> dict:
    if not payload.confirm:
        raise AppError("Report regeneration must be confirmed explicitly.", status_code=422)
    return service.regenerate_report(admin, founder_id, reason=payload.reason, ip=ip)


# --- feature flags ----------------------------------------------------------

@router.get("/flags", response_model=dict, summary="List feature flags")
def list_flags(admin: PanelAdmin = Depends(get_panel_admin), db=Depends(get_db)) -> dict:
    require(admin.role, Capability.VIEW_USERS)
    flags = container.feature_flag_service(db).list_flags()
    return {"flags": [{"key": f.key, "enabled": f.enabled, "description": f.description,
                       "updated_at": f.updated_at, "updated_by": f.updated_by}
                      for f in flags]}


@router.put("/flags/{key}", response_model=dict, summary="Set a global flag (Super Admin)")
def set_flag(key: str, payload: FlagRequest, ip: str | None = Depends(client_ip),
             admin: PanelAdmin = Depends(get_panel_admin),
             service=Depends(get_panel_service), db=Depends(get_db)) -> dict:
    require(admin.role, Capability.SYSTEM_SETTINGS)
    flags = container.feature_flag_service(db)
    before = flags.get_flag_enabled(key) if hasattr(flags, "get_flag_enabled") else None
    flag = flags.set_flag(key, enabled=payload.enabled, description=payload.description,
                          admin_id=admin.admin_id)
    service.audit.record(admin=admin, action="flag.set", resource=f"flag:{key}",
                         ip_address=ip, old_value={"enabled": before},
                         new_value={"enabled": flag.enabled})
    return {"key": flag.key, "enabled": flag.enabled, "description": flag.description}


@router.put("/flags/{key}/users/{founder_id}", response_model=dict,
            summary="Per-founder flag override (Super Admin)")
def set_flag_override(key: str, founder_id: int, payload: OverrideRequest,
                      ip: str | None = Depends(client_ip),
                      admin: PanelAdmin = Depends(get_panel_admin),
                      service=Depends(get_panel_service), db=Depends(get_db)) -> dict:
    require(admin.role, Capability.SYSTEM_SETTINGS)
    flags = container.feature_flag_service(db)
    flags.set_override(key, founder_id, enabled=payload.enabled, admin_id=admin.admin_id)
    service.audit.record(admin=admin, action="flag.override", resource=f"flag:{key}",
                         target_user_id=founder_id, ip_address=ip,
                         new_value={"enabled": payload.enabled})
    return {"key": key, "founder_id": founder_id, "enabled": payload.enabled,
            "resolved": flags.is_enabled(key, founder_id=founder_id)}


# --- broadcasts -------------------------------------------------------------

@router.get("/broadcasts", response_model=dict, summary="List broadcasts")
def list_broadcasts(include_inactive: bool = Query(default=True),
                    admin: PanelAdmin = Depends(get_panel_admin),
                    db=Depends(get_db)) -> dict:
    require(admin.role, Capability.VIEW_USERS)
    rows = container.broadcast_service(db).list_all(include_inactive=include_inactive)
    return {"total": len(rows), "items": [
        {"broadcast_id": b.broadcast_id, "title": b.title, "body": b.body,
         "severity": b.severity.value, "audience": b.audience.value,
         "audience_plan": b.audience_plan, "starts_at": b.starts_at, "ends_at": b.ends_at,
         "active": b.active, "created_at": b.created_at} for b in rows]}


@router.post("/broadcasts", response_model=dict, status_code=201,
             summary="Publish a broadcast (Super Admin)")
def create_broadcast(payload: BroadcastRequest, ip: str | None = Depends(client_ip),
                     admin: PanelAdmin = Depends(get_panel_admin),
                     service=Depends(get_panel_service), db=Depends(get_db)) -> dict:
    require(admin.role, Capability.SYSTEM_SETTINGS)
    b = container.broadcast_service(db).create(
        admin_id=admin.admin_id, title=payload.title, body=payload.body,
        severity=payload.severity, audience=payload.audience,
        audience_plan=payload.audience_plan, starts_at=payload.starts_at,
        ends_at=payload.ends_at)
    service.audit.record(admin=admin, action="broadcast.create",
                         resource=f"broadcast:{b.broadcast_id}", ip_address=ip,
                         new_value={"title": b.title, "audience": b.audience.value})
    return {"broadcast_id": b.broadcast_id, "title": b.title, "active": b.active}


@router.delete("/broadcasts/{broadcast_id}", response_model=dict,
               summary="Deactivate a broadcast (Super Admin)")
def deactivate_broadcast(broadcast_id: str, ip: str | None = Depends(client_ip),
                         admin: PanelAdmin = Depends(get_panel_admin),
                         service=Depends(get_panel_service), db=Depends(get_db)) -> dict:
    require(admin.role, Capability.SYSTEM_SETTINGS)
    b = container.broadcast_service(db).deactivate(broadcast_id)
    service.audit.record(admin=admin, action="broadcast.deactivate",
                         resource=f"broadcast:{broadcast_id}", ip_address=ip,
                         new_value={"active": False})
    return {"broadcast_id": broadcast_id, "active": bool(b and b.active)}


# --- usage dashboard --------------------------------------------------------

@router.get("/usage", response_model=dict, summary="System-wide usage and estimated cost")
def system_usage(days: int = Query(default=30, ge=1, le=90),
                 admin: PanelAdmin = Depends(get_panel_admin), db=Depends(get_db)) -> dict:
    require(admin.role, Capability.VIEW_USERS)
    from app.admin.usage_metrics import UsageMetricsService
    svc = UsageMetricsService(db)
    s = svc.summary(days=days)
    return {
        "window_days": days,
        # Read from the per-call log, which has EVERY call and the founder on
        # it. The old figures came from `daily_token_usage`, written only by the
        # chat endpoint, so they left out the diagnosis, the reports, the
        # reasoning engines and the daily quote.
        "source_table": "llm_call_log",
        "source_note": (
            "Every AI call Ally makes, recorded in production as it returns. "
            "Tokens are the whole prompt plus the reply: uncached input, cache "
            "reads, cache writes and output. Voice typing is counted "
            "separately, in minutes of audio, because that is how it is "
            "billed."
        ),
        "summary": {
            "tokens_today": s.tokens_today,
            "tokens_period": s.tokens_period,
            "calls_today": s.calls_today,
            "calls_period": s.calls_period,
            # Tokens over calls on the SAME rows. The old average divided
            # chat-only tokens by every credit charge.
            "avg_tokens_per_call": s.avg_tokens_per_call,
            # Summed from the per-call estimate telemetry already stored, so
            # there is one pricing implementation and this page is not a second
            # opinion on what the AI spend page says.
            "cost_usd": s.cost_usd,
            "calls_without_cost": s.calls_without_cost,
            "unbilled_tokens": s.unbilled_tokens,
            "unbilled_credits": s.unbilled_credits,
            # System work with no founder in context -- neither dropped nor
            # spread across founders.
            "unattributed_calls": s.unattributed_calls,
            "unattributed_tokens": s.unattributed_tokens,
            # Voice typing, in its own unit: transcription is billed per minute
            # of audio and has no tokens at all. Counted here for the first
            # time -- it used to write no row anywhere.
            "voice_calls": s.voice_calls,
            "voice_seconds": s.voice_seconds,
        },
        "daily": svc.daily_series(days=days),
        "top_consumers": svc.top_consumers(limit=10, days=days),
    }


@router.get("/users/{founder_id}/usage", response_model=dict,
            summary="One founder's usage and remaining credits")
def founder_usage(founder_id: int, days: int = Query(default=30, ge=1, le=90),
                  admin: PanelAdmin = Depends(get_panel_admin), db=Depends(get_db),
                  service=Depends(get_panel_service), ip: str | None = Depends(client_ip),
                  x_admin_reason: str | None = Header(default=None, max_length=500)) -> dict:
    require(admin.role, Capability.VIEW_USERS)
    service.audit_read(admin, action="user.usage", resource=f"founder:{founder_id}",
                       target_user_id=founder_id, reason=x_admin_reason, ip_address=ip)
    from app.admin.usage_metrics import UsageMetricsService
    svc = UsageMetricsService(db)
    s = svc.summary(founder_id, days=days)
    return {
        "founder_id": founder_id,
        "window_days": days,
        "tokens_today": s.tokens_today,
        "tokens_period": s.tokens_period,
        "calls_today": s.calls_today,
        "calls_period": s.calls_period,
        "avg_tokens_per_call": s.avg_tokens_per_call,
        "credits_remaining": s.credits_remaining,
        "cost_usd": s.cost_usd,
        "calls_without_cost": s.calls_without_cost,
        "voice_calls": s.voice_calls,
        "voice_seconds": s.voice_seconds,
        "unbilled_tokens": s.unbilled_tokens,
        "daily": svc.daily_series(founder_id, days=days),
    }


@router.post("/usage/reconcile", response_model=dict,
             summary="Replay unbilled usage against the ledger (Super Admin)")
def reconcile_usage(admin: PanelAdmin = Depends(get_panel_admin),
                    service=Depends(get_panel_service), db=Depends(get_db)) -> dict:
    require(admin.role, Capability.TRANSFER_CREDITS)
    from app.plans.reconciliation import (
        ReconciliationService,
        SqlAlchemyReconciliationRepository,
    )
    recon = ReconciliationService(SqlAlchemyReconciliationRepository(db),
                                  credit_service=container.credit_service(db))
    before = recon.pending()
    result = recon.replay()
    service.audit.record(admin=admin, action="usage.reconcile", resource="unbilled_usage",
                         old_value=before, new_value=result)
    return {"before": before, "result": result, "after": recon.pending()}


# --- coupons ----------------------------------------------------------------
#
# Creating a coupon decides what founders pay, so it sits behind
# MODIFY_SUBSCRIPTION -- the same capability that already gates changing a
# founder's plan by hand, and Super Admin only. Reading the list is VIEW_USERS,
# because "how many of the first 100 are left" is a question support gets asked
# and can answer without being able to mint discounts.
#
# DELETE only removes a coupon nobody has taken to checkout -- a typo, a test
# code, a launch offer that never went out. Once any payment names a coupon it
# is a financial record: deactivating it stops further use and keeps the
# history that explains a discounted payment, so that is the only way to
# retire it.

_MAX_BULK_CODES = 200


class CouponCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=3, max_length=40)
    description: str | None = Field(default=None, max_length=500)
    discount_type: str = Field(pattern="^(percent|fixed)$")
    discount_value: int = Field(ge=1)
    applies_to: list[str] | None = None
    max_redemptions: int | None = Field(default=None, ge=1)
    max_per_founder: int = Field(default=1, ge=1)
    valid_from: datetime | None = None
    # Required, with no default. Every coupon expires at a moment somebody
    # chose; a discount with no end date is one nobody remembers to switch off.
    valid_until: datetime
    # Set to make this a trial code: the discounted price is paid today for
    # this many days, then the plan's full price recurs by autopay until the
    # founder cancels (app/payments/subscriptions.py). Unset: a one-time
    # discount, exactly as before.
    trial_days: int | None = Field(default=None, ge=1, le=30)


class CouponUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str | None = Field(default=None, max_length=500)
    max_redemptions: int | None = Field(default=None, ge=1)
    max_per_founder: int | None = Field(default=None, ge=1)
    valid_until: datetime | None = None
    is_active: bool | None = None


class CouponBulkRequest(BaseModel):
    """Generate N unique single-use codes under a shared prefix -- the shape you
    want for partners or influencers, where each recipient gets their own code.
    The "first 100 customers" case is the opposite shape: ONE code with
    max_redemptions=100, created through the endpoint above."""

    model_config = ConfigDict(extra="forbid")

    prefix: str = Field(min_length=2, max_length=20)
    count: int = Field(ge=1, le=_MAX_BULK_CODES)
    discount_type: str = Field(pattern="^(percent|fixed)$")
    discount_value: int = Field(ge=1)
    applies_to: list[str] | None = None
    valid_until: datetime
    description: str | None = Field(default=None, max_length=500)


def _coupon_repo(db: Session):
    from app.coupons.repository import CouponRepository
    return CouponRepository(db)


@router.get("/coupons", response_model=dict, summary="List coupons with usage")
def list_coupons(include_inactive: bool = Query(default=True),
                 limit: int = Query(default=100, ge=1, le=500),
                 offset: int = Query(default=0, ge=0),
                 admin: PanelAdmin = Depends(get_panel_admin),
                 db: Session = Depends(get_db)) -> dict:
    require(admin.role, Capability.VIEW_USERS)
    rows = _coupon_repo(db).list_with_usage(
        include_inactive=include_inactive, limit=limit, offset=offset)
    return {"coupons": [_coupon_row(r) for r in rows]}


@router.post("/coupons", response_model=dict, status_code=201,
             summary="Create a coupon (Super Admin only)")
def create_coupon(payload: CouponCreateRequest,
                  admin: PanelAdmin = Depends(get_panel_admin),
                  db: Session = Depends(get_db)) -> dict:
    require(admin.role, Capability.MODIFY_SUBSCRIPTION)
    from app.coupons.service import normalise

    _validate_discount(payload.discount_type, payload.discount_value)
    _validate_tiers(payload.applies_to)
    code = normalise(payload.code)
    repo = _coupon_repo(db)
    if repo.get_by_code(code) is not None:
        raise AppError(f"A coupon with the code {code} already exists.", status_code=409)

    coupon_id = repo.create(
        code=code, description=payload.description, discount_type=payload.discount_type,
        discount_value=payload.discount_value, applies_to=payload.applies_to,
        max_redemptions=payload.max_redemptions, max_per_founder=payload.max_per_founder,
        valid_from=payload.valid_from, valid_until=payload.valid_until,
        admin_id=admin.admin_id, trial_days=payload.trial_days)
    logger.info("admin: coupon created", extra={"admin_id": admin.admin_id, "code": code,
                                                "coupon_id": coupon_id})
    return {"coupon_id": coupon_id, "code": code}


@router.post("/coupons/bulk", response_model=dict, status_code=201,
             summary="Generate unique single-use codes (Super Admin only)")
def bulk_coupons(payload: CouponBulkRequest,
                 admin: PanelAdmin = Depends(get_panel_admin),
                 db: Session = Depends(get_db)) -> dict:
    require(admin.role, Capability.MODIFY_SUBSCRIPTION)
    import secrets

    from app.coupons.service import normalise

    _validate_discount(payload.discount_type, payload.discount_value)
    _validate_tiers(payload.applies_to)
    repo = _coupon_repo(db)
    prefix = normalise(payload.prefix)

    # Unambiguous alphabet: no O/0, no I/1. These get read aloud and copied off
    # screenshots, and a code nobody can transcribe is a support ticket.
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    created: list[str] = []
    for _ in range(payload.count):
        for _attempt in range(5):
            code = f"{prefix}-{''.join(secrets.choice(alphabet) for _ in range(6))}"
            if repo.get_by_code(code) is None:
                repo.create(code=code, description=payload.description,
                            discount_type=payload.discount_type,
                            discount_value=payload.discount_value,
                            applies_to=payload.applies_to, max_redemptions=1,
                            max_per_founder=1, valid_from=None,
                            valid_until=payload.valid_until, admin_id=admin.admin_id)
                created.append(code)
                break
    logger.info("admin: coupons generated", extra={"admin_id": admin.admin_id,
                                                   "count": len(created), "prefix": prefix})
    return {"created": len(created), "codes": created}


@router.patch("/coupons/{coupon_id}", response_model=dict,
              summary="Deactivate, extend or re-cap a coupon (Super Admin only)")
def update_coupon(coupon_id: int, payload: CouponUpdateRequest,
                  admin: PanelAdmin = Depends(get_panel_admin),
                  db: Session = Depends(get_db)) -> dict:
    require(admin.role, Capability.MODIFY_SUBSCRIPTION)
    repo = _coupon_repo(db)
    if repo.get_by_id(coupon_id) is None:
        raise AppError(f"No coupon with id {coupon_id}.", status_code=404)
    changed = repo.update(coupon_id, **payload.model_dump(exclude_none=True))
    logger.info("admin: coupon updated", extra={"admin_id": admin.admin_id,
                                                "coupon_id": coupon_id, "changed": changed})
    return {"coupon_id": coupon_id, "updated": changed}


@router.delete("/coupons/{coupon_id}", response_model=dict,
               summary="Delete a coupon nobody has used (Super Admin only)")
def delete_coupon(coupon_id: int, ip: str | None = Depends(client_ip),
                  admin: PanelAdmin = Depends(get_panel_admin),
                  service=Depends(get_panel_service),
                  db: Session = Depends(get_db)) -> dict:
    require(admin.role, Capability.MODIFY_SUBSCRIPTION)
    repo = _coupon_repo(db)
    coupon = repo.get_by_id(coupon_id)
    if coupon is None:
        raise AppError(f"No coupon with id {coupon_id}.", status_code=404)
    if not repo.delete_if_unused(coupon_id):
        raise AppError(f"{coupon.code} has been used at checkout, so it stays as the "
                       "record of those payments. Turn it off instead.", status_code=409)
    # Audited with the terms, not just the id: the row is gone, and this is
    # the only place left that says what the code was worth.
    service.audit.record(admin=admin, action="coupon.delete",
                         resource=f"coupon:{coupon_id}", ip_address=ip,
                         old_value={"code": coupon.code,
                                    "discount_type": coupon.discount_type,
                                    "discount_value": coupon.discount_value,
                                    "trial_days": coupon.trial_days})
    logger.info("admin: coupon deleted", extra={"admin_id": admin.admin_id,
                                                "coupon_id": coupon_id, "code": coupon.code})
    return {"coupon_id": coupon_id, "code": coupon.code, "deleted": True}


@router.get("/coupons/{coupon_id}/redemptions", response_model=dict,
            summary="Who redeemed a coupon and when")
def coupon_redemptions(coupon_id: int, limit: int = Query(default=200, ge=1, le=1000),
                       admin: PanelAdmin = Depends(get_panel_admin),
                       db: Session = Depends(get_db)) -> dict:
    require(admin.role, Capability.VIEW_USERS)
    repo = _coupon_repo(db)
    if repo.get_by_id(coupon_id) is None:
        raise AppError(f"No coupon with id {coupon_id}.", status_code=404)
    rows = repo.redemptions_for(coupon_id, limit=limit)
    return {"redemptions": [
        {"redemption_id": r["redemption_id"], "founder_id": r["founder_id"],
         "email": r["email"], "full_name": r["full_name"], "payment_id": r["payment_id"],
         "status": r["status"], "discount_inr": int(r["discount_inr"]),
         "created_at": r["created_at"].isoformat() if r["created_at"] else None,
         "confirmed_at": r["confirmed_at"].isoformat() if r["confirmed_at"] else None}
        for r in rows]}


def _validate_discount(discount_type: str, value: int) -> None:
    """99, not 100. Razorpay cannot create an order for zero, so a free coupon
    would need a second, gateway-free grant path; one path is worth more than
    the feature. The database CHECK enforces the same bound -- this exists to
    give the admin a sentence instead of a constraint violation."""
    if discount_type == "percent" and not 1 <= value <= 99:
        raise AppError("A percentage discount must be between 1 and 99. "
                       "A 100% coupon can't be charged through Razorpay.",
                       status_code=422)


def _validate_tiers(applies_to: list[str] | None) -> None:
    if not applies_to:
        return
    from app.plans.catalog import PLANS, PlanTier
    for value in applies_to:
        try:
            tier = PlanTier(value)
        except ValueError:
            raise AppError(f"Unknown plan tier {value!r}.", status_code=422) from None
        if not PLANS[tier].is_paid:
            raise AppError(f"{PLANS[tier].name} is free -- a coupon cannot apply to it.",
                           status_code=422)


def _coupon_row(r: dict) -> dict:
    confirmed = int(r["confirmed_count"] or 0)
    pending = int(r["pending_count"] or 0)
    cap = r["max_redemptions"]
    return {
        "coupon_id": r["coupon_id"], "code": r["code"], "description": r["description"],
        "discount_type": r["discount_type"], "discount_value": int(r["discount_value"]),
        "applies_to": list(r["applies_to"]) if r["applies_to"] else None,
        "max_redemptions": cap, "max_per_founder": int(r["max_per_founder"]),
        "valid_from": r["valid_from"].isoformat() if r["valid_from"] else None,
        "valid_until": r["valid_until"].isoformat() if r["valid_until"] else None,
        "is_active": bool(r["is_active"]),
        "trial_days": r.get("trial_days"),
        "confirmed_count": confirmed,
        # In-flight checkouts. Shown separately so "3 of 100 used" and "and 2
        # people are paying right now" are not the same number.
        "pending_count": pending,
        "remaining": None if cap is None else max(0, cap - confirmed - pending),
        "discount_given_inr": int(r["discount_given_inr"] or 0),
        # Mirrors delete_if_unused, so the panel only offers Delete where the
        # server will accept it. The server still decides.
        "deletable": int(r.get("redemption_rows") or 0) == 0,
    }
