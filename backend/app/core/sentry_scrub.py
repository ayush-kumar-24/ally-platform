"""What may leave the process in a Sentry event (D-65).

Sentry runs only when SENTRY_DSN is set; whether it is used at all is a
product decision (P-11). When it is, these hooks hold it to the same contract
as the logs (D-62, D-64):

  * request: method and the route TEMPLATE only. No body, query string,
    cookies or headers, and never the concrete path (a share link's path is
    its token).
  * extra / contexts / tags: forbidden keys dropped, secret-shaped values
    scrubbed (emails, bearer tokens, JWTs, ciphertext).
  * messages and exception values: scrubbed the same way.
  * user: the id only.
  * breadcrumbs: outbound HTTP breadcrumbs keep method and status, never the
    URL (OAuth codes, signed URLs, provider query strings).

Pure functions with no sentry_sdk import, so they are testable without the SDK.
"""

from __future__ import annotations

from app.core.logger import _redact, redact_text


def before_send(event: dict, hint: dict | None = None) -> dict:
    request = event.get("request")
    if isinstance(request, dict):
        event["request"] = {"method": request.get("method"),
                            "url": event.get("transaction") or "[redacted]"}
    for key in ("extra", "contexts", "tags"):
        if isinstance(event.get(key), dict):
            event[key] = _redact(event[key])
    if isinstance(event.get("user"), dict):
        event["user"] = {k: v for k, v in event["user"].items() if k == "id"}
    if isinstance(event.get("message"), str):
        event["message"] = redact_text(event["message"])
    logentry = event.get("logentry")
    if isinstance(logentry, dict):
        for k in ("message", "formatted"):
            if isinstance(logentry.get(k), str):
                logentry[k] = redact_text(logentry[k])
        logentry.pop("params", None)
    for exc in (event.get("exception") or {}).get("values") or []:
        if isinstance(exc.get("value"), str):
            exc["value"] = redact_text(exc["value"])
        for frame in ((exc.get("stacktrace") or {}).get("frames") or []):
            frame.pop("vars", None)
    crumbs = event.get("breadcrumbs")
    if isinstance(crumbs, dict) and isinstance(crumbs.get("values"), list):
        crumbs["values"] = [c for c in (before_breadcrumb(dict(c)) for c in crumbs["values"]) if c]
    return event


def before_breadcrumb(crumb: dict, hint: dict | None = None) -> dict | None:
    data = crumb.get("data")
    if crumb.get("category") in ("httplib", "http", "httpx") and isinstance(data, dict):
        crumb["data"] = {k: v for k, v in data.items() if k in ("method", "status_code")}
    if isinstance(crumb.get("message"), str):
        crumb["message"] = redact_text(crumb["message"])
    if isinstance(crumb.get("data"), dict):
        crumb["data"] = _redact(crumb["data"])
    return crumb
