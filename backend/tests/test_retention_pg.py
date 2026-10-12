"""Retention jobs (RETENTION_AND_ERASURE_POLICY.md §2, RC-1, RC-4, M1) on
PostgreSQL 16 as ally_app under the internal-jobs admin RLS context.

  * An unset period deletes nothing and says `not_configured`.
  * Configured periods delete exactly what is past them, with stored objects.
  * 0 ("never") for raw chat is refused in production.
  * The legacy backfills (soft-deleted chat, WORKING/SESSION memory) run only
    when explicitly asked.
  * Audit rows and logs carry counts only.

Opt-in: ALLY_DAY4_PG_DSN must name a throwaway database (*test* / *scratch*).
"""

from __future__ import annotations

import json
import os
import uuid

import pytest
from app.core.config import settings
from app.db.session import set_admin_rls_context
from app.lifecycle import retention
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

DSN = os.environ.get("ALLY_DAY4_PG_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="ALLY_DAY4_PG_DSN not set (needs a throwaway Postgres)")
SECRET = "the pivot nobody has agreed to"


@pytest.fixture(scope="module")
def engine():
    from tests import day4_pg_harness as harness
    eng = harness.build(DSN)
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def app_engine(engine):
    eng = create_engine(DSN)

    @event.listens_for(eng, "connect")
    def _as_ally_app(dbapi_conn, _record):
        with dbapi_conn.cursor() as cur:
            cur.execute("SET ROLE ally_app")
        dbapi_conn.commit()

    yield eng
    eng.dispose()


@pytest.fixture
def job(app_engine):
    db = sessionmaker(bind=app_engine, autoflush=False)()
    set_admin_rls_context(db)
    yield db
    db.close()


@pytest.fixture(autouse=True)
def periods(monkeypatch):
    for name in ("RAW_CHAT_RETENTION_DAYS", "TELEMETRY_RETENTION_DAYS",
                 "USAGE_COUNTER_RETENTION_DAYS", "WEBHOOK_LOG_RETENTION_DAYS"):
        monkeypatch.setattr(settings, name, None)
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")


class FakeStorage:
    def __init__(self):
        self.objects = {}

    def put(self, key, content, *, content_type):
        self.objects[key] = content

    def delete(self, key):
        self.objects.pop(key, None)


def _founder(engine):
    uid = uuid.uuid4()
    with engine.begin() as c:
        return c.execute(text("INSERT INTO founders (user_id, full_name, email) VALUES "
                              "(:u, 'F', :e) RETURNING founder_id"),
                         {"u": uid, "e": f"{uid.hex}@t.test"}).scalar_one()


def _conversation(engine, storage, fid, *, age_days, status="active"):
    x = uuid.uuid4().hex
    with engine.begin() as c:
        cid = c.execute(text(
            "INSERT INTO conversations (founder_id, conversation_type, external_id, status, "
            "last_message_at, created_at) VALUES (:f, 'chat', :x, :s, "
            "now() - make_interval(days => :d), now() - make_interval(days => :d)) "
            "RETURNING conversation_id"), {"f": fid, "x": x, "s": status, "d": age_days}
        ).scalar_one()
        c.execute(text("INSERT INTO messages (founder_id, conversation_id, role, content) "
                       "VALUES (:f, :c, 'user', :s)"), {"f": fid, "c": cid, "s": SECRET})
        key = f"attachments/{fid}/att-{x}.bin"
        c.execute(text(
            "INSERT INTO file_uploads (founder_id, conversation_id, file_name, file_type, "
            "file_size_bytes, upload_category, external_id, checksum, storage_path) VALUES "
            "(:f, :c, 'f.bin', 'application/octet-stream', 1, 'file', :a, :ck, :k)"),
            {"f": fid, "c": cid, "a": f"att-{x}", "ck": x, "k": key})
    storage.put(key, b"x", content_type="application/octet-stream")
    return cid, key


def _exists(engine, cid):
    with engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM conversations WHERE conversation_id = :c"),
                         {"c": cid}).scalar() == 1


def test_unset_periods_delete_nothing(engine, job):
    storage = FakeStorage()
    fid = _founder(engine)
    old, _ = _conversation(engine, storage, fid, age_days=4000)
    assert retention.purge_raw_chat(job, storage=storage)["status"] == "not_configured"
    assert retention.purge_telemetry(job) == {"telemetry_status": "not_configured",
                                             "usage_status": "not_configured"}
    assert retention.purge_webhook_logs(job) == {"status": "not_configured"}
    assert _exists(engine, old)


def test_raw_chat_purge_deletes_only_past_the_period(engine, job, monkeypatch):
    monkeypatch.setattr(settings, "RAW_CHAT_RETENTION_DAYS", 90)
    storage = FakeStorage()
    fid = _founder(engine)
    old, old_key = _conversation(engine, storage, fid, age_days=120)
    recent, recent_key = _conversation(engine, storage, fid, age_days=10)
    legacy, _ = _conversation(engine, storage, fid, age_days=5, status="deleted")

    result = retention.purge_raw_chat(job, storage=storage, batch=1000)
    assert result["status"] == "configured" and result["conversations_count"] >= 1
    assert not _exists(engine, old) and old_key not in storage.objects
    assert _exists(engine, recent) and recent_key in storage.objects
    assert _exists(engine, legacy), "legacy soft-deleted rows wait for the explicit backfill"

    with engine.connect() as c:
        audit = c.execute(text("SELECT action_details FROM audit_logs WHERE "
                               "action = 'retention_purge_raw_chat' ORDER BY log_id DESC")).first()
    assert audit and SECRET not in json.dumps(audit[0])


def test_legacy_soft_deleted_chat_is_purged_only_on_request(engine, job):
    storage = FakeStorage()
    fid = _founder(engine)
    legacy, key = _conversation(engine, storage, fid, age_days=1, status="deleted")
    live, _ = _conversation(engine, storage, fid, age_days=1)
    with engine.begin() as c:
        c.execute(text("UPDATE file_uploads SET status = 'deleted' WHERE conversation_id = :c"),
                  {"c": live})

    result = retention.purge_raw_chat(job, storage=storage, include_legacy_deleted=True,
                                      batch=1000)
    assert result["status"] == "legacy_only"
    assert not _exists(engine, legacy) and key not in storage.objects
    assert _exists(engine, live)
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM file_uploads WHERE conversation_id = :c"),
                         {"c": live}).scalar() == 0


def test_never_purging_raw_chat_is_refused_in_production(job, monkeypatch):
    monkeypatch.setattr(settings, "RAW_CHAT_RETENTION_DAYS", 0)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(retention.RetentionConfigError):
        retention.purge_raw_chat(job, storage=None)
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    assert retention.purge_raw_chat(job, storage=None)["status"] == "never"


def _memory(engine, fid, *, memory_type="strategic", status="active", expires=None,
            archived_days=None):
    mid = uuid.uuid4().hex
    with engine.begin() as c:
        c.execute(text(
            "INSERT INTO founder_memory (memory_id, founder_id, memory_type, content, retention, "
            "status, created_by, updated_by, expires_at, archived_at) VALUES (:m, :f, :t, :s, "
            "'long', :st, 'test', 'test', :exp, "
            "CASE WHEN CAST(:ad AS int) IS NULL THEN NULL "
            "ELSE now() - make_interval(days => CAST(:ad AS int)) END)"),
            {"m": mid, "f": fid, "t": memory_type, "s": SECRET, "st": status, "exp": expires,
             "ad": archived_days})
        c.execute(text("INSERT INTO founder_memory_events (memory_id, founder_id, event_type, "
                       "timestamp, actor) VALUES (:m, :f, 'created', now(), 'test')"),
                  {"m": mid, "f": fid})
    return mid


def _memory_exists(engine, mid):
    with engine.connect() as c:
        return (c.execute(text("SELECT count(*) FROM founder_memory WHERE memory_id = :m"),
                          {"m": mid}).scalar(),
                c.execute(text("SELECT count(*) FROM founder_memory_events WHERE memory_id = :m"),
                          {"m": mid}).scalar())


def test_memory_purge_removes_expired_and_long_archived(engine, job):
    from datetime import datetime, timedelta, timezone
    fid = _founder(engine)
    live = _memory(engine, fid)
    expired = _memory(engine, fid, expires=datetime.now(timezone.utc) - timedelta(days=1))
    old_archive = _memory(engine, fid, status="archived", archived_days=45)
    new_archive = _memory(engine, fid, status="archived", archived_days=3)

    result = retention.purge_memory(job)
    assert result["expired_count"] >= 1 and result["archived_count"] >= 1
    assert _memory_exists(engine, live) == (1, 1)
    assert _memory_exists(engine, expired) == (0, 0)
    assert _memory_exists(engine, old_archive) == (0, 0)
    assert _memory_exists(engine, new_archive) == (1, 1)


def test_legacy_memory_purge_is_a_dry_run_until_confirmed(engine, job):
    fid = _founder(engine)
    working = _memory(engine, fid, memory_type="working")
    session = _memory(engine, fid, memory_type="session")
    keep = _memory(engine, fid, memory_type="long_term")

    dry = retention.purge_legacy_memory(job, confirm=False)
    assert dry["status"] == "dry_run" and dry["would_delete_count"] >= 2
    assert _memory_exists(engine, working) == (1, 1)

    done = retention.purge_legacy_memory(job, confirm=True)
    assert done["status"] == "ok" and done["remaining_count"] == 0
    assert _memory_exists(engine, working) == (0, 0) and _memory_exists(engine, session) == (0, 0)
    assert _memory_exists(engine, keep) == (1, 1)


def test_telemetry_and_webhook_purges(engine, job, monkeypatch):
    monkeypatch.setattr(settings, "TELEMETRY_RETENTION_DAYS", 90)
    monkeypatch.setattr(settings, "WEBHOOK_LOG_RETENTION_DAYS", 90)
    fid = _founder(engine)
    with engine.begin() as c:
        for age in (200, 5):
            c.execute(text(
                "INSERT INTO llm_call_log (founder_id, task, provider, model_id, status, "
                "created_at) VALUES (:f, 't', 'p', 'm', 'ok', now() - make_interval(days => :d))"),
                {"f": fid, "d": age})
            c.execute(text(
                "INSERT INTO webhook_logs (source, event_type, gateway_event_id, payload, "
                "created_at) VALUES ('other', 'e', :g, '{}'::jsonb, "
                "now() - make_interval(days => :d))"), {"g": uuid.uuid4().hex, "d": age})
        c.execute(text("INSERT INTO daily_token_usage (founder_id, usage_date, source) VALUES "
                       "(:f, current_date - 500, 'chat')"), {"f": fid})

    t = retention.purge_telemetry(job, batch=1)  # batch=1 exercises the loop
    assert t["telemetry_status"] == "configured" and t["llm_call_log_count"] >= 1
    assert t["usage_status"] == "not_configured" and "daily_token_usage_count" not in t
    w = retention.purge_webhook_logs(job)
    assert w["webhook_logs_count"] >= 1
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM llm_call_log WHERE founder_id = :f"),
                         {"f": fid}).scalar() == 1
        assert c.execute(text("SELECT count(*) FROM llm_call_log WHERE created_at < now() - "
                              "interval '90 days'")).scalar() == 0
        assert c.execute(text("SELECT count(*) FROM daily_token_usage WHERE founder_id = :f"),
                         {"f": fid}).scalar() == 1


def test_job_endpoints_require_the_secret_and_report_counts(engine, app_engine, monkeypatch):
    from app.db.session import get_db
    from app.main import app
    from fastapi.testclient import TestClient

    monkeypatch.setattr(settings, "INTERNAL_JOBS_SECRET", "retention-secret")

    def override():
        db = sessionmaker(bind=app_engine, autoflush=False)()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    try:
        client = TestClient(app)
        for path in ("purge-raw-chat", "purge-memory", "purge-legacy-memory", "purge-telemetry",
                     "purge-webhook-logs", "drain-object-deletions"):
            assert client.post(f"/api/v1/internal/jobs/{path}").status_code == 401, path
            r = client.post(f"/api/v1/internal/jobs/{path}",
                            headers={"X-Internal-Secret": "retention-secret"})
            assert r.status_code == 200, (path, r.text)
        dry = client.post("/api/v1/internal/jobs/purge-legacy-memory",
                          headers={"X-Internal-Secret": "retention-secret"}).json()
        assert dry["status"] == "dry_run"
        monkeypatch.setattr(settings, "RAW_CHAT_RETENTION_DAYS", 0)
        monkeypatch.setattr(settings, "ENVIRONMENT", "production")
        refused = client.post("/api/v1/internal/jobs/purge-raw-chat",
                              headers={"X-Internal-Secret": "retention-secret"})
        assert refused.status_code == 409
    finally:
        app.dependency_overrides.pop(get_db, None)
