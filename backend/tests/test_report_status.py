"""GET /reports/status -- the one report endpoint an unpaid founder may call.

At public launch Free runs the diagnosis but cannot read the report, so the
"building your report" screen and the paywall need an answer that is not a 403.
These pin the three things that make that safe:

  * the status router carries no REPORTS gate (or the paywall could never load),
  * it is included BEFORE the gated router (or /reports/{report_id} claims it),
  * it says nothing about the report's content -- only readiness and counts.

Hermetic: the repository and entitlement service are stubbed.
"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.api.v1.entitlement_gates import require_reports
from app.api.v1.reports import routes
from app.api.v1.reports.schemas import ReportStatus
from app.plans.service import build_entitlement_service


@pytest.fixture(autouse=True)
def _catalog_only_service(monkeypatch):
    from app.core import container as container_mod
    monkeypatch.setattr(container_mod.container, "entitlement_service",
                        lambda db: build_entitlement_service())


def _founder(plan_type):
    return SimpleNamespace(founder_id=7, plan_type=plan_type)


def test_status_router_is_not_gated_on_reports():
    gates = {d.dependency for d in routes.status_router.dependencies}
    assert require_reports not in gates
    # ...and the endpoint itself carries no gate either.
    for route in routes.status_router.routes:
        assert require_reports not in {d.call for d in route.dependant.dependencies}


def test_status_is_routed_before_the_gated_report_router():
    from app.api.v1.router import api_router

    def position(router):
        for i, r in enumerate(api_router.routes):
            # Newer FastAPI keeps included routers as wrappers; older ones
            # flatten them into plain routes.
            if getattr(r, "original_router", None) is router:
                return i
            if getattr(r, "path", None) in {x.path for x in router.routes}:
                return i
        raise AssertionError(f"{router} is not included in api_router")

    assert position(routes.status_router) < position(routes.router)


def test_no_report_yet(monkeypatch):
    monkeypatch.setattr(routes.intelligence_repository, "get_latest_active_report",
                        lambda db, founder_id: None)
    out = routes.report_status(founder=_founder("pro"), db=None)
    assert out == ReportStatus(ready=False, unlocked=True)


def test_ready_and_locked_for_a_plan_without_reports(monkeypatch):
    report = SimpleNamespace(
        report_id=42, generated_at=datetime(2026, 10, 21, tzinfo=timezone.utc),
        top_root_cause_ids=[1, 2, 3], confirm_actions=[{}, {}], solve_actions=[{}],
        title="SECRET TITLE", summary="SECRET SUMMARY",
    )
    monkeypatch.setattr(routes.intelligence_repository, "get_latest_active_report",
                        lambda db, founder_id: report)
    monkeypatch.setattr(routes.container.entitlement_service(None).__class__,
                        "has_feature", lambda self, tier, feature: False)
    out = routes.report_status(founder=_founder("free"), db=None)
    assert out.ready and not out.unlocked
    assert out.report_id == 42
    assert out.root_cause_count == 3
    assert out.action_count == 3
    # No content crosses the paywall.
    dumped = out.model_dump_json()
    assert "SECRET" not in dumped
