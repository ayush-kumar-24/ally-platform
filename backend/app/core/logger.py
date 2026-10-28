import logging
import re
import sys
import json
from datetime import datetime, timezone

from app.core.config import settings

# Every attribute a bare `logging.LogRecord` carries before any `extra={}` is
# merged in. Anything on the record NOT in this set is something a caller
# explicitly passed via `extra=` -- which is exactly the diagnostic context
# structured logging exists to keep.
#
# The formatter used to allowlist six specific extra keys (request_id,
# founder_id, path, method, status_code, duration_ms) and silently drop
# everything else. That meant `logger.warning(..., extra={"provider": name,
# "error": str(exc)})` -- the LLM failover chain's own failure log, among
# dozens of others across the codebase -- rendered as just "llm provider
# failed in failover chain; trying next" with no provider name and no error,
# confirmed live: broke both real provider API keys, chat degraded to the
# mock provider correctly (ok=True, no crash -- that part always worked),
# but the log line for *why* carried none of the fields the calling code
# clearly intended to be there. This is the fix -- every extra field now
# survives to the actual log line, not just the ones on a list someone has
# to remember to keep updated.
_STANDARD_RECORD_ATTRS = frozenset({
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
    "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
    "created", "msecs", "relativeCreated", "thread", "threadName",
    "processName", "process", "taskName", "message",
})


# --- Logging contract (docs/security/DAY1_SECURITY_DECISIONS.md §H, D-62) ---
#
# Extra keys still pass through (see above for why an allowlist was removed),
# but two things never reach a log line:
#
#   1. Keys that by name carry content, contact details or credentials. They
#      are dropped and only their NAMES are listed under `redacted_keys`, so a
#      reader can see something was removed without seeing it.
#   2. Values that look like an email address, a bearer token / JWT, an ally1
#      ciphertext envelope or a Fernet token -- wherever they appear: the
#      message, any extra value (nested too), or an exception's text. A call
#      site that logs `str(exc)` or interpolates a value into a message is
#      caught here even though the contract says it should not do that.
#
# D-62 specifies a strict allowlist of extra keys. That is deliberately NOT
# done yet: dozens of call sites (and the CloudWatch metric filters reading
# their counts) would silently lose fields, the exact failure documented
# above. Moving call sites to `error_type` and allowlisted keys is tracked in
# docs/security/RETENTION_AND_ERASURE_POLICY.md §6.
_FORBIDDEN_KEYS = frozenset({
    "email", "emails", "to", "recipient", "phone", "full_name", "first_name", "last_name",
    "content", "text", "message_text", "prompt", "completion", "response_text", "body",
    "payload", "answer", "answer_text", "summary", "title", "note", "notes",
    "token", "tokens_raw", "access_token", "refresh_token", "id_token", "share_token",
    "password", "secret", "api_key", "authorization", "cookie", "cookies", "headers",
    "query_string", "query", "user_agent", "ip", "ip_address", "client_ip", "state",
    "otp", "code",
})

_REDACTIONS = (
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer [redacted]"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"), "[jwt]"),
    (re.compile(r"ally1\.[a-z]{3,12}\.[0-9]+\.[A-Za-z0-9_-]+"), "[ciphertext]"),
    (re.compile(r"gAAAAA[A-Za-z0-9_=-]{20,}"), "[ciphertext]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[email]"),
)


def error_fields(exc: BaseException) -> dict:
    """What a log line may say about an exception (D-62): its type, and a code
    when the exception carries a machine-readable one -- an HTTP status, a
    Postgres SQLSTATE, an AWS error code. Never `str(exc)`: DB, HTTP and
    provider messages echo parameters, URLs and response bodies.
    """
    fields: dict = {"error_type": type(exc).__name__}
    code = None
    response = getattr(exc, "response", None)
    if isinstance(response, dict):                       # botocore ClientError
        code = (response.get("Error") or {}).get("Code")
    elif response is not None:                           # httpx.HTTPStatusError
        code = getattr(response, "status_code", None)
    orig = getattr(exc, "orig", None)                    # SQLAlchemy DBAPIError
    code = code or getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    code = code or getattr(exc, "status_code", None) or getattr(exc, "sqlstate", None)
    if isinstance(code, (int, str)) and str(code).strip():
        fields["error_code"] = str(code)[:40]
    return fields


def redact_text(value: str) -> str:
    for pattern, replacement in _REDACTIONS:
        value = pattern.sub(replacement, value)
    return value


def _redact(value, depth: int = 0):
    if isinstance(value, str):
        return redact_text(value)
    if depth > 4:
        return value
    if isinstance(value, dict):
        return {k: ("[redacted]" if str(k).lower() in _FORBIDDEN_KEYS else _redact(v, depth + 1))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(v, depth + 1) for v in value]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_text(str(value))


class JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        redacted: list[str] = []
        for key, value in record.__dict__.items():
            if key in _STANDARD_RECORD_ATTRS or value is None:
                continue
            if key.lower() in _FORBIDDEN_KEYS:
                redacted.append(key)
                continue
            payload[key] = _redact(value)
        if redacted:
            payload["redacted_keys"] = sorted(redacted)

        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))

        # default=str: an extra field that isn't natively JSON-serialisable
        # (a Decimal, a dataclass, an object with no __dict__ shortcut) must
        # not be able to crash the logger itself -- that would be worse than
        # the field being dropped, the same failure mode this fix exists to
        # close for the string/int/bool case.
        return json.dumps(payload, default=str)


def configure_logging() -> None:
    root = logging.getLogger()
    root.setLevel(settings.LOG_LEVEL)
    root.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JSONFormatter())
    root.addHandler(handler)

    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    # httpx logs every request's full URL at INFO -- query strings included
    # (OAuth codes, signed URLs). D-62.
    #
    # `httpx2` is the same client under a different distribution name, pulled
    # in transitively by starlette[full] and mcp. We never import it, but it
    # ships its own `logging.getLogger("httpx2")` and logs the same full URLs
    # at INFO, so silencing only "httpx" left the exact hole D-62 closes still
    # open -- caught by test_log_redaction, which saw a share token in a log
    # line this app never wrote. Any client in the tree gets the same
    # treatment: the rule is about what reaches the log, not whose code it is.
    for client_logger in ("httpx", "httpx2", "httpcore"):
        logging.getLogger(client_logger).setLevel(logging.WARNING)


logger = logging.getLogger("ally")