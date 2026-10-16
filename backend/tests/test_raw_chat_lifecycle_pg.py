"""Raw chat hard delete (RC-2, RC-4, RC-6, RC-7, RC-10) through the real API,
on PostgreSQL 16 as ally_app under the founder's own RLS context.

  * DELETE /chat/conversations/{id}?mode=delete removes messages, attachments
    (rows and S3 objects), suggestions and retrieval-log rows in one go, writes
    one content-free audit row, and the conversation is 404 afterwards --
    /restore included.
  * Another founder's conversation id is 404 and deletes nothing.
  * A storage outage never fails the founder's delete; the object stays queued.
  * DELETE /chat/attachments/{id}?mode=delete is hard; the default (archive)
    stays reversible for the composer's rollback.
  * Dashboard, admin timeline and admin chat views list active / non-deleted
    conversations only.

Opt-in: ALLY_DAY4_PG_DSN must name a throwaway database (*test* / *scratch*).
"""

from __future__ import annotations

import os
import uuid

import pytest
from app.core.auth import AuthUser, create_access_token
from app.core.auth import factory as auth_factory
from app.core.config import settings
from app.db.session import get_db
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

DSN = os.environ.get("ALLY_DAY4_PG_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="ALLY_DAY4_PG_DSN not set (needs a throwaway Postgres)")
BASE = "/api/v1/chat"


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


@pytest.fixture
def storage(monkeypatch):
    from app.core.container import container
    from app.services import object_storage
    store = FakeStorage()
    monkeypatch.setattr(object_storage, "build_object_storage", lambda: store)
    monkeypatch.setattr(container, "_object_storage_cached", store, raising=False)
    return store


@pytest.fixture
def client(app_engine, monkeypatch, storage):
    from app.main import app
    monkeypatch.setattr(settings, "AUTH_PROVIDER", "dev")
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    auth_factory.get_auth_provider.cache_clear()

    def override():
        db = sessionmaker(bind=app_engine, autoflush=False)()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    yield TestClient(app)
    app.dependency_overrides.pop(get_db, None)
    auth_factory.get_auth_provider.cache_clear()


def _founder(engine):
    uid = uuid.uuid4()
    with engine.begin() as c:
        fid = c.execute(text("INSERT INTO founders (user_id, full_name, email) VALUES "
                             "(:u, 'F', :e) RETURNING founder_id"),
                        {"u": uid, "e": f"{uid.hex}@t.test"}).scalar_one()
    token, _ = create_access_token(AuthUser(id=str(uid), email=None, provider="dev"))
    return fid, {"Authorization": f"Bearer {token}"}


def _chat(engine, storage, fid, *, status="active"):
    """A conversation with a message, an S3-backed attachment, a suggestion and
    a retrieval-log row."""
    x = uuid.uuid4().hex
    with engine.begin() as c:
        cid = c.execute(text(
            "INSERT INTO conversations (founder_id, conversation_type, external_id, status, title) "
            "VALUES (:f, 'chat', :x, :s, 'my secret plan') RETURNING conversation_id"),
            {"f": fid, "x": x, "s": status}).scalar_one()
        c.execute(text("INSERT INTO messages (founder_id, conversation_id, role, content) "
                       "VALUES (:f, :c, 'user', 'my secret plan')"), {"f": fid, "c": cid})
        key = f"attachments/{fid}/att-{x}.pdf"
        c.execute(text(
            "INSERT INTO file_uploads (founder_id, conversation_id, file_name, file_type, "
            "file_size_bytes, upload_category, external_id, checksum, storage_path) VALUES "
            "(:f, :c, 'plan.pdf', 'application/pdf', 3, 'file', :a, :ck, :k)"),
            {"f": fid, "c": cid, "a": f"att-{x}", "ck": x, "k": key})
        c.execute(text(
            "INSERT INTO suggestions (suggestion_id, founder_id, conversation_id, suggestion_type, "
            "title, body, priority, source, reason_code, reason_description, dedup_key) VALUES "
            "(:s, :f, :x, 'follow_up', 't', 'b', 'low', 'conversation', 'r', 'r', :s)"),
            {"s": f"sg-{x}", "f": fid, "x": x})
        c.execute(text("INSERT INTO rag_retrieval_log (founder_id, conversation_id, query_text, "
                       "retrieved_table) VALUES (:f, :c, 'my secret plan', 'frameworks')"),
                  {"f": fid, "c": cid})
    storage.put(key, b"pdf", content_type="application/pdf")
    return cid, x, f"att-{x}", key


def _counts(engine, fid, cid, x):
    with engine.connect() as c:
        q = lambda sql: c.execute(text(sql), {"f": fid, "c": cid, "x": x}).scalar()
        return {
            "conversations": q("SELECT count(*) FROM conversations WHERE conversation_id = :c"),
            "messages": q("SELECT count(*) FROM messages WHERE conversation_id = :c"),
            "file_uploads": q("SELECT count(*) FROM file_uploads WHERE conversation_id = :c"),
            "suggestions": q("SELECT count(*) FROM suggestions WHERE conversation_id = :x"),
            "rag": q("SELECT count(*) FROM rag_retrieval_log WHERE founder_id = :f "
                     "AND query_text = 'my secret plan'"),
        }


def test_conversation_delete_is_hard_and_final(engine, client, storage):
    fid, h = _founder(engine)
    cid, x, _att, key = _chat(engine, storage, fid)

    r = client.delete(f"{BASE}/conversations/{x}", params={"mode": "delete"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "deleted"
    assert _counts(engine, fid, cid, x) == dict.fromkeys(
        ("conversations", "messages", "file_uploads", "suggestions", "rag"), 0)
    assert key not in storage.objects

    with engine.connect() as c:
        audit = c.execute(text("SELECT action_details FROM audit_logs WHERE founder_id = :f "
                               "AND action = 'conversation_deleted'"), {"f": fid}).scalar_one()
        assert audit == {"messages_count": 1, "attachments_count": 1}
        assert c.execute(text("SELECT count(*) FROM pending_object_deletions WHERE founder_id = :f"),
                         {"f": fid}).scalar() == 0

    assert client.get(f"{BASE}/conversations/{x}", headers=h).status_code == 404
    assert client.post(f"{BASE}/conversations/{x}/restore", headers=h).status_code == 404


def test_another_founders_conversation_is_404_and_untouched(engine, client, storage):
    owner, _ = _founder(engine)
    _, intruder = _founder(engine)
    cid, x, att, key = _chat(engine, storage, owner)
    before = _counts(engine, owner, cid, x)

    assert client.delete(f"{BASE}/conversations/{x}", params={"mode": "delete"},
                         headers=intruder).status_code == 404
    assert client.delete(f"{BASE}/attachments/{att}", params={"mode": "delete"},
                         headers=intruder).status_code == 404
    assert _counts(engine, owner, cid, x) == before and key in storage.objects


def test_a_storage_outage_never_fails_the_delete(engine, client, storage):
    fid, h = _founder(engine)
    cid, x, _att, key = _chat(engine, storage, fid)
    storage.fail = True
    r = client.delete(f"{BASE}/conversations/{x}", params={"mode": "delete"}, headers=h)
    assert r.status_code == 200
    assert _counts(engine, fid, cid, x)["conversations"] == 0
    with engine.connect() as c:
        queued = c.execute(text("SELECT ref, last_error_type FROM pending_object_deletions "
                                "WHERE founder_id = :f"), {"f": fid}).all()
    assert [(q.ref, q.last_error_type) for q in queued] == [(key, "ObjectStorageError")]


def test_attachment_delete_is_hard_and_archive_stays_reversible(engine, client, storage):
    fid, h = _founder(engine)
    cid, x, att, key = _chat(engine, storage, fid)

    archived = client.delete(f"{BASE}/attachments/{att}", headers=h)
    assert archived.status_code == 200 and archived.json()["status"] == "archived"
    assert client.post(f"{BASE}/attachments/{att}/restore", headers=h).json()["status"] == "active"

    gone = client.delete(f"{BASE}/attachments/{att}", params={"mode": "delete"}, headers=h)
    assert gone.status_code == 200 and gone.json()["status"] == "deleted"
    assert _counts(engine, fid, cid, x)["file_uploads"] == 0 and key not in storage.objects
    assert client.get(f"{BASE}/attachments/{att}", headers=h).status_code == 404
    assert client.post(f"{BASE}/attachments/{att}/restore", headers=h).status_code == 404
    assert _counts(engine, fid, cid, x)["messages"] == 1  # the conversation is untouched


def test_a_legacy_soft_deleted_conversation_cannot_be_restored(engine, client, storage):
    fid, h = _founder(engine)
    _, x, _, _ = _chat(engine, storage, fid, status="deleted")
    assert client.post(f"{BASE}/conversations/{x}/restore", headers=h).status_code in (404, 409)


def test_listings_show_only_live_conversations(engine, app_engine, storage):
    from app.admin.conversations import (
        SqlAlchemyConversationReadRepository as AdminChats,
    )
    from app.api.v1.dashboard.repository import DashboardRepository
    from app.db.session import set_admin_rls_context

    fid, _ = _founder(engine)
    _chat(engine, storage, fid)
    _chat(engine, storage, fid, status="archived")
    deleted_cid, _, _, _ = _chat(engine, storage, fid, status="deleted")

    db = sessionmaker(bind=app_engine)()
    set_admin_rls_context(db)
    try:
        recent = DashboardRepository().recent_conversations(db, fid, limit=10)
        assert len(recent) == 1
        views, total = AdminChats(db).list_for_founder(fid)
        assert total == 2 and str(deleted_cid) not in {v.conversation_id for v in views}
        assert AdminChats(db).get_with_messages(deleted_cid) is None
    finally:
        db.close()
