from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.api.v1.chat.router import router as chat_api_router
from app.api.v1.calendar.router import router as calendar_router
from app.api.v1.planning.router import router as planning_router
from app.api.v1.quotes.router import router as quotes_router
from app.api.v1.founder_goals.router import router as founder_goals_router
from app.api.v1.achievements.router import router as achievements_router
from app.api.v1.vision.router import public_router as vision_public_router
from app.api.v1.vision.router import router as vision_router
from app.api.v1.framework_usage.router import router as framework_usage_router
from app.api.v1.auth.routes import router as auth_router
from app.api.v1.consents.cookies import router as cookie_prefs_router
from app.api.v1.consents.router import router as consents_router
from app.api.v1.privacy.router import router as privacy_router
from app.api.v1.plans.router import router as plans_router
from app.api.v1.payments.router import router as payments_router
from app.api.v1.support.public import router as public_support_router
from app.api.v1.waitlist.public import router as public_waitlist_router
from app.api.v1.support.router import router as support_router
from app.api.v1.admin.discovery_calls_router import router as admin_discovery_calls_router
from app.api.v1.admin.launch_router import router as admin_launch_router
from app.api.v1.admin.waitlist_router import router as admin_waitlist_router
from app.api.v1.admin.panel_router import router as admin_panel_router
from app.api.v1.admin.panel_router_v2 import router as admin_panel_router_v2
from app.api.v1.dashboard.routes import router as dashboard_router
from app.api.v1.diagnosis.router import router as diagnosis_router
from app.api.v1.current_problem.router import router as current_problem_router
from app.api.v1.founder_dna.router import router as founder_dna_router
from app.api.v1.discovery.routes import router as discovery_router
from app.api.v1.intelligence.routes import router as intelligence_router
from app.api.v1.knowledge.routes import router as knowledge_router
from app.api.v1.launch.routes import router as launch_public_router
from app.api.v1.notifications.routes import router as notifications_router
from app.api.v1.feedback.router import router as feedback_router
from app.api.v1.frontend_errors.router import router as frontend_errors_router
from app.api.v1.impression.router import router as impression_router
from app.api.v1.profile.routes import router as profile_router
from app.api.v1.reference.routes import router as reference_router
from app.api.v1.reports.routes import public_router as reports_public_router
from app.api.v1.reports.routes import router as reports_router
from app.api.v1.reports.routes import status_router as reports_status_router
from app.api.v1.settings.routes import router as settings_router
from app.api.v1.settings.router import router as settings_preferences_router
from app.api.v1.voice.router import router as voice_router
from app.api.v1.webhooks.supabase import router as webhooks_supabase_router
from app.api.v1.webhooks.internal_jobs import router as internal_jobs_router
from app.api.v1.webhooks.razorpay import router as webhooks_razorpay_router
from app.api.v1.aws_marketplace.router import router as aws_marketplace_router
from app.api.v1.reports.gotenberg import is_available as gotenberg_available
from app.core.config import settings
from app.db.session import engine

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth_router)
api_router.include_router(profile_router)
api_router.include_router(impression_router)
api_router.include_router(feedback_router)
api_router.include_router(frontend_errors_router)
api_router.include_router(discovery_router)
api_router.include_router(founder_dna_router)
api_router.include_router(current_problem_router)
api_router.include_router(diagnosis_router)
api_router.include_router(settings_router)
api_router.include_router(settings_preferences_router)
api_router.include_router(notifications_router)
api_router.include_router(knowledge_router)
api_router.include_router(intelligence_router)
api_router.include_router(reference_router)
api_router.include_router(dashboard_router)
# Public share-token routes FIRST, so /reports/shared/{token} keeps the route
# precedence it had when both lived on one router.
api_router.include_router(reports_public_router)
# Ungated readiness check, before the gated router claims /reports/{report_id}.
api_router.include_router(reports_status_router)
api_router.include_router(reports_router)
api_router.include_router(chat_api_router)
api_router.include_router(planning_router)
api_router.include_router(quotes_router)
api_router.include_router(calendar_router)
api_router.include_router(founder_goals_router)
api_router.include_router(achievements_router)
api_router.include_router(vision_router)
# Same /vision prefix, no plan gate -- serves <img src> requests that carry
# no Authorization header. See public_router in vision/router.py.
api_router.include_router(vision_public_router)
api_router.include_router(framework_usage_router)
api_router.include_router(consents_router)
api_router.include_router(cookie_prefs_router)
api_router.include_router(privacy_router)
api_router.include_router(voice_router)
api_router.include_router(plans_router)
api_router.include_router(payments_router)
api_router.include_router(aws_marketplace_router)
api_router.include_router(support_router)
api_router.include_router(public_support_router)
# Unauthenticated by design -- the waitlist form is how someone who has no
# account asks for one. See the module docstring for its three abuse layers.
api_router.include_router(public_waitlist_router)
# Unauthenticated for the same reason: the visitors who most need to know
# whether the platform is open are the ones who cannot sign in yet.
api_router.include_router(launch_public_router)
# The Phase 12 admin router (/admin/founders, /admin/dashboard, /admin/audit,
# /admin/announcements -- all backed by in-memory, non-persistent repositories)
# used to register here too. Removed: the frontend never called any of its
# endpoints (confirmed against frontend/src/services/admin.js before deleting),
# and every capability it had was already superseded by the panel below --
# see app/admin/__init__.py.
api_router.include_router(admin_panel_router)
api_router.include_router(admin_discovery_calls_router)
api_router.include_router(admin_waitlist_router)
api_router.include_router(admin_launch_router)
api_router.include_router(admin_panel_router_v2)
api_router.include_router(webhooks_supabase_router)
api_router.include_router(internal_jobs_router)
api_router.include_router(webhooks_razorpay_router)


@api_router.get("/health")
async def health(response: Response):
    db_status = "connected"
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        db_status = "unreachable"

    # This is the endpoint infrastructure (App Runner) should be polling for
    # instance health/traffic routing -- see DEPLOY_AWS.md. A non-2xx status
    # code is what actually gets App Runner to stop routing traffic to (and
    # eventually recycle) an instance; a 200 with "degraded" in the body would
    # be invisible to a health check that only looks at the status code, which
    # is the common case. The bare `/` root endpoint intentionally does NOT do
    # this check -- it exists only as an unauthenticated liveness ping, not a
    # readiness check.
    if db_status != "connected":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    # Which renderer report exports will actually use. INFORMATIONAL ONLY -- it
    # deliberately does not affect `status` or the status code.
    #
    # A broken PDF renderer must not take the API out of rotation: App Runner
    # would stop routing to a healthy instance over a feature that degrades
    # gracefully, and founders who cannot sign in is a far worse outcome than
    # founders whose PDF looks plain. But it must be VISIBLE, because nothing
    # else makes it so -- the export returns 200 with a real PDF either way.
    #
    # `gotenberg` means exports work and match the on-screen report.
    # `unavailable` means they do NOT work at all: the export endpoint answers
    # 503 and queues a backfill rather than substituting a different document.
    #
    # This used to report `reportlab-fallback`, which was true when a second
    # renderer existed. It no longer does -- a founder now gets their real
    # report or an honest "not yet", never a plain lookalike. Leaving the old
    # label would tell whoever is on call that founders are getting a simpler
    # PDF, when in fact they are getting none, and that is the difference
    # between "fix it this week" and "fix it now".
    pdf_renderer = (
        "gotenberg"
        if gotenberg_available(base_url=settings.GOTENBERG_URL)
        else "unavailable"
    )

    return {
        "status": "healthy" if db_status == "connected" else "degraded",
        "database": db_status,
        "pdf_renderer": pdf_renderer,
        # Which commit is actually serving this request.
        #
        # The point is that nothing else answers that question. VERSION is a
        # hardcoded "1.0.0" that nobody bumps, and /openapi.json and /docs are
        # both off in production, so you cannot even list the routes a build
        # has. On 2026-10-12 a deploy reported success, `aws ecs wait
        # services-stable` passed and this very endpoint returned 200 -- while
        # the backend serving founders was an older image missing a route
        # merged that morning. The only way to prove it was to find one
        # endpoint that 404s beside one that 200s.
        #
        # Unauthenticated on purpose, like the rest of this response: a commit
        # hash of a PUBLIC repository tells an attacker nothing they could not
        # read on GitHub, and gating it would put it out of reach of exactly
        # the uptime check and the on-call person who need it.
        "build": settings.BUILD_SHA or "unknown",
    }