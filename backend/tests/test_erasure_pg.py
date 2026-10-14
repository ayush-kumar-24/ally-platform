"""Account erasure (D-90 / D-92) end to end on PostgreSQL 16, run AS ally_app.

The executor runs exactly as production runs it: a NOBYPASSRLS role under the
admin RLS context the internal-jobs dependency sets, against the real RLS
migrations (tests/day4_pg_harness.py). Founder B is seeded alongside founder A
in every table and must come through A's erasure untouched.

Covers: every DELETE table emptied for A; RETAIN tables scrubbed; founders row
anonymised (no identifying column left); waitlist row deleted by the original
email; data keys crypto-shredded (with and without a provider configured);
S3 objects, S3 prefixes and local upload files deleted; external revocation
before any DB change; abort on ANY error with nothing stamped; storage failure
leaves the founder un-stamped and retried; idempotent re-runs; the sweep
endpoint reports error TYPES only.

Opt-in: ALLY_DAY4_PG_DSN must name a throwaway database (*test* / *scratch*).
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from datetime import datetime, timezone

import pytest
from app.core.config import settings
from app.core.crypto import factory
from app.db.session import set_admin_rls_context
from app.privacy import deletion_executor as ex
from app.privacy.deletion_executor import AccountDeletionExecutor, ErasureIncomplete
from app.privacy.erasure_external import ExternalErasureError
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

DSN = os.environ.get("ALLY_DAY4_PG_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="ALLY_DAY4_PG_DSN not set (needs a throwaway Postgres)")

MASTER = base64.urlsafe_b64encode(bytes(range(32))).decode()
SECRET = "I am selling the company and nobody knows yet."


# =============================================================================
# fixtures
# =============================================================================

@pytest.fixture(scope="module")
def engine():
    from tests import day4_pg_harness as harness
    eng = harness.build(DSN)
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def app_engine(engine):
    """Connections that act as the runtime role, as production does."""
    eng = create_engine(DSN)

    @event.listens_for(eng, "connect")
    def _as_ally_app(dbapi_conn, _record):
        with dbapi_conn.cursor() as cur:
            cur.execute("SET ROLE ally_app")
        dbapi_conn.commit()

    yield eng
    eng.dispose()


@pytest.fixture
def job_session(app_engine):
    """A session exactly like the internal-jobs dependency hands the executor."""
    db = sessionmaker(bind=app_engine, autoflush=False)()
    set_admin_rls_context(db)
    yield db
    db.close()


@pytest.fixture
def crypto_on(monkeypatch):
    factory.reset_for_tests()
    monkeypatch.setattr(settings, "ALLY_KEY_PROVIDER", "local")
    monkeypatch.setattr(settings, "ALLY_LOCAL_MASTER_KEY", MASTER)
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    yield
    factory.reset_for_tests()


class FakeStorage:
    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.fail = False

    def put(self, key, content, *, content_type):
        self.objects[key] = content

    def get(self, key):
        return self.objects.get(key)

    def delete(self, key):
        from app.services.object_storage import ObjectStorageError
        if self.fail:
            raise ObjectStorageError("s3: delete failed (simulated)")
        self.objects.pop(key, None)

    def list_keys(self, prefix):
        from app.services.object_storage import ObjectStorageError
        if self.fail:
            raise ObjectStorageError("s3: list failed (simulated)")
        return [k for k in self.objects if k.startswith(prefix)]


class FakeExternal:
    def __init__(self):
        self.calls: list[tuple] = []
        self.fail_identity = False

    def delete_identity(self, user_id):
        self.calls.append(("identity", user_id))
        if self.fail_identity:
            raise ExternalErasureError("identity delete failed (simulated)")
        return "deleted"

    def revoke_calendar(self, db, founder_id):
        self.calls.append(("calendar", founder_id))
        return "revoked"

    def delete_calendar_events(self, db, founder_id, event_ids):
        self.calls.append(("events", founder_id, tuple(sorted(event_ids))))
        return len(event_ids), 0


def _seed_founder(engine, storage: FakeStorage, uploads, *, due=True) -> dict:
    """One founder with a row in (nearly) every founder table, objects in S3 and
    files on local disk. Returns ids for assertions."""
    uid = uuid.uuid4()
    email = f"Founder.{uid.hex[:8]}@Example.test"
    with engine.begin() as c:
        q = lambda sql, **p: c.execute(text(sql), p)
        fid = q("INSERT INTO founders (user_id, full_name, email, phone, business_name, "
                "admin_notes, linkedin_url, website, building_summary, goal_90_day, "
                "avatar_url, avatar_storage_path, deletion_requested_at, deletion_scheduled_at) "
                "VALUES (:u, 'Real Name', :e, '+911234567890', 'Acme', 'vip', "
                "'https://linkedin.example/x', 'https://acme.example', 'we sell', 'raise', "
                "'https://cdn.example/a.png', :avatar, now() - interval '31 days', "
                "now() - interval '1 day') RETURNING founder_id",
                u=uid, e=email, avatar=f"attachments/avatars/PLACEHOLDER/{uid.hex}.png"
                ).scalar_one()
        avatar_key = f"attachments/avatars/{fid}/{fid}.{uid.hex}.png"
        q("UPDATE founders SET avatar_storage_path = :k WHERE founder_id = :f", k=avatar_key, f=fid)
        if not due:
            q("UPDATE founders SET deletion_requested_at = NULL, deletion_scheduled_at = NULL "
              "WHERE founder_id = :f", f=fid)

        cid = q("INSERT INTO conversations (founder_id, conversation_type, external_id, title) "
                "VALUES (:f, 'chat', :x, :t) RETURNING conversation_id",
                f=fid, x=f"c-{uid.hex}", t=SECRET[:40]).scalar_one()
        q("INSERT INTO messages (founder_id, conversation_id, role, content) "
          "VALUES (:f, :c, 'user', :s)", f=fid, c=cid, s=SECRET)
        att_key = f"attachments/{fid}/att-{uid.hex}.pdf"
        q("INSERT INTO file_uploads (founder_id, conversation_id, file_name, file_type, "
          "file_size_bytes, upload_category, external_id, checksum, storage_path) "
          "VALUES (:f, :c, 'cap table.pdf', 'application/pdf', 3, 'file', :x, :ck, :k)",
          f=fid, c=cid, x=f"att-{uid.hex}", ck=uid.hex, k=att_key)
        q("INSERT INTO founder_memory (memory_id, founder_id, memory_type, content, retention, "
          "created_by, updated_by) VALUES (:m, :f, 'strategic', :s, 'long', 'test', 'test')",
          m=f"m-{uid.hex}", f=fid, s=SECRET)
        q("INSERT INTO founder_memory_events (memory_id, founder_id, event_type, timestamp, actor) "
          "VALUES (:m, :f, 'created', now(), 'test')", m=f"m-{uid.hex}", f=fid)
        sid = q("INSERT INTO sessions (founder_id) VALUES (:f) RETURNING session_id",
                f=fid).scalar_one()
        q("INSERT INTO session_context_facts (session_id, token, value) VALUES (:s, 't', 'v')",
          s=str(sid))
        rid = q("INSERT INTO founder_reports (founder_id, session_id, summary, pdf_storage_key) "
                "VALUES (:f, :s, :sum, :k) RETURNING report_id",
                f=fid, s=sid, sum=SECRET, k="PLACEHOLDER").scalar_one()
        pdf_key = f"reports/{rid}/clarity-report.pdf"
        q("UPDATE founder_reports SET pdf_storage_key = :k WHERE report_id = :r", k=pdf_key, r=rid)
        q("INSERT INTO report_shares (founder_id, report_id, share_token, share_url) "
          "VALUES (:f, :r, :t, 'https://x.example/r/t')", f=fid, r=rid, t=f"tok-{uid.hex}")
        q("INSERT INTO internal_intelligence_reports (founder_id, session_id, internal_notes) "
          "VALUES (:f, :s, 'distress')", f=fid, s=sid)
        call = q("INSERT INTO discovery_calls (founder_id, scheduled_at) VALUES (:f, now()) "
                 "RETURNING call_id", f=fid).scalar_one()
        q("INSERT INTO admin_notes (founder_id, note_type, created_by, note_content, "
          "linked_call_id) VALUES (:f, 'general', 'admin', 'note', :c)", f=fid, c=call)
        q("INSERT INTO planning_plans (plan_id, founder_id, title) VALUES (:p, :f, 'plan')",
          p=f"p-{uid.hex}", f=fid)
        q("INSERT INTO planning_goals (goal_id, plan_id, founder_id, title) "
          "VALUES (:g, :p, :f, 'goal')", g=f"g-{uid.hex}", p=f"p-{uid.hex}", f=fid)
        q("INSERT INTO planning_tasks (task_id, goal_id, plan_id, founder_id, title, "
          "calendar_event_id) VALUES (:t, :g, :p, :f, 'call the bank', 'evt-1')",
          t=f"t-{uid.hex}", g=f"g-{uid.hex}", p=f"p-{uid.hex}", f=fid)
        vision_key = f"attachments/vision/{fid}/{fid}.career.{uid.hex}.png"
        q("INSERT INTO vision_territories (founder_id, territory, statement, tag1, tag2, "
          "image_storage_path) VALUES (:f, 'career', 'be free', 'a', 'b', :k)",
          f=fid, k=f"s3:{vision_key}")
        q("INSERT INTO founder_settings (founder_id) VALUES (:f)", f=fid)
        q("INSERT INTO founder_daily_quotes (founder_id, quote_date, surface, quote_id) "
          "VALUES (:f, current_date, 'compass', 'q1')", f=fid)
        q("INSERT INTO support_bot_misses (founder_id, question, reason) "
          "VALUES (:f, 'how do I hide money', 'no_match')", f=fid)
        q("INSERT INTO calendar_connections (connection_id, founder_id, provider, account_email, "
          "access_token_encrypted, refresh_token_encrypted, status, last_error, connected_at, "
          "updated_at) VALUES (:c, :f, 'google', :e, 'x', 'y', 'active', '', now(), now())",
          c=f"cc-{uid.hex}", f=fid, e=email)
        q("INSERT INTO llm_call_log (founder_id, task, provider, model_id, status) "
          "VALUES (:f, 'ally_chat', 'openai', 'm', 'ok')", f=fid)
        q("INSERT INTO notifications (founder_id, type, channel, title, body) "
          "VALUES (:f, 't', 'in_app', 'hi', 'body')", f=fid)
        # RETAIN tables
        q("INSERT INTO audit_logs (founder_id, action, ip_address, browser, action_details) "
          "VALUES (:f, 'login', '203.0.113.9', 'Firefox', CAST(:d AS jsonb))",
          f=fid, d=json.dumps({"email": email, "device": "laptop"}))
        q("INSERT INTO consents (founder_id, privacy_policy_version, terms_version, ip_address, "
          "browser) VALUES (:f, 'v1', 'v1', '203.0.113.9', 'Firefox')", f=fid)
        q("INSERT INTO privacy_requests (founder_id, request_type, request_details, "
          "processing_notes) VALUES (:f, 'restrict_processing', 'please stop, Real Name', 'n')", f=fid)
        q("INSERT INTO subscriptions (founder_id, plan_type, status, cancellation_reason) "
          "VALUES (:f, 'pro', 'cancelled', 'my cofounder left')", f=fid)
        q("INSERT INTO payments (founder_id, amount_inr, status, payment_gateway) "
          "VALUES (:f, 999, 'success', 'razorpay')", f=fid)
        q("INSERT INTO credit_transactions (user_id, admin_id, type, amount, balance_before, "
          "balance_after, reason) VALUES (:f, 1, 'grant', 5, 0, 5, 'goodwill for Real Name')",
          f=fid)
        q("INSERT INTO webhook_logs (source, event_type, gateway_event_id, payload, founder_id) "
          "VALUES ('other', 'user.updated', :g, CAST(:p AS jsonb), :f)",
          g=f"wh-{uid.hex}", p=json.dumps({"record": {"email": email}}), f=fid)
        q("INSERT INTO admin_audit_log (event_id, admin_id, admin_email, admin_role, action, "
          "resource, target_user_id, old_value, new_value, result, timestamp) VALUES "
          "(:e, 1, 'ops@ally.example', 'support', 'user.update', 'users', :f, :o, :n, 'ok', now())",
          e=f"aa-{uid.hex}", f=fid, o=json.dumps({"email": email.lower()}),
          n=json.dumps({"email": email.upper()}))
        q("INSERT INTO data_deletion_requests (founder_id, status, otp_verified, "
          "confirmation_email_sent, requested_at) VALUES (:f, 'grace_period', true, true, now())",
          f=fid)
        q("INSERT INTO waitlist_registrations (email, full_name, status, created_at) "
          "VALUES (:e, 'Real Name', 'approved', now())", e=email.lower())

    for key in (avatar_key, att_key, pdf_key, vision_key,
                f"attachments/{fid}/orphan-old-upload.bin",          # no row names it
                f"attachments/avatars/{fid}/{fid}.old.png"):          # replaced avatar
        storage.put(key, b"bytes", content_type="application/octet-stream")
    (uploads / "avatars" / f"{fid}.{uid.hex}.png").write_bytes(b"x")
    (uploads / "vision" / f"{fid}.career.{uid.hex}.png").write_bytes(b"x")
    return {"fid": fid, "uid": str(uid), "email": email, "rid": rid}


@pytest.fixture
def world(engine, tmp_path):
    uploads = tmp_path / "uploads"
    (uploads / "avatars").mkdir(parents=True)
    (uploads / "vision").mkdir()
    storage = FakeStorage()
    a = _seed_founder(engine, storage, uploads)
    b = _seed_founder(engine, storage, uploads, due=False)
    return {"a": a, "b": b, "storage": storage, "uploads": uploads, "external": FakeExternal()}


def _executor(db, world, **kw):
    return AccountDeletionExecutor(db, external=world["external"], storage=world["storage"],
                                   uploads_root=world["uploads"], **kw)


def _count(engine, table, fid, col="founder_id"):
    with engine.connect() as c:
        return c.execute(text(f'SELECT count(*) FROM "{table}" WHERE {col} = :f'),
                         {"f": fid}).scalar()


def _snapshot_counts(engine, fid):
    from tests import day4_pg_harness as harness
    return {t: _count(engine, t, fid, col) for t, col in harness.founder_scoped_tables(engine).items()}


def _encrypt_for(app_engine, fid):
    """Create real data keys for the founder in two domains."""
    db = sessionmaker(bind=app_engine)()
    set_admin_rls_context(db)
    svc = factory.get_crypto_service(db)
    svc.encrypt("chat", fid, SECRET, table="messages", column="content")
    svc.encrypt("memory", fid, SECRET, table="founder_memory", column="content")
    db.commit()
    db.close()


# =============================================================================
# the full erasure
# =============================================================================

def test_full_erasure_as_ally_app(engine, app_engine, job_session, world, crypto_on):
    a, b = world["a"], world["b"]
    _encrypt_for(app_engine, a["fid"])
    _encrypt_for(app_engine, b["fid"])
    b_before = _snapshot_counts(engine, b["fid"])
    assert job_session.execute(text("SELECT current_user")).scalar() == "ally_app"

    result = _executor(job_session, world).run(a["fid"])

    assert result.status == "executed" and result.executed_at is not None
    assert result.keys_destroyed == 2
    fid = a["fid"]
    for table in ex._HARD_DELETE_TABLES:
        assert _count(engine, table, fid) == 0, table
    with engine.connect() as c:
        one = lambda sql, **p: c.execute(text(sql), {"f": fid, **p}).mappings().first()
        f = one("SELECT * FROM founders WHERE founder_id = :f")
        assert f["email"] == f"deleted-founder-{fid}@erased.ally.local"
        assert f["full_name"] == "Deleted Founder"
        assert str(f["user_id"]) != a["uid"]
        for col in ("phone", "business_name", "admin_notes", "linkedin_url", "website",
                    "building_summary", "goal_90_day", "avatar_url", "avatar_storage_path"):
            assert f[col] is None, col
        assert f["deletion_executed_at"] is not None and f["status"] == "active"
        # RETAIN tables: rows kept, identity scrubbed
        al = one("SELECT ip_address, browser, action_details FROM audit_logs "
                 "WHERE founder_id = :f AND action = 'login'")
        assert (al["ip_address"], al["browser"]) == ("0.0.0.0", None)
        assert "email" not in al["action_details"] and al["action_details"]["device"] == "laptop"
        assert one("SELECT request_details FROM privacy_requests WHERE founder_id = :f"
                   )["request_details"] is None
        assert one("SELECT cancellation_reason FROM subscriptions WHERE founder_id = :f"
                   )["cancellation_reason"] is None
        assert one("SELECT reason FROM credit_transactions WHERE user_id = :f")["reason"] == "[erased]"
        assert one("SELECT payload FROM webhook_logs WHERE founder_id = :f")["payload"] == {}
        aa = one("SELECT old_value, new_value FROM admin_audit_log WHERE target_user_id = :f")
        assert a["email"].lower() not in (aa["old_value"] + aa["new_value"]).lower()
        assert "[erased]" in aa["old_value"] and "[erased]" in aa["new_value"]
        assert one("SELECT count(*) AS n FROM payments WHERE founder_id = :f")["n"] == 1
        assert one("SELECT status FROM data_deletion_requests WHERE founder_id = :f"
                   )["status"] == "completed"
        assert c.execute(text("SELECT count(*) FROM waitlist_registrations WHERE lower(email) = "
                              "lower(:e)"), {"e": a["email"]}).scalar() == 0
        assert c.execute(text("SELECT count(*) FROM session_context_facts sc WHERE NOT EXISTS "
                              "(SELECT 1 FROM sessions s WHERE s.session_id::text = sc.session_id)")
                         ).scalar() == 0
        # crypto-shred: tombstones only
        keys = c.execute(text("SELECT status, wrapped_dek, destroyed_by FROM founder_data_keys "
                              "WHERE founder_id = :f"), {"f": fid}).all()
        assert keys and all(k[0] == "destroyed" and k[1] is None and k[2] == "system:erasure"
                            for k in keys)
        ev = one("SELECT action_details, ip_address FROM audit_logs WHERE founder_id = :f "
                 "AND action = 'account_erased'")
        assert ev["action_details"]["keys_destroyed_count"] == 2
        assert SECRET not in json.dumps(ev["action_details"]) and a["email"] not in json.dumps(
            ev["action_details"])
        assert c.execute(text("SELECT count(*) FROM pending_object_deletions WHERE founder_id = :f"),
                         {"f": fid}).scalar() == 0

    # objects: every A object gone, including ones no row named
    assert not [k for k in world["storage"].objects if f"/{fid}/" in k or f"reports/{a['rid']}/" in k]
    assert not list((world["uploads"] / "avatars").glob(f"{fid}.*"))
    assert not list((world["uploads"] / "vision").glob(f"{fid}.*"))
    # external revocation happened, for A only
    assert ("identity", a["uid"]) in world["external"].calls
    assert ("events", fid, ("evt-1",)) in world["external"].calls
    assert all(call[1] != b["fid"] and call[1] != b["uid"] for call in world["external"].calls)

    # B untouched, objects and files included
    assert _snapshot_counts(engine, b["fid"]) == b_before
    assert [k for k in world["storage"].objects if f"/{b['fid']}/" in k]
    assert list((world["uploads"] / "avatars").glob(f"{b['fid']}.*"))
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM founder_data_keys WHERE founder_id = :f AND "
                              "wrapped_dek IS NOT NULL"), {"f": b["fid"]}).scalar() == 2

    # Idempotent: a second run is a no-op.
    again = _executor(job_session, world).run(fid)
    assert again.status == "already_executed"


def test_erasure_crypto_shreds_even_with_no_provider_configured(
        engine, app_engine, job_session, world, crypto_on, monkeypatch):
    a = world["a"]
    _encrypt_for(app_engine, a["fid"])
    factory.reset_for_tests()
    monkeypatch.setattr(settings, "ALLY_KEY_PROVIDER", "")
    assert not factory.is_configured()

    result = _executor(job_session, world).run(a["fid"])
    assert result.status == "executed" and result.keys_destroyed == 2
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM founder_data_keys WHERE founder_id = :f "
                              "AND wrapped_dek IS NOT NULL"), {"f": a["fid"]}).scalar() == 0


def test_new_keys_are_refused_for_an_erased_founder(engine, app_engine, job_session, world,
                                                    crypto_on):
    from app.core.crypto.errors import KeyDestroyedError
    a = world["a"]
    _encrypt_for(app_engine, a["fid"])
    _executor(job_session, world).run(a["fid"])
    db = sessionmaker(bind=app_engine)()
    set_admin_rls_context(db)
    with pytest.raises(KeyDestroyedError):
        factory.get_crypto_service(db).encrypt("chat", a["fid"], "new", table="messages",
                                               column="content")
    db.close()


def test_without_the_admin_rls_context_the_founder_is_invisible(app_engine, world):
    """The runtime role really is RLS-bound: the same executor with no RLS
    context cannot see the founder at all, and refuses rather than reporting a
    vacuous success (the pre-RLS sweep's failure mode)."""
    from app.privacy.deletion_executor import ErasureError
    db = sessionmaker(bind=app_engine, autoflush=False)()
    try:
        with pytest.raises(ErasureError, match="not found"):
            _executor(db, world).run(world["a"]["fid"])
    finally:
        db.close()


# =============================================================================
# abort on any error (D-92)
# =============================================================================

def _assert_untouched(engine, a, before):
    assert _snapshot_counts(engine, a["fid"]) == before
    with engine.connect() as c:
        row = c.execute(text("SELECT email, deletion_executed_at FROM founders WHERE founder_id = :f"),
                        {"f": a["fid"]}).one()
    assert row.email == a["email"] and row.deletion_executed_at is None


def test_identity_failure_aborts_before_any_database_change(engine, job_session, world):
    a = world["a"]
    before = _snapshot_counts(engine, a["fid"])
    world["external"].fail_identity = True
    with pytest.raises(ExternalErasureError):
        _executor(job_session, world).run(a["fid"])
    _assert_untouched(engine, a, before)
    assert len(world["storage"].objects) == 12


def test_any_database_error_aborts_and_rolls_back(engine, job_session, world, monkeypatch):
    a = world["a"]
    before = _snapshot_counts(engine, a["fid"])
    broken = dict(ex._SCRUB_SQL)
    broken["subscriptions"] = "UPDATE subscriptions SET no_such_column = NULL WHERE founder_id = :fid"
    monkeypatch.setattr(ex, "_SCRUB_SQL", broken)
    with pytest.raises(Exception) as info:
        _executor(job_session, world).run(a["fid"])
    assert not isinstance(info.value, ErasureIncomplete)
    _assert_untouched(engine, a, before)


def test_a_table_missing_from_the_delete_list_fails_the_completeness_check(
        engine, job_session, world, monkeypatch):
    a = world["a"]
    before = _snapshot_counts(engine, a["fid"])
    monkeypatch.setattr(ex, "_HARD_DELETE_TABLES",
                        tuple(t for t in ex._HARD_DELETE_TABLES if t != "support_bot_misses"))
    real_check = AccountDeletionExecutor._check_complete

    def check_with_full_list(self, founder_id, snap):
        monkeypatch.setattr(ex, "_HARD_DELETE_TABLES",
                            ex._HARD_DELETE_TABLES + ("support_bot_misses",))
        return real_check(self, founder_id, snap)

    monkeypatch.setattr(AccountDeletionExecutor, "_check_complete", check_with_full_list)
    with pytest.raises(ErasureIncomplete) as info:
        _executor(job_session, world).run(a["fid"])
    assert info.value.failures == ["support_bot_misses"]
    _assert_untouched(engine, a, before)


# =============================================================================
# storage failures: erased in the DB, not stamped until the objects are gone
# =============================================================================

def test_storage_failure_leaves_the_founder_unstamped_then_completes(engine, job_session, world):
    a = world["a"]
    world["storage"].fail = True
    first = _executor(job_session, world).run(a["fid"])
    assert first.status == "pending_storage" and first.objects_remaining > 0
    assert _count(engine, "messages", a["fid"]) == 0  # the database erasure committed
    with engine.connect() as c:
        assert c.execute(text("SELECT deletion_executed_at FROM founders WHERE founder_id = :f"),
                         {"f": a["fid"]}).scalar() is None
        q = c.execute(text("SELECT kind, last_error_type, attempts FROM pending_object_deletions "
                           "WHERE founder_id = :f AND kind LIKE 's3%'"), {"f": a["fid"]}).all()
    assert q and all(r.last_error_type == "ObjectStorageError" and r.attempts == 1 for r in q)

    # Still due: the sweep finds the founder again.
    from app.privacy.db_repository import SqlAlchemyPrivacyRepository
    assert a["fid"] in SqlAlchemyPrivacyRepository(job_session).find_due_for_deletion(
        datetime.now(timezone.utc))

    world["storage"].fail = False
    second = _executor(job_session, world).run(a["fid"])
    assert second.status == "executed"
    assert not [k for k in world["storage"].objects if f"/{a['fid']}/" in k]
    # The re-run did not touch external systems again: identity was already gone.
    assert sum(1 for c in world["external"].calls if c[0] == "identity") == 1


def test_no_bucket_configured_keeps_row_named_objects_queued(engine, job_session, world):
    a = world["a"]
    result = AccountDeletionExecutor(job_session, external=world["external"], storage=None,
                                     uploads_root=world["uploads"]).run(a["fid"])
    assert result.status == "pending_storage"
    with engine.connect() as c:
        kinds = {r[0] for r in c.execute(text(
            "SELECT DISTINCT last_error_type FROM pending_object_deletions WHERE founder_id = :f"),
            {"f": a["fid"]}).all()}
    assert kinds == {"StorageNotConfigured"}


# =============================================================================
# the sweep endpoint
# =============================================================================

def test_sweep_endpoint_reports_error_types_only(engine, app_engine, world, monkeypatch, caplog):
    import app.api.v1.webhooks.internal_jobs as jobs
    from app.db.session import get_db
    from app.main import app
    from fastapi.testclient import TestClient

    a = world["a"]
    world["external"].fail_identity = True
    monkeypatch.setattr(settings, "INTERNAL_JOBS_SECRET", "s3cret-for-tests")
    monkeypatch.setattr(jobs, "AccountDeletionExecutor",
                        lambda db: _executor(db, world))

    def override():
        db = sessionmaker(bind=app_engine, autoflush=False)()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    try:
        r = TestClient(app).post("/api/v1/internal/jobs/process-deletions",
                                 headers={"X-Internal-Secret": "s3cret-for-tests"})
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert r.status_code == 200
    body = r.json()
    row = next(x for x in body["results"] if x["founder_id"] == a["fid"])
    assert row == {"founder_id": a["fid"], "status": "failed", "error_type": "ExternalErasureError"}
    assert a["email"] not in r.text and a["email"] not in caplog.text

    bad = TestClient(app).post("/api/v1/internal/jobs/process-deletions",
                               headers={"X-Internal-Secret": "s3cret-for-testsX"})
    assert bad.status_code == 401
