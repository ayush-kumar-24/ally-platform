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

`before_send` also sets the GROUPING for browser crashes. Sentry's default
logging integration turns every logger.error() into an event and groups it by
the log message -- and every browser crash is logged under the one static
message "frontend error reported" (api/v1/frontend_errors/router.py). Left
alone, a render crash on billing and a failed fetch on the chat screen land in
a single issue with a five-figure count, which is unusable for triage and
makes the "new issue created" alert fire exactly once, ever.

Pure functions with no sentry_sdk import, so they are testable without the SDK.
"""

from __future__ import annotations

import re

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
    _fingerprint_frontend_error(event)
    return event


#: Numbers, hex blobs and UUIDs inside a browser error message are the parts
#: that differ between two reports of the SAME fault -- a line number, an
#: element id, a retry count. Collapsing them keeps those together instead of
#: minting an issue per occurrence.
_VARIABLE_RUN = re.compile(r"[0-9a-f]{8,}|\d+", re.IGNORECASE)

#: Enough to tell two faults apart, short enough that a long message tail
#: cannot split one fault across several issues.
_FINGERPRINT_MESSAGE_CHARS = 120


def _fingerprint_frontend_error(event: dict) -> None:
    """Group browser crashes by what actually broke, not by the log line.

    Deliberately errs towards splitting rather than merging: two issues for
    one fault is a minute of a human's time to merge in Sentry, while one
    issue for every fault in the product is a bucket nobody can read and an
    alert that never fires again.

    Does nothing to any other event. Everything else either carries an
    exception -- where Sentry groups on the type and stack, which is already
    right -- or is a one-off message with no variants to separate.
    """
    extra = event.get("extra")
    if not isinstance(extra, dict) or "fe_source" not in extra:
        return
    source = str(extra.get("fe_source") or "unknown")
    message = str(extra.get("fe_message") or "")[:_FINGERPRINT_MESSAGE_CHARS]
    event["fingerprint"] = ["frontend-error", source,
                            _VARIABLE_RUN.sub("#", message)]


def before_breadcrumb(crumb: dict, hint: dict | None = None) -> dict | None:
    data = crumb.get("data")
    if crumb.get("category") in ("httplib", "http", "httpx") and isinstance(data, dict):
        crumb["data"] = {k: v for k, v in data.items() if k in ("method", "status_code")}
    if isinstance(crumb.get("message"), str):
        crumb["message"] = redact_text(crumb["message"])
    if isinstance(crumb.get("data"), dict):
        crumb["data"] = _redact(crumb["data"])
    return crumb
