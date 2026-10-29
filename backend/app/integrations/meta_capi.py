"""Meta Conversions API: tell Meta about a signup or a purchase, from the server.

WHY SERVER-SIDE, AND WHY NOT A PIXEL IN THE DASHBOARD. frontend/src/utils/
cookieUtils.js explains why no advertising tag loads inside the signed-in
product: those pages hold founders' diagnostic answers. Ads on Meta still need
to learn which clicks became real signups and purchases, or every campaign can
only optimise for page views. Sending just those two facts from the backend
gives Meta the signal without putting a third-party script next to anyone's
answers.

WHO IS SENT. Only a founder whose most recent cookie choice allowed MARKETING.
No choice recorded, or marketing off, means nothing is sent -- the same rule
the landing site's consent banner applies to its pixel.

WHAT IS SENT. The event name, a stable event id (so Meta drops duplicates when
two code paths report the same thing), a SHA-256 hash of the email and of the
founder id, and for a purchase its value in INR. Never answers, names, the
plan's contents, or anything from a diagnosis.

FAILURE. Never raises, never blocks: a signup or a payment must not depend on
Meta being reachable. The HTTP call runs on a short-lived daemon thread with a
short timeout, and failures are logged and dropped.

OFF until settings.META_CAPI_ENABLED, META_PIXEL_ID and META_CAPI_ACCESS_TOKEN
are all set -- and the Privacy Policy must say so before anyone sets them.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.schema import CookiePreferences

logger = logging.getLogger(__name__)

GRAPH_VERSION = "v21.0"
_TIMEOUT_SECONDS = 4.0
_SITE_URL = "https://app.goxlally.ai"


def _sha256(value: str | None) -> str | None:
    if not value:
        return None
    return hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()


def marketing_allowed(db: Session, founder_id: int) -> bool:
    """True only if this founder's latest recorded cookie choice allowed marketing."""
    row = (
        db.query(CookiePreferences)
        .filter(CookiePreferences.founder_id == founder_id)
        .order_by(CookiePreferences.created_at.desc(), CookiePreferences.preference_id.desc())
        .first()
    )
    return bool(row and row.marketing)


def build_event(
    event_name: str,
    *,
    event_id: str,
    founder_id: int,
    email: str | None,
    value_inr: float | None = None,
    content_name: str | None = None,
    client_ip: str | None = None,
    user_agent: str | None = None,
    fbp: str | None = None,
    fbc: str | None = None,
    source_path: str = "/",
) -> dict[str, Any]:
    """The single event object Meta expects. Pure, so it can be tested."""
    user_data: dict[str, Any] = {"external_id": [_sha256(str(founder_id))]}
    hashed_email = _sha256(email)
    if hashed_email:
        user_data["em"] = [hashed_email]
    if client_ip:
        user_data["client_ip_address"] = client_ip
    if user_agent:
        user_data["client_user_agent"] = user_agent
    if fbp:
        user_data["fbp"] = fbp
    if fbc:
        user_data["fbc"] = fbc

    event: dict[str, Any] = {
        "event_name": event_name,
        "event_time": int(time.time()),
        "event_id": event_id,
        "action_source": "website",
        "event_source_url": _SITE_URL + source_path,
        "user_data": user_data,
    }
    custom: dict[str, Any] = {}
    if value_inr is not None:
        custom["value"] = round(float(value_inr), 2)
        custom["currency"] = "INR"
    if content_name:
        custom["content_name"] = content_name
    if custom:
        event["custom_data"] = custom
    return event


def _post(event: dict[str, Any]) -> None:
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{settings.META_PIXEL_ID}/events"
    body: dict[str, Any] = {"data": [event], "access_token": settings.META_CAPI_ACCESS_TOKEN}
    if settings.META_CAPI_TEST_EVENT_CODE:
        body["test_event_code"] = settings.META_CAPI_TEST_EVENT_CODE
    try:
        resp = httpx.post(url, json=body, timeout=_TIMEOUT_SECONDS)
        if resp.status_code >= 400:
            logger.warning("meta_capi: Meta refused the event",
                           extra={"event_name": event.get("event_name"),
                                  "event_id": event.get("event_id"),
                                  "status": resp.status_code, "body": resp.text[:300]})
    except Exception as exc:  # noqa: BLE001 -- never let ad reporting break anything
        logger.warning("meta_capi: send failed",
                       extra={"event_name": event.get("event_name"),
                              "event_id": event.get("event_id"), "error": repr(exc)[:200]})


def send_event(
    db: Session,
    event_name: str,
    *,
    event_id: str,
    founder_id: int,
    email: str | None,
    **kwargs: Any,
) -> bool:
    """Queue one event for Meta if it is switched on and this founder allowed
    marketing. Returns True when an event was queued (for tests and logs).
    Never raises."""
    try:
        if not settings.meta_capi_enabled:
            return False
        if not marketing_allowed(db, founder_id):
            return False
        event = build_event(event_name, event_id=event_id, founder_id=founder_id,
                            email=email, **kwargs)
        threading.Thread(target=_post, args=(event,), daemon=True).start()
        return True
    except Exception as exc:  # noqa: BLE001 -- see "FAILURE" above
        logger.warning("meta_capi: could not queue event",
                       extra={"event_name": event_name, "error": repr(exc)[:200]})
        return False


def signup_event_id(founder_id: int) -> str:
    """One id per founder: the session route and the consent route can both
    report the same signup, and Meta keeps only one of them."""
    return f"signup-{founder_id}"
