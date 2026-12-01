"""AdminPanelService -- every admin action passes through here.

Two invariants this layer exists to guarantee:

1. **Authorization is checked before the mutation, in the service.** Not in the
   router, not in the UI. A capability check that lives in the endpoint can be
   bypassed by any new caller; one that lives here cannot be bypassed at all.

2. **Every mutation is audited with its before and after.** The audit write happens
   after the change succeeds and is not wrapped in a try/except -- if the audit
   cannot be written the request fails, because an unrecorded admin action is
   exactly the thing this panel exists to prevent.

Note on PATCH: the required capability depends on WHICH fields are being changed,
not on the endpoint. Renaming a user is an Admin-level edit; suspending one is
Super-Admin-only. Deciding that per-field here means a single endpoint can't be used
to smuggle a privileged change through an unprivileged path.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

from app.admin.errors import (
    AdminFounderNotFoundError,
    InvalidPlanTierError,
    InvalidSearchError,
    TeamAccountPlanLockedError,
)
from app.admin.panel_audit import AuditRecorder
from app.admin.rbac import Capability, PanelRole, require
from app.admin.users_models import (
    SortField,
    UserDetail,
    UserFilters,
    UserPage,
    UserStatus,
    UserSummary,
)
from app.admin.users_repository import AdminUserRepository
from app.credits.models import CreditOperation, CreditTransaction
from app.credits.service import CreditService

MAX_PAGE_SIZE = 100

# Which capability each PATCH field demands.
_FIELD_CAPABILITY: dict[str, Capability] = {
    "full_name": Capability.EDIT_USER_PROFILE,
    # NOT EDIT_USER_PROFILE: admin roles are resolved by email, so changing one
    # is changing a role. See Capability.EDIT_USER_EMAIL.
    "email": Capability.EDIT_USER_EMAIL,
    "phone": Capability.EDIT_USER_PROFILE,
    "business_name": Capability.EDIT_USER_PROFILE,
    "admin_notes": Capability.EDIT_USER_PROFILE,
    "status": Capability.SUSPEND_USER,        # activate/deactivate/suspend/ban
    "role": Capability.CHANGE_USER_ROLE,
    "plan_type": Capability.MODIFY_SUBSCRIPTION,
}


def _check_chat_read_reason(reason: str | None) -> None:
    """RC-10: a raw-chat read states why. Enforced once the admin frontend
    sends the reason (ADMIN_REQUIRE_CHAT_READ_REASON); recorded whenever given."""
    from app.core.config import settings
    if settings.ADMIN_REQUIRE_CHAT_READ_REASON and len((reason or "").strip()) < 10:
        raise InvalidSearchError("reading a conversation needs a reason (X-Admin-Reason, "
                                 "at least 10 characters)")


class AdminPanelService:
    def __init__(
        self,
        users: AdminUserRepository,
        *,
        credits: CreditService,
        audit: AuditRecorder,
        clock: Callable[[], datetime] | None = None,
        conversations=None,
        report_regenerator: Callable[[int], dict] | None = None,
        privacy=None,
        feedback=None,
        health=None,
        admin_registry=None,
    ):
        self.users = users
        self.credits = credits
        self.audit = audit
        # The email -> PanelRole allowlist, so this layer can tell whether an
        # address grants admin access. NOT optional in the way the collaborators
        # below are: _guard_admin_identity refuses every email edit when it is
        # missing rather than waving them through, because a privilege boundary
        # that disappears when a dependency is unwired is not a boundary.
        self.admin_registry = admin_registry
        # Optional collaborators -- the panel works without them; the endpoints that
        # need them report that they are unconfigured rather than failing obscurely.
        self.conversations = conversations
        self.report_regenerator = report_regenerator
        self.privacy = privacy  # PrivacyRepository -- backs cancel_pending_deletion
        self.feedback = feedback  # FeedbackReadRepository -- backs list_feedback/feedback_stats
        # HealthChecker -- backs system_health. Read-only: the panel page never
        # sends an alert itself, that side effect lives only in the scheduled
        # /internal/jobs/check-health path (see that router's docstring) --
        # a GET an admin loads to look at the page should not also page someone.
        self.health = health
        self._now = clock or (lambda: datetime.now(timezone.utc))

    # --- reads ------------------------------------------------------------

    def list_users(self, admin, *, filters: UserFilters | None = None, page: int = 1,
                   page_size: int = 25, sort_by: SortField = SortField.CREATED_AT,
                   descending: bool = True) -> UserPage:
        require(admin.role, Capability.VIEW_USERS)
        page = max(1, page)
        page_size = max(1, min(page_size, MAX_PAGE_SIZE))
        return self.users.search(filters or UserFilters(), page=page, page_size=page_size,
                                 sort_by=sort_by, descending=descending)

    def audit_read(self, admin, *, action: str, resource: str, target_user_id: int | None,
                   reason: str | None = None, ip_address: str | None = None) -> None:
        """One admin_audit_log row for a read of ONE founder's data (D-105).

        Ids and the admin's reason only -- never what was read. Written before
        the data is returned and, like every audit write here, an audit
        failure fails the read: an unaudited read of a founder's data is the
        thing this exists to prevent.
        """
        self.audit.record(admin=admin, action=action, resource=resource,
                          target_user_id=target_user_id, ip_address=ip_address,
                          reason=(reason or None) and reason.strip()[:500])

    def get_user(self, admin, founder_id: int, *, reason: str | None = None,
                 ip_address: str | None = None) -> UserDetail:
        require(admin.role, Capability.VIEW_USERS)
        detail = self.users.get_detail(founder_id)
        if detail is None:
            raise AdminFounderNotFoundError(founder_id)
        self.audit_read(admin, action="user.view", resource=f"founder:{founder_id}",
                        target_user_id=founder_id, reason=reason, ip_address=ip_address)
        return detail

    def system_health(self, admin):
        """Admin Panel proposal Phase 3: the Health page -- database, AI
        provider, report engine, storage, error rate, green/amber/red.

        Same read tier as dashboard_metrics: operational status, not
        per-founder data, so Support reads it too -- "if the database breaks,
        we find out from a customer" was the whole point of this gap, and
        that includes Support, who are the ones actually talking to the
        customer first.
        """
        require(admin.role, Capability.VIEW_USERS)
        if self.health is None:
            raise InvalidSearchError("health checks are not configured")
        return self.health.check()

    # --- user mutations ---------------------------------------------------

    def _guard_admin_identity(self, before: UserSummary, changes: dict[str, Any]) -> None:
        """Refuse to move an address that grants admin access.

        THE ESCALATION THIS CLOSES. Admin roles are resolved by email
        (api/v1/admin/panel_dependencies.py::get_panel_admin reads
        GOXL_ADMIN_PANEL_USERS), and founders.email is UNIQUE. So anyone who may
        edit emails can run two audited PATCHes -- move the super-admin's
        address onto some other founder, then take the freed address for
        themselves -- and hold every capability on the next request. The first
        PATCH also strips the real super-admin, so it is a lockout as well as an
        escalation.

        Raising the capability to EDIT_USER_EMAIL stops an `admin` reaching this
        at all. This check is the second, independent half, and it binds EVERY
        role including super_admin: granting access is the env var's job, and a
        super-admin shuffling another super-admin's address through the user
        panel is a lateral move nothing here needs to support. If the panel's
        admin list is to change, GOXL_ADMIN_PANEL_USERS is where it changes.

        Both directions are refused. Moving an admin address AWAY (`before`)
        removes someone's access; moving one IN (`changes`) grants it. Checking
        only the second would leave the lockout half of the attack open, and
        checking only the first would leave the grant.

        FAILS CLOSED. No registry wired means this cannot tell an ordinary
        address from a privileged one, so no email edit is allowed at all -- a
        boundary that evaporates when a dependency is missing is not a boundary.
        """
        if "email" not in changes:
            return
        if self.admin_registry is None:
            raise InvalidSearchError(
                "email cannot be changed: the admin allowlist is not available "
                "to check it against"
            )
        new_email = changes["email"]
        if self.admin_registry.resolve(before.email) or self.admin_registry.resolve(new_email):
            raise InvalidSearchError(
                "that address grants admin access, so it cannot be changed here -- "
                "edit GOXL_ADMIN_PANEL_USERS instead"
            )

    def update_user(self, admin, founder_id: int, changes: dict[str, Any], *,
                    ip: str | None = None) -> UserSummary:
        """Apply a partial update. Each field is authorized independently."""
        if not changes:
            return self._require_user(founder_id)

        for field in changes:
            capability = _FIELD_CAPABILITY.get(field)
            if capability is None:
                # Unknown field -> refuse rather than silently drop, so a caller is
                # never told "updated" about something that was ignored.
                raise InvalidSearchError(f"field '{field}' is not updatable")
            require(admin.role, capability)

        before = self._require_user(founder_id)
        self._guard_admin_identity(before, changes)
        after = self.users.update_fields(founder_id, changes, at=self._now())
        self.audit.record(
            admin=admin, action="user.update", resource=f"founder:{founder_id}",
            target_user_id=founder_id, ip_address=ip,
            old_value={k: _plain(getattr(before, k, None)) for k in changes},
            new_value={k: _plain(v) for k, v in changes.items()},
        )
        return after

    def set_status(self, admin, founder_id: int, status: UserStatus, *,
                   reason: str | None = None, ip: str | None = None) -> UserSummary:
        require(admin.role, Capability.SUSPEND_USER)
        before = self._require_user(founder_id)
        after = self.users.update_fields(founder_id, {"status": status}, at=self._now())
        self.audit.record(
            admin=admin, action=f"user.{status.value}", resource=f"founder:{founder_id}",
            target_user_id=founder_id, ip_address=ip, reason=reason,
            old_value=before.status.value, new_value=status.value)
        return after

    def set_plan(self, admin, founder_id: int, tier: str, *, reason: str,
                 ip: str | None = None) -> UserSummary:
        """Put a founder on a plan by hand.

        This exists because there was no way to do it at all. A founder whose
        payment captured but whose grant did not land -- see the plan_tier
        regression in app/payments -- could not be put right from the panel:
        the profile PATCH forbids unknown fields and never carried plan_type,
        so the only route was a hand-written SQL statement against production.

        Deliberately its own action rather than a field on the profile update:
        granting a plan is a subscription decision, so it sits behind
        MODIFY_SUBSCRIPTION with the rest of them, and `reason` is REQUIRED --
        an unexplained plan change is the one an auditor asks about later. The
        tier is validated against the catalog here, so a typo cannot write a
        plan_type nothing in the product recognises.
        """
        require(admin.role, Capability.MODIFY_SUBSCRIPTION)
        from app.plans.catalog import PLANS, PlanTier      # local: catalog is not a panel concern
        try:
            plan_tier = PlanTier(tier)
        except ValueError as exc:
            raise InvalidPlanTierError(tier) from exc
        if plan_tier not in PLANS:
            raise InvalidPlanTierError(tier)

        before = self._require_user(founder_id)
        from app.plans.team import TEAM_TIER, is_team_email
        if is_team_email(before.email) and plan_tier.value != TEAM_TIER:
            raise TeamAccountPlanLockedError(before.email)
        after = self.users.update_fields(founder_id, {"plan_type": plan_tier.value},
                                         at=self._now())
        self._start_plan_credits(founder_id, plan_tier)
        # No subscription row is written. One would be a payment record for a
        # payment that did not happen this way, and the panel already shows the
        # real ones. What changed is the founder's access, and that is audited.
        self.audit.record(
            admin=admin, action="user.set_plan", resource=f"founder:{founder_id}",
            target_user_id=founder_id, ip_address=ip, reason=reason,
            old_value=before.plan_type, new_value=plan_tier.value)
        return after

    def reset_diagnosis(self, admin, founder_id: int, *, ip: str | None = None) -> int:
        require(admin.role, Capability.RESET_DIAGNOSIS)
        self._require_user(founder_id)
        affected = self.users.reset_diagnosis(founder_id)
        self.audit.record(admin=admin, action="user.reset_diagnosis",
                          resource=f"founder:{founder_id}", target_user_id=founder_id,
                          ip_address=ip, new_value={"rows_affected": affected})
        return affected

    def reset_onboarding(self, admin, founder_id: int, *, ip: str | None = None) -> int:
        """Send a founder back through onboarding.

        Separate from reset_diagnosis on purpose: correcting answers and
        throwing away a report are different decisions, and an admin should be
        able to make the first without making the second.
        """
        require(admin.role, Capability.RESET_ONBOARDING)
        self._require_user(founder_id)
        affected = self.users.reset_onboarding(founder_id)
        self.audit.record(admin=admin, action="user.reset_onboarding",
                          resource=f"founder:{founder_id}", target_user_id=founder_id,
                          ip_address=ip, new_value={"rows_affected": affected})
        return affected

    def reset_conversations(self, admin, founder_id: int, *, ip: str | None = None) -> int:
        require(admin.role, Capability.RESET_CONVERSATIONS)
        self._require_user(founder_id)
        affected = self.users.reset_conversations(founder_id)
        self.audit.record(admin=admin, action="user.reset_conversations",
                          resource=f"founder:{founder_id}", target_user_id=founder_id,
                          ip_address=ip, new_value={"rows_affected": affected})
        return affected

    def cancel_pending_deletion(self, admin, founder_id: int, *, reason: str,
                                ip: str | None = None):
        """Clear a founder's scheduled erasure before the sweep runs.

        The one case this exists for: a Supabase-webhook-triggered deletion,
        where the founder structurally cannot log back in to cancel it
        themselves (their identity is already gone) and their only recourse
        is contacting support out-of-band. `reason` is required (not
        optional, unlike most audited actions here) because reversing an
        erasure request is exactly the kind of action that needs a human
        explanation on the record, not just a timestamp.
        """
        require(admin.role, Capability.CANCEL_DELETION)
        if self.privacy is None:
            raise InvalidSearchError("deletion cancellation is not configured")
        self._require_user(founder_id)
        state = self.privacy.cancel_deletion(founder_id)
        self.audit.record(
            admin=admin, action="user.cancel_deletion", resource=f"founder:{founder_id}",
            target_user_id=founder_id, ip_address=ip, reason=reason,
            old_value="deletion_pending", new_value="cancelled",
        )
        return state

    # --- privacy requests (DSAR fulfilment) --------------------------------

    def list_privacy_requests(self, admin, *, status: str | None = None,
                              limit: int = 50, offset: int = 0):
        """The review queue behind the Privacy Center's "Request"-type actions
        (view_data, correct_data, etc.). Read-only -- same tier as VIEW_USERS,
        since this is what makes those requests visible to anyone at all."""
        require(admin.role, Capability.VIEW_USERS)
        if self.privacy is None:
            raise InvalidSearchError("privacy request review is not configured")
        return self.privacy.list_all_requests(status=status, limit=limit, offset=offset)

    def resolve_privacy_request(self, admin, request_id: int, *, status: str,
                                processing_notes: str | None = None,
                                rejection_reason: str | None = None,
                                ip: str | None = None):
        """Move a queued request to in_progress/completed/rejected.

        Before this existed, every "View data summary" / "Request data
        correction" click created a privacy_requests row that could never be
        marked done by anything in the codebase -- this is that missing path.
        """
        require(admin.role, Capability.MANAGE_PRIVACY_REQUESTS)
        if self.privacy is None:
            raise InvalidSearchError("privacy request review is not configured")
        before = None
        for r in self.privacy.list_all_requests(limit=1000):
            if r.request_id == request_id:
                before = r
                break
        updated = self.privacy.resolve_request(
            request_id, status=status, processed_by=admin.email,
            processing_notes=processing_notes, rejection_reason=rejection_reason,
            at=self._now(),
        )
        self.audit.record(
            admin=admin, action="privacy_request.resolve",
            resource=f"privacy_request:{request_id}",
            target_user_id=updated.founder_id, ip_address=ip,
            old_value=before.status if before else None, new_value=status,
        )

        # Tell the founder their request moved. They asked us to do something
        # to their own data and were given a 30-day promise -- being told when
        # it is done is the other half of that promise. `rejection_reason` is
        # already required by the endpoint, so a refusal always explains itself.
        _notify_privacy_status(updated, status, rejection_reason)
        return updated

    def delete_user(self, admin, founder_id: int, *, reason: str | None = None,
                    ip: str | None = None) -> UserSummary:
        """Soft-delete by banning. A hard DELETE is deliberately not offered here:
        it would cascade across ~100 tables irreversibly from a single HTTP call,
        and erasure already has a governed path in the Privacy Center."""
        require(admin.role, Capability.DELETE_USER)
        before = self._require_user(founder_id)
        after = self.users.update_fields(founder_id, {"status": UserStatus.BANNED},
                                         at=self._now())
        self.audit.record(admin=admin, action="user.delete", resource=f"founder:{founder_id}",
                          target_user_id=founder_id, ip_address=ip, reason=reason,
                          old_value=before.status.value, new_value=UserStatus.BANNED.value)
        return after

    # --- credits ----------------------------------------------------------

    def _start_plan_credits(self, founder_id: int, tier) -> None:
        """Give an admin-assigned plan the credits it includes, and a period.

        An admin-set plan wrote `founders.plan_type` and nothing else -- so a
        founder put on Pro by the panel had the Pro gates but none of the 240
        credits a month Pro includes, and `402 Out of credits` the moment their
        signup grant expired. That is how a paying teammate ends up being told
        their free trial ended.

        No-ops for the free tier, whose signup grant is one-time by design.

        Never raises: the plan change is already written and audited, and a
        credit grant that fails must not undo it. Logged loudly instead -- the
        founder is on the right plan and short of credits until someone tops
        them up, which is recoverable; losing the plan is not.
        """
        # Local import, same as set_plan above: the catalog is not a panel concern.
        from app.plans.catalog import PLANS, PlanTier

        from app.core.logger import error_fields, logger

        try:
            plan = PLANS[PlanTier(tier)]
        except (KeyError, ValueError):
            return
        try:
            self.credits.start_plan_period(founder_id, plan.monthly_credits)
        except Exception as exc:  # noqa: BLE001 -- the plan grant must stand
            logger.error("admin: plan set but credit period not started",
                         extra={"founder_id": founder_id, "plan": str(tier),
                                **error_fields(exc)})

    def adjust_credits(self, admin, founder_id: int, *, operation: CreditOperation,
                       amount: int, reason: str, ip: str | None = None) -> CreditTransaction:
        """Super Admin only -- enforced here, so no route can grant it by omission."""
        require(admin.role, Capability.TRANSFER_CREDITS)
        self._require_user(founder_id)
        tx = self.credits.adjust(founder_id, admin_id=admin.admin_id, operation=operation,
                                 amount=amount, reason=reason)
        self.audit.record(
            admin=admin, action=f"credits.{operation.value}",
            resource=f"founder:{founder_id}", target_user_id=founder_id, ip_address=ip,
            reason=reason, old_value={"balance": tx.balance_before},
            new_value={"balance": tx.balance_after, "delta": tx.amount,
                       "transaction_id": tx.id})
        return tx

    def list_credit_transactions(self, admin, founder_id: int, *, limit: int = 50,
                                 offset: int = 0):
        require(admin.role, Capability.VIEW_USERS)
        return self.credits.list_transactions(founder_id, limit=limit, offset=offset)

    # --- bulk credits ------------------------------------------------------

    def bulk_adjust_credits(self, admin, *, operation: CreditOperation, amount: int,
                            reason: str, founder_ids: list[int] | None = None,
                            filters: UserFilters | None = None,
                            dry_run: bool = False, ip: str | None = None) -> dict:
        """Apply one credit operation to a cohort.

        Target either an explicit `founder_ids` list or everyone matching `filters`
        (e.g. all Pro users). Exactly one must be given -- accepting both invites a
        silent mismatch between what the admin previewed and what ran.

        **Per-user isolation.** Each founder is adjusted in its own transaction, and
        a failure for one (say, REMOVE below zero) is recorded and skipped rather
        than aborting the run. One rolled-back batch of 500 because user #312 was
        short 5 credits would be worse than applying the other 499 and reporting the
        one that failed.

        **dry_run** resolves the cohort and returns it without writing anything, so
        "grant 100 to all Pro users" can be checked before it is irreversible.
        """
        require(admin.role, Capability.TRANSFER_CREDITS)

        if (founder_ids is None) == (filters is None):
            raise InvalidSearchError("provide exactly one of founder_ids or filters")

        if founder_ids is not None:
            targets = list(dict.fromkeys(founder_ids))       # de-dupe, keep order
        else:
            targets, page = [], 1
            while True:
                # Page through so a large cohort isn't capped by MAX_PAGE_SIZE.
                batch = self.users.search(filters, page=page, page_size=MAX_PAGE_SIZE,
                                          sort_by=SortField.CREATED_AT, descending=False)
                targets.extend(u.founder_id for u in batch.items)
                if page >= batch.pages or not batch.items:
                    break
                page += 1

        if dry_run:
            return {"dry_run": True, "matched": len(targets), "founder_ids": targets,
                    "operation": operation.value, "amount": amount}

        applied, failed = [], []
        for fid in targets:
            try:
                tx = self.credits.adjust(fid, admin_id=admin.admin_id, operation=operation,
                                         amount=amount, reason=reason)
                applied.append({"founder_id": fid, "balance_after": tx.balance_after,
                                "transaction_id": tx.id})
            except Exception as exc:                          # noqa: BLE001 - reported, not hidden
                failed.append({"founder_id": fid, "error": str(exc)})

        # One audit row for the batch, carrying the counts and the reason. Each
        # individual movement already has its own immutable ledger row.
        self.audit.record(
            admin=admin, action=f"credits.bulk_{operation.value}",
            resource=f"cohort:{len(targets)}", ip_address=ip, reason=reason,
            result="success" if not failed else "partial",
            new_value={"operation": operation.value, "amount": amount,
                       "targeted": len(targets), "applied": len(applied),
                       "failed": len(failed)})

        return {"dry_run": False, "targeted": len(targets), "applied": applied,
                "failed": failed, "succeeded": len(applied), "failure_count": len(failed)}

    # --- subscription ------------------------------------------------------

    def update_subscription(self, admin, founder_id: int, *, plan: str | None = None,
                            expires_at: datetime | None = None,
                            monthly_credits: int | None = None,
                            bonus_credits: int | None = None,
                            ip: str | None = None) -> dict:
        """Change plan/expiry and optionally grant credits.

        Credit grants route through the ledger rather than writing a balance, so a
        subscription change leaves the same auditable trail as a manual adjustment.
        """
        require(admin.role, Capability.MODIFY_SUBSCRIPTION)
        before = self._require_user(founder_id)

        changed: dict[str, Any] = {}
        if plan is not None:
            self.users.update_fields(founder_id, {"plan_type": plan}, at=self._now())
            # Only when the admin has NOT named a figure in the same call. They
            # did the arithmetic deliberately; adding the plan's allowance on
            # top would quietly hand out more than was asked for, and the
            # number in the audit log would not be the number granted.
            if monthly_credits is None:
                self._start_plan_credits(founder_id, plan)
            changed["plan"] = plan
        if expires_at is not None:
            # Report whether it actually landed -- a founder with no subscription row
            # has nothing to update, and claiming otherwise would be a lie in the log.
            written = self.users.set_subscription_expiry(founder_id, expires_at)
            changed["expires_at"] = {"value": expires_at.isoformat(), "applied": written}

        for label, value, op in (("monthly_credits", monthly_credits, CreditOperation.ADD),
                                 ("bonus_credits", bonus_credits, CreditOperation.BONUS)):
            if value:
                require(admin.role, Capability.TRANSFER_CREDITS)
                tx = self.credits.adjust(founder_id, admin_id=admin.admin_id, operation=op,
                                         amount=value, reason=f"Subscription {label} grant")
                changed[label] = {"granted": value, "balance_after": tx.balance_after}

        self.audit.record(admin=admin, action="subscription.update",
                          resource=f"founder:{founder_id}", target_user_id=founder_id,
                          ip_address=ip,
                          old_value={"plan": before.plan_type,
                                     "balance": before.credits_balance},
                          new_value=changed)
        return {"founder_id": founder_id, "changes": changed}

    # --- conversation viewer (read-only) -----------------------------------

    def list_conversations(self, admin, founder_id: int, *, limit: int = 50,
                           offset: int = 0, reason: str | None = None,
                           ip_address: str | None = None):
        require(admin.role, Capability.VIEW_CHATS)
        _check_chat_read_reason(reason)
        self._require_user(founder_id)
        self.audit_read(admin, action="chat.list", resource=f"founder:{founder_id}",
                        target_user_id=founder_id, reason=reason, ip_address=ip_address)
        return self.conversations.list_for_founder(founder_id, limit=limit, offset=offset)

    def view_conversation(self, admin, conversation_id: str, *, reason: str | None = None,
                          ip_address: str | None = None):
        """Read a conversation's messages.

        Support holds VIEW_CHATS and can read this. There is deliberately no write
        counterpart anywhere in this service -- the requirement is that support can
        view but never edit, and the safest way to guarantee that is to not build
        the mutation at all rather than to guard one.
        """
        require(admin.role, Capability.VIEW_CHATS)
        _check_chat_read_reason(reason)
        view = self.conversations.get_with_messages(conversation_id)
        if view is not None:
            self.audit_read(admin, action="chat.view", resource=f"conversation:{conversation_id}",
                            target_user_id=view.founder_id, reason=reason,
                            ip_address=ip_address)
        return view

    # --- feedback (read-only) -----------------------------------------------

    def list_feedback(self, admin, *, feedback_type: str | None = None,
                      limit: int = 50, offset: int = 0):
        """Star ratings and written notes, newest first -- every founder
        submission previously landed in founder_feedback with no admin-visible
        read path at all (the older GET /admin/feedback route existed but was
        wired to an in-memory stub, live-verified to return nothing even with
        real rows in the database). This is the real one."""
        require(admin.role, Capability.VIEW_FEEDBACK)
        if self.feedback is None:
            raise InvalidSearchError("feedback review is not configured")
        return self.feedback.list_feedback(feedback_type=feedback_type, limit=limit, offset=offset)

    def feedback_stats(self, admin, *, feedback_type: str | None = None):
        """Aggregate counts (total, how many carry a rating, average rating,
        breakdown by type) over the same filter list_feedback uses."""
        require(admin.role, Capability.VIEW_FEEDBACK)
        if self.feedback is None:
            raise InvalidSearchError("feedback review is not configured")
        return self.feedback.stats(feedback_type=feedback_type)

    # --- report regeneration ------------------------------------------------

    def regenerate_report(self, admin, founder_id: int, *, reason: str | None = None,
                          ip: str | None = None) -> dict:
        """Re-run report generation for a founder (after a prompt/model change).

        The generator is injected rather than imported, so this module stays
        decoupled from report internals and the action is testable offline.
        """
        require(admin.role, Capability.RESET_DIAGNOSIS)
        self._require_user(founder_id)
        if self.report_regenerator is None:
            raise InvalidSearchError("report regeneration is not configured")

        result = self.report_regenerator(founder_id)
        self.audit.record(admin=admin, action="report.regenerate",
                          resource=f"founder:{founder_id}", target_user_id=founder_id,
                          ip_address=ip, reason=reason, new_value=result)
        return {"founder_id": founder_id, "result": result}

    # --- audit -------------------------------------------------------------

    def list_audit(self, admin, *, limit: int = 100, offset: int = 0,
                   target_user_id: int | None = None, action: str | None = None):
        require(admin.role, Capability.VIEW_AUDIT)
        return self.audit.repository.list(limit=limit, offset=offset,
                                          target_user_id=target_user_id, action=action)

    # --- internals ---------------------------------------------------------

    def _require_user(self, founder_id: int) -> UserSummary:
        user = self.users.get_summary(founder_id)
        if user is None:
            raise AdminFounderNotFoundError(founder_id)
        return user


def _plain(value):
    return value.value if hasattr(value, "value") else value


def _notify_privacy_status(request, status: str, rejection_reason: str | None) -> None:
    """Bell notification for a privacy-request status change. Never raises.

    Imported and sessioned inside the function: panel_service is constructed
    with repositories rather than a Session, and a notification must never be
    the reason an admin's resolve fails.
    """
    if status not in ("in_progress", "completed", "rejected"):
        return
    try:
        from app.db.session import SessionLocal, set_admin_rls_context
        from app.notifications import notify

        titles = {
            "in_progress": "We are working on your request",
            "completed": "Your request is done",
            "rejected": "We could not action your request",
        }
        bodies = {
            "in_progress": "Someone has picked up your privacy request.",
            "completed": "Your privacy request has been completed.",
            "rejected": (rejection_reason or "").strip()
                        or "Please contact us if you would like to discuss it.",
        }
        db = SessionLocal()
        try:
            db.begin()
            set_admin_rls_context(db)
            notify(
                db, founder_id=request.founder_id, type="privacy_request_updated",
                title=titles[status], body=bodies[status],
                action_url="/app/profile",
                dedup_key=f"privacy_request_updated:{request.request_id}:{status}",
            )
        finally:
            db.close()
    except Exception:
        from app.core.logger import logger
        logger.warning("privacy status notification failed", exc_info=True)
