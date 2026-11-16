"""Plans & entitlements endpoints.

    GET  /plans                  public catalog (pricing page reads this)
    GET  /plans/me               the signed-in founder's limits and usage
    GET  /plans/me/features/{f}  single feature check
    GET  /plans/me/call-quote    what booking a call costs right now

The catalog is served from the backend rather than duplicated in the frontend so
the pricing page and the enforcement gate can never disagree about what a plan
includes.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_founder_record
from app.api.v1.diagnosis.repository import DiagnosisRepository
from app.db.session import get_db
from app.api.v1.plans.dependencies import _plan_context, get_entitlement_service
from app.models import Founder
from app.core.config import settings
from app.plans.catalog import (
    CALL_PRICE_INR,
    TOKENS_PER_CREDIT,
    TOPUP_CREDITS,
    TOPUP_PRICE_INR,
    Feature,
    all_plans,
    sold_plans,
    get_plan,
)

router = APIRouter(prefix="/plans", tags=["plans"])


@router.get("", response_model=dict, summary="Public plan catalog")
def catalog() -> dict:
    """Unauthenticated: the pricing page needs this before anyone signs in."""
    return {
        "tokens_per_credit": TOKENS_PER_CREDIT,
        "call_price_inr": CALL_PRICE_INR,
        "call_duration_minutes": settings.DISCOVERY_CALL_DURATION_MINUTES,
        "topup": {"credits": TOPUP_CREDITS, "price_inr": TOPUP_PRICE_INR},
        "plans": [
            {
                "tier": p.tier.value,
                "name": p.name,
                "price_inr": p.price_inr,
                # `mrp_inr` is only ever sent when it is a real saving. Sending
                # it unconditionally would let the pricing page render a
                # crossed-out number equal to the price -- a false discount
                # claim, decided here rather than in each surface that renders it.
                "mrp_inr": p.mrp_inr if p.has_offer else None,
                "tagline": p.tagline,
                "monthly_credits": p.monthly_credits,
                "signup_credits": p.signup_credits,
                "weekly_token_limit": p.weekly_token_limit,
                # Legacy key, same number. A browser still running the
                # pre-weekly bundle reads this one; drop it once no deployed
                # frontend asks for it.
                "daily_token_limit": p.weekly_token_limit,
                "free_calls_per_month": p.free_calls_per_month,
                "features": sorted(f.value for f in p.features),
                "is_paid": p.is_paid,
                # One-time vs monthly is a fact about the plan, decided here,
                # so the pricing page cannot label a single purchase "/mo".
                "one_time": p.one_time,
            }
            for p in sold_plans()
        ],
    }


#: How close to the end the UI should start warning. Server-side so the warning
#: window is one decision, not one per surface that renders it.
TRIAL_WARNING_DAYS = 3


def _trial_status(expires_at, tier=None) -> dict | None:
    """The founder's trial position, or None when they are not on one.

    Returned by the server rather than derived in the browser: `days_remaining`
    from a client clock is wrong for anyone whose device time is off or who is not
    in UTC, and "your trial ends in 3 days" appearing a day early is exactly the
    kind of thing that reads as a billing bug.

    `has_expired` is deliberate as well -- an expired trial and a spent balance
    both show 0 credits, and the frontend cannot tell them apart from the number.

    A PAID PLAN IS NEVER ON A TRIAL, whatever the date says. The date is
    `founders.credits_expires_at`, which is not a trial field at all: it is the
    monthly credit period end, stamped `add_month(now)` every time credits are
    granted (credits/expiry.py), so every founder carries one -- subscribers
    included. Read as a trial it says a paying founder's trial expired the
    moment their credit month lapsed, and AllyChat renders exactly that:

        Free trial ended - upgrade to keep chatting

    shown on 2026-10-13 to a founder whose own billing page read "Ally Pro,
    your subscription is active" with 8,000 tokens a day untouched. Telling a
    paying customer to upgrade is the worst direction for this to be wrong in.

    Scoped to the tier rather than rewired onto `subscriptions.status`: the
    free tier's credit period genuinely IS the end of their free allowance, so
    that reading stays. Only the paid case was wrong.
    """
    if expires_at is None:
        return None                      # anything unstamped
    if tier is not None and get_plan(tier).is_paid:
        return None                      # paying: a credit cycle, not a trial
    now = datetime.now(timezone.utc)
    # Ceiling, not floor: with 0.4 days left a founder has "1 day", not "0 days"
    # while still being able to use the product.
    seconds = (expires_at - now).total_seconds()
    days_remaining = max(0, math.ceil(seconds / 86_400))
    return {
        "expires_at": expires_at.isoformat(),
        "days_remaining": days_remaining,
        "has_expired": seconds <= 0,
        "expiring_soon": 0 < seconds and days_remaining <= TRIAL_WARNING_DAYS,
        "warning_days": TRIAL_WARNING_DAYS,
    }


def _subscription(db: Session, founder: Founder) -> dict | None:
    """The founder's live subscription, or None when they have never paid.

    The billing page printed "Next renewal: August 1, 2026" as a LITERAL, to
    every founder, forever -- so the date was wrong for everyone the moment it
    was written and became a date in the past. The real one has been in
    `subscriptions.expires_at` since the payment was captured
    (payments/service.py stamps it one billing cycle out); nothing ever read it
    back. This is that read.

    Newest row wins: a founder who upgrades gets a second active row, and the
    one they are on is the one they just bought.
    """
    # Autopay subscriptions are live in 'trial' too, and stay worth showing
    # after a cancel until the access already paid for runs out -- the founder
    # needs to see "Pro until 14 Oct, autopay off", not nothing.
    row = db.execute(
        text(
            "SELECT plan_type, status, billing_cycle, started_at, expires_at, "
            "       cancelled_at, trial_ends_at, amount_inr, "
            "       gateway_subscription_id IS NOT NULL AS autopay "
            "FROM subscriptions "
            "WHERE founder_id = :fid AND (status IN ('active', 'trial') "
            "   OR (gateway_subscription_id IS NOT NULL "
            "       AND status IN ('cancelled', 'halted') AND expires_at > now())) "
            "ORDER BY started_at DESC, subscription_id DESC LIMIT 1"
        ),
        {"fid": founder.founder_id},
    ).mappings().first()
    if row is None:
        return None
    autopay = bool(row["autopay"])
    autopay_on = autopay and row["status"] in ("active", "trial")
    return {
        "plan_type": row["plan_type"],
        "status": row["status"],
        "billing_cycle": row["billing_cycle"],
        "started_at": row["started_at"],
        # None for a one-time tier, which has no cycle to renew -- the client
        # must show "one-time purchase" there rather than inventing a date.
        "renews_at": row["expires_at"],
        "cancelled_at": row["cancelled_at"],
        # Autopay: whether it will charge again, when, and how much.
        "autopay": autopay,
        "autopay_active": autopay_on,
        "trial_ends_at": row["trial_ends_at"] if row["status"] == "trial" else None,
        "next_charge_at": row["expires_at"] if autopay_on else None,
        "next_charge_inr": int(row["amount_inr"] or 0) if autopay_on else None,
        "access_until": row["expires_at"],
    }


def _diagnosis_usage(db: Session, founder: Founder) -> dict:
    """The founder's LIFETIME diagnosis usage -- completed reports only, not
    scoped to a month -- the same count and limit `_check_diagnosis_allowance`
    (diagnosis/service.py) actually enforces, computed here rather than
    duplicated so the profile page's usage meter can never disagree with what
    starting a diagnosis would actually do.

    An in-progress session a founder is resuming never appears here: it is not
    "used" until it reaches a report, matching the enforcement side exactly.

    limit <= 0 means unlimited (matches the enforcement side's convention).
    """
    plan = get_plan(getattr(founder, "plan_type", None))
    limit = plan.diagnosis_lifetime_limit
    used = DiagnosisRepository(db).count_completed_sessions(founder.founder_id)
    return {"used": used, "limit": limit if limit > 0 else None}


@router.get("/me", response_model=dict, summary="My plan, limits and usage")
def my_entitlements(founder: Founder = Depends(get_founder_record),
                    service=Depends(get_entitlement_service),
                    db: Session = Depends(get_db)) -> dict:
    # The credit columns are not mapped on the Founder model -- the credits layer
    # reads them with raw SQL -- so the date has to be fetched, not read off the
    # ORM object. `getattr(founder, "credits_expires_at", None)` looks like it
    # works and silently returns None for everyone, which is how this shipped
    # returning trial: null for founders who definitely had an expiry.
    tier, trial_expires_at = _plan_context(db, founder.founder_id)
    e = service.entitlements(founder.founder_id, getattr(founder, "plan_type", None))
    return {
        "founder_id": e.founder_id,
        "tier": e.tier.value,
        "plan_name": e.plan_name,
        "features": e.features,
        "credits_balance": e.credits_balance,
        "weekly_token_limit": e.weekly_token_limit,
        "weekly_tokens_used": e.weekly_tokens_used,
        "weekly_tokens_remaining": e.weekly_tokens_remaining,
        # Legacy keys carrying the WEEKLY numbers, for the same reason as in
        # the plan list above: the backend ships before the bundle, and a meter
        # reading a missing key renders 0 / 0 rather than a budget.
        "daily_token_limit": e.weekly_token_limit,
        "daily_tokens_used": e.weekly_tokens_used,
        "daily_tokens_remaining": e.weekly_tokens_remaining,
        "free_calls_allowance": e.free_calls_allowance,
        "free_calls_used": e.free_calls_used,
        "free_calls_remaining": e.free_calls_remaining,
        "call_price_inr": e.call_price_inr,
        "trial": _trial_status(trial_expires_at, tier),
        "diagnosis_usage": _diagnosis_usage(db, founder),
        "subscription": _subscription(db, founder),
    }


@router.get("/me/features/{feature}", response_model=dict,
            summary="Does my plan include this feature?")
def check_feature(feature: Feature, founder: Founder = Depends(get_founder_record),
                  service=Depends(get_entitlement_service)) -> dict:
    tier = getattr(founder, "plan_type", None)
    return {"feature": feature.value,
            "allowed": service.has_feature(tier, feature),
            "plan": service.plan_for(tier).name}


@router.get("/me/call-quote", response_model=dict,
            summary="What a 30-minute call costs me right now")
def call_quote(founder: Founder = Depends(get_founder_record),
               service=Depends(get_entitlement_service)) -> dict:
    q = service.quote_call(founder.founder_id, getattr(founder, "plan_type", None))
    return {"is_free": q.is_free, "price_inr": q.price_inr,
            "free_remaining": q.free_remaining}
