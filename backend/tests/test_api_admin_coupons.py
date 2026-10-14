"""DELETE /admin/coupons/{id} -- only a coupon nobody has used can go.

The guard itself is one SQL statement (CouponRepository.delete_if_unused) and
the foreign keys back it up. What these cover is what the route promises
around it: only Super Admin may call it, a used coupon answers 409 with the
way forward rather than vanishing, and a delete leaves an audit record that
still says what the code was worth once the row is gone.
"""

from datetime import datetime, timedelta, timezone
from itertools import count
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.admin.panel_audit import AuditRecorder, InMemoryPanelAuditRepository
from app.admin.panel_service import AdminPanelService
from app.admin.rbac import PanelRole
from app.admin.users_repository import InMemoryAdminUserRepository
from app.api.v1.admin import panel_router_v2
from app.api.v1.admin.panel_dependencies import (
    PanelAdmin,
    get_panel_admin,
    get_panel_service,
)
from app.coupons.models import Coupon, DiscountType
from app.credits import InMemoryCreditRepository, build_credit_service
from app.db.session import get_db
from app.main import app

BASE = "/api/v1/admin"
T0 = datetime(2026, 10, 14, 12, 0, tzinfo=timezone.utc)


def _coupon(coupon_id, code, **overrides) -> Coupon:
    base = dict(
        coupon_id=coupon_id, code=code, description=None,
        discount_type=DiscountType.FIXED, discount_value=988, applies_to=["pro"],
        max_redemptions=100, max_per_founder=1,
        valid_from=T0 - timedelta(days=1), valid_until=T0 + timedelta(days=10),
        is_active=True,
    )
    base.update(overrides)
    return Coupon(**base)


class FakeCouponRepository:
    """The two calls the route makes. `used` stands in for "a redemption row
    or a payment names this coupon", which is what the real SQL checks."""

    def __init__(self, coupons, used=()):
        self.coupons = {c.coupon_id: c for c in coupons}
        self.used = set(used)

    def get_by_id(self, coupon_id):
        return self.coupons.get(coupon_id)

    def delete_if_unused(self, coupon_id):
        if coupon_id in self.used or coupon_id not in self.coupons:
            return False
        del self.coupons[coupon_id]
        return True


@pytest.fixture
def client(monkeypatch):
    repo = FakeCouponRepository(
        [_coupon(1, "100FOUNDERS"),
         _coupon(2, "TESTING99", discount_value=998, trial_days=7)],
        used={2})
    monkeypatch.setattr(panel_router_v2, "_coupon_repo", lambda db: repo)

    audit_repo = InMemoryPanelAuditRepository()
    c = count(1)
    service = AdminPanelService(
        InMemoryAdminUserRepository([]),
        credits=build_credit_service(InMemoryCreditRepository({}), clock=lambda: T0),
        audit=AuditRecorder(audit_repo, clock=lambda: T0, id_factory=lambda: f"e-{next(c)}"),
        clock=lambda: T0)

    current = {"role": PanelRole.SUPER_ADMIN}
    app.dependency_overrides[get_panel_admin] = lambda: PanelAdmin(
        admin_id=99, email="admin@goxl.in", role=current["role"])
    app.dependency_overrides[get_panel_service] = lambda: service
    # The fake repository never touches it; this only keeps a real session
    # from being opened.
    app.dependency_overrides[get_db] = lambda: None
    yield SimpleNamespace(http=TestClient(app), current=current, repo=repo,
                          audit=audit_repo)
    for dep in (get_panel_admin, get_panel_service, get_db):
        app.dependency_overrides.pop(dep, None)


def test_unused_coupon_is_deleted_and_audited(client):
    r = client.http.delete(f"{BASE}/coupons/1")
    assert r.status_code == 200
    assert r.json() == {"coupon_id": 1, "code": "100FOUNDERS", "deleted": True}
    assert 1 not in client.repo.coupons

    events, _ = client.audit.list(action="coupon.delete")
    assert len(events) == 1
    assert events[0].resource == "coupon:1"
    # The row is gone; the audit record is what still says what it was worth.
    assert "100FOUNDERS" in str(events[0].old_value)
    assert "988" in str(events[0].old_value)


def test_used_coupon_is_refused_and_kept(client):
    r = client.http.delete(f"{BASE}/coupons/2")
    assert r.status_code == 409
    assert "Turn it off instead" in r.json()["message"]
    assert 2 in client.repo.coupons
    events, _ = client.audit.list(action="coupon.delete")
    assert events == []


def test_missing_coupon_404(client):
    assert client.http.delete(f"{BASE}/coupons/404").status_code == 404


@pytest.mark.parametrize("role", [PanelRole.ADMIN, PanelRole.SUPPORT])
def test_delete_is_super_admin_only(client, role):
    client.current["role"] = role
    assert client.http.delete(f"{BASE}/coupons/1").status_code == 403
    assert 1 in client.repo.coupons


def _row(**overrides):
    base = dict(
        coupon_id=1, code="X", description=None, discount_type="fixed",
        discount_value=100, applies_to=None, max_redemptions=None, max_per_founder=1,
        valid_from=T0, valid_until=T0 + timedelta(days=1), is_active=True,
        trial_days=None, confirmed_count=0, pending_count=0, discount_given_inr=0,
        redemption_rows=0,
    )
    base.update(overrides)
    return base


def test_list_row_offers_delete_only_when_nothing_references_it():
    assert panel_router_v2._coupon_row(_row())["deletable"] is True
    # A released attempt still names the coupon from a payment row, so it is
    # not deletable even though "used" reads 0.
    assert panel_router_v2._coupon_row(
        _row(redemption_rows=1, confirmed_count=0))["deletable"] is False
