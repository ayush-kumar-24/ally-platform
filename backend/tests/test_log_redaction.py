"""Logging contract (DAY1_SECURITY_DECISIONS.md §H, D-62 / D-63 / D-64).

Every log line passes through JSONFormatter, so these tests drive real log
calls -- the formatter directly, the request-logging middleware through the
real app, the email sender, and a real PostgreSQL error when a throwaway
database is available -- under a capturing handler, and assert that none of
the content, emails, tokens or ciphertext submitted appears in any record.
"""

from __future__ import annotations

import io
import json
import logging
import os

import pytest
from app.core.logger import JSONFormatter, logger

EMAIL = "Priya.Founder+ally@example.com"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlLXZhbHVl"
ENVELOPE = "ally1.chat.3.QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo"
FERNET = "gAAAAABlZ2V0dGVyc0FyZU5vdFRva2VuczEyMzQ1Njc4OTA"
CONTENT = "We have six weeks of runway and my co-founder does not know."
SHARE_TOKEN = "s3cr3t-share-token-0123456789abcdef"
FORBIDDEN = (EMAIL, EMAIL.lower(), JWT, ENVELOPE, FERNET, CONTENT, SHARE_TOKEN)


@pytest.fixture
def captured():
    """A JSONFormatter handler on the root logger, with the suite-wide
    logging.disable(CRITICAL) from conftest lifted for the test."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JSONFormatter())
    root = logging.getLogger()
    previous_disable = logging.root.manager.disable
    previous_level = root.level
    logging.disable(logging.NOTSET)
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield stream
    finally:
        root.removeHandler(handler)
        root.setLevel(previous_level)
        logging.disable(previous_disable)


def _lines(stream) -> list[dict]:
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


def _assert_clean(stream):
    text = stream.getvalue()
    assert text, "nothing was logged -- the test would pass vacuously"
    for secret in FORBIDDEN:
        assert secret not in text, f"leaked: {secret[:12]}..."


# =============================================================================
# the formatter
# =============================================================================

def test_forbidden_keys_are_dropped_and_named(captured):
    logger.warning("something happened", extra={
        "email": EMAIL, "content": CONTENT, "share_token": SHARE_TOKEN, "access_token": JWT,
        "founder_id": 7, "conversation_id": "c-1", "error_type": "ValueError", "sent_count": 3})
    (line,) = _lines(captured)
    _assert_clean(captured)
    assert line["redacted_keys"] == ["access_token", "content", "email", "share_token"]
    assert (line["founder_id"], line["conversation_id"], line["error_type"], line["sent_count"]) \
        == (7, "c-1", "ValueError", 3)


def test_secret_shaped_values_are_scrubbed_wherever_they_appear(captured):
    logger.error(f"failed for {EMAIL} with Bearer {JWT}", extra={
        "error": f"psycopg error near {ENVELOPE} and {FERNET}",
        "path": f"to={EMAIL}",
        "nested": {"rows": [{"email": EMAIL, "ok": True}], "detail": f"user {EMAIL}"}})
    (line,) = _lines(captured)
    _assert_clean(captured)
    assert "[email]" in line["message"] and "Bearer [redacted]" in line["message"]
    assert "[ciphertext]" in line["error"]
    assert line["nested"]["rows"][0] == {"email": "[redacted]", "ok": True}


def test_exception_text_is_scrubbed(captured):
    try:
        raise ValueError(f"could not decrypt {ENVELOPE} for {EMAIL}")
    except ValueError:
        logger.exception("decrypt failed")
    (line,) = _lines(captured)
    _assert_clean(captured)
    assert "ValueError" in line["exception"]


def test_ids_counts_and_error_types_survive():
    record = logging.getLogger("x").makeRecord(
        "ally", logging.INFO, __file__, 0, "job done", (), None,
        extra={"job": "purge-raw-chat", "deleted_count": 4, "founder_id": 9,
               "error_type": "ObjectStorageError"})
    payload = json.loads(JSONFormatter().format(record))
    assert payload["job"] == "purge-raw-chat" and payload["deleted_count"] == 4
    assert "redacted_keys" not in payload


# =============================================================================
# request logging (D-64): the route template, never the concrete path
# =============================================================================

def test_request_log_carries_the_route_template_not_the_path(captured):
    from app.main import app
    from fastapi.testclient import TestClient

    client = TestClient(app, raise_server_exceptions=False)
    client.get(f"/api/v1/vision/image/123/{SHARE_TOKEN}.png")
    client.get(f"/no/such/route/{SHARE_TOKEN}")
    paths = [line.get("path") for line in _lines(captured) if line["message"] == "Request handled"]
    assert "/api/v1/vision/image/{founder_id}/{filename}" in paths
    assert "unmatched" in paths
    _assert_clean(captured)


def test_route_template_for_a_share_link():
    from app.middleware.request_logging import route_template
    from starlette.requests import Request

    scope = {"type": "http", "method": "GET", "path": f"/api/v1/reports/shared/{SHARE_TOKEN}/view",
             "query_string": b"", "headers": [], "endpoint": object(),
             "path_params": {"token": SHARE_TOKEN}}
    assert route_template(Request(scope)) == "/api/v1/reports/shared/{token}/view"


# =============================================================================
# call sites
# =============================================================================

def test_email_sender_never_logs_the_recipient_or_subject(captured, monkeypatch):
    from app.core.config import settings
    from app.services import email

    monkeypatch.setattr(type(settings), "email_enabled", property(lambda self: False))
    email.send_email(EMAIL, f"About: {CONTENT}", CONTENT)
    _assert_clean(captured)


def test_httpx_request_urls_are_not_logged_at_info():
    from app.core.logger import configure_logging
    configure_logging()
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING


# =============================================================================
# SQL errors (D-62): bound parameters never reach an exception's text
# =============================================================================

def test_the_app_engine_hides_bound_parameters():
    from app.db.session import engine
    assert engine.hide_parameters is True


@pytest.mark.skipif(not os.environ.get("ALLY_DAY4_PG_DSN"), reason="needs a throwaway Postgres")
def test_a_real_integrity_error_carries_no_parameters(captured):
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import DBAPIError

    eng = create_engine(os.environ["ALLY_DAY4_PG_DSN"], hide_parameters=True)
    try:
        with eng.begin() as c:
            c.execute(text("CREATE TEMP TABLE t_redact (id int PRIMARY KEY, body text NOT NULL)"))
            c.execute(text("INSERT INTO t_redact VALUES (1, :b)"), {"b": CONTENT})
            with pytest.raises(DBAPIError) as info:
                c.execute(text("INSERT INTO t_redact VALUES (1, :b)"), {"b": CONTENT})
            logger.error("insert failed", extra={"error": str(info.value)}, exc_info=info.value)
    finally:
        eng.dispose()
    assert CONTENT not in str(info.value)
    _assert_clean(captured)


# =============================================================================
# Sentry (D-65) -- the hooks, without the SDK
# =============================================================================

def test_sentry_events_carry_no_request_data_or_secrets():
    from app.core.sentry_scrub import before_send

    event = {
        "transaction": "/api/v1/reports/shared/{token}/view",
        "request": {"method": "GET", "url": f"https://api.example/api/v1/reports/shared/{SHARE_TOKEN}/view?x=1",
                    "data": {"content": CONTENT}, "query_string": f"email={EMAIL}",
                    "cookies": {"ally_refresh_token": JWT}, "headers": {"Authorization": f"Bearer {JWT}"}},
        "extra": {"email": EMAIL, "note": f"for {EMAIL}", "founder_id": 7},
        "user": {"id": "42", "email": EMAIL, "ip_address": "203.0.113.9"},
        "logentry": {"message": f"failed for {EMAIL}", "params": [CONTENT]},
        "exception": {"values": [{"type": "ValueError", "value": f"bad {ENVELOPE}",
                                  "stacktrace": {"frames": [{"function": "f",
                                                             "vars": {"plaintext": CONTENT}}]}}]},
        "breadcrumbs": {"values": [{"category": "httpx", "data": {
            "url": f"https://oauth2.googleapis.com/token?code={SHARE_TOKEN}", "method": "POST",
            "status_code": 400}}]},
    }
    out = json.dumps(before_send(event))
    for secret in FORBIDDEN:
        assert secret not in out, secret[:12]
    assert '"url": "/api/v1/reports/shared/{token}/view"' in out
    assert '"founder_id": 7' in out and '"id": "42"' in out


def _fe_event(source: str, message: str) -> dict:
    """The shape api/v1/frontend_errors/router.py logs, as Sentry sees it."""
    return {"logentry": {"message": "frontend error reported"},
            "extra": {"fe_source": source, "fe_message": message,
                      "fe_url": "/app/billing", "founder_id": 7}}


def test_browser_crashes_group_by_the_fault_not_the_log_line():
    """Without this they share one static message and collapse into one issue."""
    from app.core.sentry_scrub import before_send

    render = before_send(_fe_event("error_boundary", "Cannot read properties of undefined"))
    network = before_send(_fe_event("unhandled_rejection", "Failed to fetch"))

    assert render["fingerprint"] != network["fingerprint"], (
        "two unrelated faults share a fingerprint -- they would land in one issue"
    )
    assert render["fingerprint"][0] == "frontend-error"


def test_the_same_fault_groups_together_despite_varying_numbers():
    from app.core.sentry_scrub import before_send

    first = before_send(_fe_event("window_error", "Cannot read x of null at line 4213"))
    second = before_send(_fe_event("window_error", "Cannot read x of null at line 99"))

    assert first["fingerprint"] == second["fingerprint"], (
        "one fault split across issues by a line number -- the bucket is useless"
    )


def test_nothing_else_is_given_a_fingerprint():
    """An exception event already groups on type and stack; do not override it."""
    from app.core.sentry_scrub import before_send

    out = before_send({"exception": {"values": [{"type": "ValueError", "value": "boom"}]}})
    assert "fingerprint" not in out


# =============================================================================
# /frontend-errors (D-62)
# =============================================================================

def test_frontend_error_urls_lose_query_fragment_and_tokens():
    from app.api.v1.frontend_errors.router import sanitise_url
    assert sanitise_url(f"https://goxlally.ai/r/{SHARE_TOKEN}?email={EMAIL}#code={JWT}") \
        == "https://goxlally.ai/r/{token}"
    assert sanitise_url("https://goxlally.ai/app/chat") == "https://goxlally.ai/app/chat"


def test_frontend_error_reports_are_scrubbed_and_rate_limited(captured):
    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app)
    report = {"message": f"TypeError for {EMAIL} with {JWT}", "stack": f"at x ({ENVELOPE})",
              "url": f"https://goxlally.ai/r/{SHARE_TOKEN}?q={CONTENT}", "user_agent": "Mozilla/5.0",
              "source": "window_error"}
    statuses = [client.post("/api/v1/frontend-errors", json=report).status_code for _ in range(31)]
    assert statuses[:30] == [202] * 30 and statuses[30] == 429
    _assert_clean(captured)
    lines = [line for line in _lines(captured) if line["message"] == "frontend error reported"]
    assert lines and "fe_user_agent" not in lines[0]
