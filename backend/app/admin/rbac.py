"""Role-based access control for the Admin Panel.

Three roles, one explicit capability matrix. Authorization is decided *here* and
enforced in the endpoint dependency -- never in the frontend. The UI hiding a button
is a usability nicety; the only thing that actually stops an action is this module.

Why a matrix instead of rank comparison: the existing Phase 12 roles were a simple
ladder (read_only < operator < admin), which works when every permission nests. The
requested roles do NOT nest cleanly -- Support may view chats while Admin's listed
duties don't mention it, and only Super Admin may touch credits regardless of how
"senior" another role looks. An explicit matrix states each answer rather than
inferring it from an ordering that doesn't hold.

Fails closed twice over: an unknown role has no capability set, and an unknown
capability is not granted to anybody.
"""

from __future__ import annotations

from enum import Enum

from app.admin.errors import AdminForbiddenError


class PanelRole(str, Enum):
    SUPER_ADMIN = "super_admin"
    ADMIN = "admin"
    SUPPORT = "support"


class Capability(str, Enum):
    # --- read -----------------------------------------------------------
    VIEW_USERS = "view_users"
    VIEW_REPORTS = "view_reports"
    VIEW_CHATS = "view_chats"
    VIEW_AUDIT = "view_audit"
    VIEW_FEEDBACK = "view_feedback"
    # --- admin-level mutations ------------------------------------------
    EDIT_USER_PROFILE = "edit_user_profile"
    # Separate from EDIT_USER_PROFILE because an email address is not profile
    # data here -- it is the KEY ADMIN ROLES ARE RESOLVED BY. get_panel_admin
    # (api/v1/admin/panel_dependencies.py) looks up founders.email in the
    # GOXL_ADMIN_PANEL_USERS allowlist, and founders.email is UNIQUE, so an
    # admin who may edit any founder's email can move a super-admin's address
    # off its owner and onto themselves: two audited PATCHes, and they hold
    # every capability. Editing an email is therefore a role change, and is
    # priced like one. AdminPanelService._guard_admin_identity refuses the
    # specific addresses that grant access outright, whatever the role.
    EDIT_USER_EMAIL = "edit_user_email"
    RESET_DIAGNOSIS = "reset_diagnosis"
    RESET_CONVERSATIONS = "reset_conversations"
    # Sends a founder back through onboarding. Same admin tier as the two
    # above: it clears answers the founder can simply give again, and it
    # destroys nothing they cannot recreate by answering eleven questions.
    RESET_ONBOARDING = "reset_onboarding"
    # Recovery, not destruction -- same admin tier as the other "undo" actions
    # above, not the super-admin-only DELETE_USER below. A founder whose
    # Supabase identity was deleted by mistake (or a compromised account) has
    # no way to log back in and cancel their own pending erasure; this is the
    # only path back for them, so it deliberately is NOT locked behind the
    # same tier as actions that destroy data.
    CANCEL_DELETION = "cancel_deletion"
    # DSAR fulfilment ("View data summary", "Request data correction", etc. from
    # the Privacy Center) -- same admin tier as CANCEL_DELETION: it resolves a
    # founder-initiated data-rights request, not routine account admin.
    MANAGE_PRIVACY_REQUESTS = "manage_privacy_requests"
    # Confirming or declining a founder's discovery-call request. Support tier
    # as well as admin, deliberately: a call request is a scheduling decision
    # about the team's own diary, not account administration, and the people who
    # answer founders are the people who know whether the slot works.
    MANAGE_DISCOVERY_CALLS = "manage_discovery_calls"
    # Approving or rejecting a waitlist registration. Admin tier, not
    # super-admin: the whole point of the queue is that the people who read it
    # every day can clear it. Approving is still the act that creates a login,
    # so it stays above Support, who can see the queue (VIEW_USERS) without
    # being able to answer it. The 300-place cap is the one thing only a super
    # admin may cross -- enforced in services/waitlist.py by role, not by a
    # separate capability, because it is the same action at a different limit.
    MANAGE_WAITLIST = "manage_waitlist"
    # --- super-admin-only mutations -------------------------------------
    # Opening slots: deciding how many people the product lets in, and letting
    # the front of the queue in automatically. Kept above MANAGE_WAITLIST
    # deliberately -- approving one person is the daily work of reading the
    # queue, while raising the ceiling is a decision about the size of the
    # phase, and it was already super-admin territory (crossing the cap is).
    # It is also the one action here that creates many logins and sends many
    # emails from a single click.
    OPEN_WAITLIST_SLOTS = "open_waitlist_slots"
    TRANSFER_CREDITS = "transfer_credits"
    MODIFY_SUBSCRIPTION = "modify_subscription"
    SUSPEND_USER = "suspend_user"
    DELETE_USER = "delete_user"
    CHANGE_USER_ROLE = "change_user_role"
    SYSTEM_SETTINGS = "system_settings"


_SUPPORT: frozenset[Capability] = frozenset({
    Capability.VIEW_USERS,
    Capability.VIEW_REPORTS,
    Capability.VIEW_CHATS,
    Capability.VIEW_FEEDBACK,
    Capability.MANAGE_DISCOVERY_CALLS,
})

_ADMIN: frozenset[Capability] = frozenset({
    Capability.VIEW_USERS,
    Capability.VIEW_REPORTS,
    Capability.VIEW_AUDIT,
    Capability.VIEW_FEEDBACK,
    Capability.EDIT_USER_PROFILE,
    Capability.RESET_DIAGNOSIS,
    Capability.RESET_CONVERSATIONS,
    Capability.RESET_ONBOARDING,
    Capability.CANCEL_DELETION,
    Capability.MANAGE_PRIVACY_REQUESTS,
    Capability.MANAGE_DISCOVERY_CALLS,
    Capability.MANAGE_WAITLIST,
})

# Super Admin holds every capability -- stated as "all of them" so a capability
# added later is automatically granted here and nowhere else by default.
_SUPER_ADMIN: frozenset[Capability] = frozenset(Capability)

CAPABILITIES: dict[PanelRole, frozenset[Capability]] = {
    PanelRole.SUPPORT: _SUPPORT,
    PanelRole.ADMIN: _ADMIN,
    PanelRole.SUPER_ADMIN: _SUPER_ADMIN,
}


def has_capability(role: PanelRole | None, capability: Capability) -> bool:
    """Never raises -- use for shaping a response (e.g. telling the UI what to show)."""
    if role is None:
        return False
    return capability in CAPABILITIES.get(role, frozenset())


def require(role: PanelRole | None, capability: Capability) -> None:
    """Enforce a capability. Raises AdminForbiddenError (403) when absent."""
    if not has_capability(role, capability):
        raise AdminForbiddenError(role.value if role else "anonymous", capability.value)


def capabilities_for(role: PanelRole | None) -> list[str]:
    """The role's capabilities, sorted -- returned to the UI so it can hide controls
    the backend would reject anyway."""
    if role is None:
        return []
    return sorted(c.value for c in CAPABILITIES.get(role, frozenset()))
