"""D-91 on PostgreSQL 16 as ally_app: what a pending-deletion or erased
founder's tokens can still do.

  * Inside the grace window: sign-in, refresh and the privacy routes work (the
    frontend's DeletionPendingGate needs /privacy/status and cancel); every
    other founder route is 403 until the founder cancels.
  * After erasure: every route, refresh and resume refuse the old tokens, and
    an upstream token minted before the IdP user was deleted cannot provision
    a fresh founder row.

Requests run through the real app and auth dependencies with get_db bound to
an ally_app session, so RLS is in force exactly as in production.

Opt-in: ALLY_DAY4_PG_DSN must name a throwaway database (*test* / *scratch*).
"""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from app.core.auth import AuthUser, create_access_token, create_refresh_token
from app.core.auth import factory as auth_factory
from app.core.config import settings
from app.db.session import get_db, set_admin_rls_context

DSN = os.environ.get("ALLY_DAY4_PG_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="ALLY_DAY4_PG_DSN not set (needs a throwaway Postgres)")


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
def client(app_engine, monkeypatch):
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


def _founder(engine, *, pending=False) -> tuple[int, str]:
    uid = uuid.uuid4()
    with engine.begin() as c:
        fid = c.execute(text(
            "INSERT INTO founders (user_id, full_name, email, deletion_requested_at, "
            "deletion_scheduled_at) VALUES (:u, 'F', :e, "
            + ("now(), now() + interval '30 days'" if pending else "NULL, NULL")
            + ") RETURNING founder_id"), {"u": uid, "e": f"{uid.hex}@t.test"}).scalar_one()
    return fid, str(uid)


def _bearer(uid: str) -> dict:
    token, _ = create_access_token(AuthUser(id=uid, email=None, provider="dev"))
    return {"Authorization": f"Bearer {token}"}


def test_an_active_founder_is_unaffected(engine, client):
    _, uid = _founder(engine)
    assert client.get("/api/v1/profile", headers=_bearer(uid)).status_code == 200


def test_pending_deletion_reaches_only_auth_and_privacy_routes(engine, client):
    _, uid = _founder(engine, pending=True)
    h = _bearer(uid)

    blocked = client.get("/api/v1/profile", headers=h)
    assert blocked.status_code == 403
    assert "scheduled for deletion" in blocked.text

    status = client.get("/api/v1/privacy/status", headers=h)
    assert status.status_code == 200, status.text
    assert status.json()["state"]["deletion_pending"] is True
    assert client.get("/api/v1/auth/me", headers=h).status_code == 200

    cancel = client.post("/api/v1/privacy/account/cancel-deletion", headers=h, json={})
    assert cancel.status_code == 200
    assert client.get("/api/v1/profile", headers=h).status_code == 200


def test_pending_deletion_can_still_refresh_to_reach_the_cancel_screen(engine, client):
    _, uid = _founder(engine, pending=True)
    refresh, _ = create_refresh_token(AuthUser(id=uid, email=None, provider="dev"))
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 200, r.text


def _erase(app_engine, fid):
    from app.privacy.deletion_executor import AccountDeletionExecutor

    class _NoExternal:
        def delete_identity(self, user_id):
            return "not_applicable"

        def revoke_calendar(self, db, founder_id):
            return "absent"

        def delete_calendar_events(self, db, founder_id, event_ids):
            return 0, 0

    db = sessionmaker(bind=app_engine, autoflush=False)()
    set_admin_rls_context(db)
    try:
        result = AccountDeletionExecutor(db, external=_NoExternal(), storage=None).run(fid)
    finally:
        db.close()
    assert result.status == "executed"


def test_an_erased_founders_tokens_are_refused_everywhere(engine, app_engine, client):
    fid, uid = _founder(engine, pending=True)
    access = _bearer(uid)
    refresh, _ = create_refresh_token(AuthUser(id=uid, email=None, provider="dev"))
    _erase(app_engine, fid)

    for path in ("/api/v1/profile", "/api/v1/privacy/status", "/api/v1/auth/me"):
        r = client.get(path, headers=access)
        assert r.status_code == 403 and "deleted" in r.text, path
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": refresh}).status_code == 403
    assert client.post("/api/v1/auth/resume", json={"refresh_token": refresh}).status_code == 403

    # No row carries the old identity, and only a hash of it is kept.
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM founders WHERE user_id = :u"),
                         {"u": uid}).scalar() == 0
        hashes = [r[0] for r in c.execute(text("SELECT identity_hash FROM erased_identities")).all()]
    assert hashes and all(uid not in h and len(h) == 64 for h in hashes)


def test_an_erased_identity_cannot_provision_a_new_founder(engine, app_engine, client, monkeypatch):
    fid, uid = _founder(engine, pending=True)
    _erase(app_engine, fid)
    from app.core.auth.dependencies import identity_is_erased
    db = sessionmaker(bind=app_engine)()
    try:
        assert identity_is_erased(db, uid) is True
        assert identity_is_erased(db, str(uuid.uuid4())) is False
    finally:
        db.close()

    r = client.post("/api/v1/auth/session", headers={"Authorization": f"Bearer {uid}"})
    assert r.status_code == 403
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM founders WHERE user_id = :u"),
                         {"u": uid}).scalar() == 0


def test_ally_app_cannot_tombstone_an_identity_without_the_system_context(app_engine):
    from sqlalchemy.exc import ProgrammingError

    from app.lifecycle import erased_identities
    db = sessionmaker(bind=app_engine)()
    try:
        with pytest.raises(ProgrammingError, match="row-level security"):
            erased_identities.record(db, str(uuid.uuid4()))
            db.flush()
        db.rollback()
    finally:
        db.close()
