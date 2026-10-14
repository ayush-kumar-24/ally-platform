"""Public report shares without the admin RLS context (D-102), on PostgreSQL 16
as ally_app.

The token is resolved by public.resolve_report_share (SECURITY DEFINER); the
request is then bound to the share OWNER's RLS context. So a share link can
read its owner's report -- and nothing belonging to anyone else, and the
request is never an admin.

Opt-in: ALLY_DAY4_PG_DSN must name a throwaway database (*test* / *scratch*).
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from app.api.v1.reports.repository import reports_repository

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


@pytest.fixture(scope="module")
def world(engine, tmp_path_factory):
    from tests.test_erasure_pg import FakeStorage, _seed_founder
    uploads = tmp_path_factory.mktemp("uploads")
    (uploads / "avatars").mkdir()
    (uploads / "vision").mkdir()
    a = _seed_founder(engine, FakeStorage(), uploads, due=False)
    b = _seed_founder(engine, FakeStorage(), uploads, due=False)
    with engine.connect() as c:
        for f in (a, b):
            f["token"] = c.execute(text("SELECT share_token FROM report_shares WHERE founder_id = :f"),
                                   {"f": f["fid"]}).scalar_one()
    return {"a": a, "b": b}


def _session(app_engine):
    return sessionmaker(bind=app_engine, autoflush=False)()


def test_a_valid_token_binds_the_request_to_the_owner_only(engine, app_engine, world):
    a, b = world["a"], world["b"]
    db = _session(app_engine)
    try:
        share = reports_repository.get_active_share(db, a["token"])
        assert share is not None and share.founder_id == a["fid"]
        assert db.execute(text("SELECT current_setting('app.current_admin', true)")).scalar() in (None, "")
        assert db.execute(text("SELECT count(*) FROM founder_reports WHERE founder_id = :f"),
                          {"f": a["fid"]}).scalar() == 1
        assert db.execute(text("SELECT count(*) FROM founder_reports WHERE founder_id = :f"),
                          {"f": b["fid"]}).scalar() == 0
        assert db.execute(text("SELECT count(*) FROM messages WHERE founder_id = :f"),
                          {"f": b["fid"]}).scalar() == 0
    finally:
        db.close()
    with engine.connect() as c:
        assert c.execute(text("SELECT access_count FROM report_shares WHERE share_token = :t"),
                         {"t": a["token"]}).scalar() == 1


@pytest.mark.parametrize("token", ["", "short", "x" * 32, "y" * 300])
def test_an_unknown_token_resolves_to_nothing(app_engine, world, token):
    db = _session(app_engine)
    try:
        assert reports_repository.get_active_share(db, token) is None
        assert db.execute(text("SELECT count(*) FROM founder_reports")).scalar() == 0
    finally:
        db.close()


@pytest.mark.parametrize("change", ["is_active = false", "expires_at = now() - interval '1 minute'"])
def test_a_revoked_or_expired_share_resolves_to_nothing(engine, app_engine, world, change):
    b = world["b"]
    with engine.begin() as c:
        c.execute(text(f"UPDATE report_shares SET {change} WHERE founder_id = :f"), {"f": b["fid"]})
    db = _session(app_engine)
    try:
        assert reports_repository.get_active_share(db, b["token"]) is None
    finally:
        db.close()
        with engine.begin() as c:
            c.execute(text("UPDATE report_shares SET is_active = true, expires_at = now() + "
                           "interval '30 days' WHERE founder_id = :f"), {"f": b["fid"]})


def test_ally_app_cannot_read_share_rows_without_the_function(app_engine, world):
    db = _session(app_engine)
    try:
        assert db.execute(text("SELECT count(*) FROM report_shares WHERE share_token = :t"),
                          {"t": world["a"]["token"]}).scalar() == 0
    finally:
        db.close()


def test_execute_is_not_granted_to_public(engine):
    with engine.connect() as c:
        acl = c.execute(text("SELECT proacl::text FROM pg_proc WHERE proname = "
                             "'resolve_report_share'")).scalar()
    entries = acl.strip("{}").split(",")
    assert any(e.startswith("ally_app=X") for e in entries)
    assert not any(e.startswith("=") for e in entries), f"EXECUTE granted to PUBLIC: {acl}"


def test_the_public_share_route_serves_the_owner_report_as_ally_app(app_engine, world):
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app

    def override():
        db = _session(app_engine)
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    try:
        client = TestClient(app, raise_server_exceptions=False)
        ok = client.get(f"/api/v1/reports/shared/{world['a']['token']}")
        missing = client.get(f"/api/v1/reports/shared/{'z' * 32}")
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert ok.status_code == 200, ok.text[:300]
    assert set(ok.json()) == {"variant", "sections"}
    assert missing.status_code == 404
