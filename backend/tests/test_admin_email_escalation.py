"""An admin must not be able to promote themselves by editing an email.

THE ESCALATION THIS FILE PINS

Admin roles are resolved by EMAIL: get_panel_admin (api/v1/admin/
panel_dependencies.py) looks founders.email up in the GOXL_ADMIN_PANEL_USERS
allowlist. founders.email is UNIQUE. So before this was closed, anyone holding
EDIT_USER_PROFILE -- the plain `admin` role -- could run two ordinary PATCHes:

    1. move the super-admin's address onto some other founder
       (the real super-admin loses every capability at that moment)
    2. take the freed address for their own founder row

and hold every capability on their next request. Both steps were audited, so it
was detectable -- and nothing stopped it.

Two independent halves are tested here, because either alone leaves a hole:

  * the capability: editing an email is a ROLE change, so it is priced as one
    and an `admin` cannot reach it at all.
  * the identity guard: the addresses that actually grant access are refused to
    EVERY role, super_admin included. Granting admin is the env var's job.
"""

from datetime import datetime, timedelta, timezone
from itertools import count

import pytest

from app.admin.errors import AdminForbiddenError, InvalidSearchError
from app.admin.panel_audit import AuditRecorder, InMemoryPanelAuditRepository
from app.admin.panel_service import AdminPanelService
from app.admin.rbac import Capability, PanelRole, has_capability
from app.admin.users_models import ConsentStatus, UserStatus, UserSummary
from app.admin.users_repository import InMemoryAdminUserRepository
from app.credits import InMemoryCreditRepository, build_credit_service

T0 = datetime(2026, 8, 2, 12, 0, tzinfo=timezone.utc)

SUPER_EMAIL = "boss@goxl.in"
PLAIN_EMAIL = "founder@example.com"


class Admin:
    def __init__(self, role, admin_id=99, email="actor@goxl.in"):
        self.role, self.admin_id, self.email = role, admin_id, email


SUPER = Admin(PanelRole.SUPER_ADMIN)
ADMIN = Admin(PanelRole.ADMIN)


class FakeRegistry:
    """The real PanelRegistry's one method, over a fixed mapping."""

    def __init__(self, mapping):
        self._m = {e.lower(): r for e, r in mapping.items()}

    def resolve(self, email):
        return self._m.get((email or "").lower())


def user(fid, email):
    return UserSummary(
        founder_id=fid, full_name="U", email=email, phone=None,
        business_name=None, status=UserStatus.ACTIVE, plan_type="free",
        credits_balance=0, diagnosis_completed=False,
        consent_status=ConsentStatus.GRANTED,
        created_at=T0 - timedelta(days=1), last_active_at=T0)


def build(*, registry=...):
    """Service over two founders: #1 the super-admin, #2 an ordinary founder."""
    repo = InMemoryAdminUserRepository([user(1, SUPER_EMAIL), user(2, PLAIN_EMAIL)])
    credits = build_credit_service(InMemoryCreditRepository({1: 0, 2: 0}), clock=lambda: T0)
    c = count(1)
    if registry is ...:
        registry = FakeRegistry({SUPER_EMAIL: PanelRole.SUPER_ADMIN})
    return AdminPanelService(
        repo, credits=credits,
        audit=AuditRecorder(InMemoryPanelAuditRepository(), clock=lambda: T0,
                            id_factory=lambda: f"e-{next(c)}"),
        clock=lambda: T0, admin_registry=registry,
    ), repo


# --- half one: editing an email is a role change ----------------------------


def test_editing_an_email_is_super_admin_only():
    """EDIT_USER_PROFILE must not carry it. That capability is for profile
    data, and an email here is not profile data -- it is the key roles are
    resolved by."""
    assert has_capability(PanelRole.SUPER_ADMIN, Capability.EDIT_USER_EMAIL)
    assert not has_capability(PanelRole.ADMIN, Capability.EDIT_USER_EMAIL)
    assert not has_capability(PanelRole.SUPPORT, Capability.EDIT_USER_EMAIL)


def test_an_admin_cannot_edit_any_email_at_all():
    """Step 1 of the attack, refused at the capability check -- note the target
    is an ORDINARY founder, so this is not the identity guard doing the work."""
    service, _ = build()
    with pytest.raises(AdminForbiddenError):
        service.update_user(ADMIN, 2, {"email": "anything@example.com"})


def test_an_admin_can_still_edit_the_rest_of_a_profile():
    """The fix must not cost `admin` the ordinary editing it is for."""
    service, repo = build()
    service.update_user(ADMIN, 2, {"full_name": "Renamed"})
    assert repo._users[2].full_name == "Renamed"


# --- half two: privileged addresses are refused to everyone -----------------


def test_a_super_admin_cannot_move_an_admin_granting_address_away():
    """Step 1 again, this time attempted by someone who DOES hold the
    capability. Refused because the address grants access: moving it is a
    lockout, and the env var is where the admin list changes."""
    service, repo = build()
    with pytest.raises(InvalidSearchError):
        service.update_user(SUPER, 1, {"email": "parked@example.com"})
    assert repo._users[1].email == SUPER_EMAIL, "the super-admin keeps their address"


def test_a_super_admin_cannot_hand_an_admin_granting_address_to_someone_else():
    """Step 2: the grant direction. Refused even though founder #2's current
    address is perfectly ordinary -- what matters is where it would LAND."""
    service, repo = build()
    with pytest.raises(InvalidSearchError):
        service.update_user(SUPER, 2, {"email": SUPER_EMAIL})
    assert repo._users[2].email == PLAIN_EMAIL


def test_both_directions_are_covered():
    """Guarding only the incoming address would still allow the lockout half;
    guarding only the outgoing one would still allow the grant. This states
    that neither alone would pass."""
    service, _ = build()
    with pytest.raises(InvalidSearchError):
        service.update_user(SUPER, 1, {"email": "x@example.com"})   # moving one AWAY
    with pytest.raises(InvalidSearchError):
        service.update_user(SUPER, 2, {"email": SUPER_EMAIL})        # moving one IN


def test_an_ordinary_email_edit_still_works_for_a_super_admin():
    """The guard is about privileged addresses, not about emails. A support
    request to correct a typo in a founder's address must still be possible."""
    service, repo = build()
    service.update_user(SUPER, 2, {"email": "corrected@example.com"})
    assert repo._users[2].email == "corrected@example.com"


def test_the_check_is_case_insensitive():
    """Email comparison in PanelRegistry.resolve is lowercased, so the guard
    must be too -- otherwise BOSS@goxl.in walks straight past it and resolves
    to super_admin anyway."""
    service, _ = build()
    with pytest.raises(InvalidSearchError):
        service.update_user(SUPER, 2, {"email": SUPER_EMAIL.upper()})


# --- failing closed ---------------------------------------------------------


def test_no_registry_means_no_email_edits(monkeypatch):
    """A privilege boundary that evaporates when a dependency is unwired is not
    a boundary. With no registry the service cannot tell a privileged address
    from an ordinary one, so it refuses both rather than allowing both."""
    service, repo = build(registry=None)
    with pytest.raises(InvalidSearchError):
        service.update_user(SUPER, 2, {"email": "anything@example.com"})
    assert repo._users[2].email == PLAIN_EMAIL


def test_the_guard_does_not_fire_when_no_email_is_being_changed():
    """It must not become a tax on every other edit."""
    service, repo = build(registry=None)      # would refuse an email edit
    service.update_user(SUPER, 1, {"full_name": "Still Fine"})
    assert repo._users[1].full_name == "Still Fine"
