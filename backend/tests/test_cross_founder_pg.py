"""Cross-founder isolation (DAY1_SECURITY_DECISIONS.md §I, D-100 / D-102 /
D-104) on PostgreSQL 16, as the runtime role `ally_app`, against the REAL RLS
migrations (tests/day4_pg_harness.py).

Founders A and B each have a row in (nearly) every founder table. Then:

  1. Raw RLS. Every table that carries a founder id has RLS enabled and an
     ally_app policy keyed on get_founder_id(). Under B's RLS context, B
     selects none of A's rows, and B's UPDATE / DELETE touch none of them;
     B cannot INSERT a row in A's name. Under A's context A sees all of its
     own rows, and the system (admin) context sees both.
  2. Routes. B's token on every founder route that takes a resource id, with
     A's ids: never 2xx, 404 for an id B does not own (D-100), and A's data is
     byte-for-byte unchanged afterwards.
  3. Admin. A non-admin token on every /admin route -- resolved through the
     real PanelRegistry and the real dependency chain, no overrides -- is
     refused (403, or 401 where the route has its own auth).

Opt-in: ALLY_DAY4_PG_DSN must name a throwaway database (*test* / *scratch*).
"""

from __future__ import annotations

import os
import re

import pytest
from app.core.auth import AuthUser, create_access_token
from app.core.auth import factory as auth_factory
from app.core.config import settings
from app.db.session import get_db, set_admin_rls_context, set_founder_rls_context
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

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
    storage = FakeStorage()
    a = _seed_founder(engine, storage, uploads, due=False)
    b = _seed_founder(engine, storage, uploads, due=False)
    with engine.begin() as c:
        # Pro, so plan gates pass and ownership is what is under test.
        c.execute(text("UPDATE founders SET plan_type = 'pro', profile_completed = true "
                       "WHERE founder_id IN (:a, :b)"), {"a": a["fid"], "b": b["fid"]})
        for f in (a, b):
            f["call_id"] = c.execute(text("SELECT call_id FROM discovery_calls WHERE founder_id "
                                          "= :f"), {"f": f["fid"]}).scalar_one()
            f["notification_id"] = c.execute(text(
                "SELECT notification_id FROM notifications WHERE founder_id = :f"),
                {"f": f["fid"]}).scalar_one()
            f["share_token"] = c.execute(text("SELECT share_token FROM report_shares WHERE "
                                              "founder_id = :f"), {"f": f["fid"]}).scalar_one()
            f["suggestion_id"] = None
    return {"a": a, "b": b}


def _tables(engine):
    from tests import day4_pg_harness as harness
    return harness.founder_scoped_tables(engine)


def _app_session(app_engine):
    return sessionmaker(bind=app_engine, autoflush=False)()


def _owner_counts(engine, fid) -> dict[str, int]:
    with engine.connect() as c:
        return {t: c.execute(text(f'SELECT count(*) FROM "{t}" WHERE {col} = :f'), {"f": fid}).scalar()
                for t, col in _tables(engine).items()}


# =============================================================================
# 1. raw RLS
# =============================================================================

def test_every_founder_table_has_rls_and_an_ally_app_policy(engine):
    missing = []
    with engine.connect() as c:
        for table, column in _tables(engine).items():
            rls = c.execute(text("SELECT relrowsecurity FROM pg_class WHERE oid = "
                                 "to_regclass(:t)"), {"t": f"public.{table}"}).scalar()
            quals = [q for (q,) in c.execute(text(
                "SELECT qual FROM pg_policies WHERE schemaname = 'public' AND tablename = :t "
                "AND 'ally_app' = ANY(roles) AND cmd = 'ALL'"), {"t": table}).all()]
            if not rls or not any(q and "get_founder_id()" in q and column in q for q in quals):
                missing.append(table)
    assert not missing, f"founder tables without ally_app founder isolation: {missing}"


def test_ally_app_cannot_bypass_the_policies_at_all(engine):
    """A policy is only worth what the role cannot step around (D-102).

    BYPASSRLS, superuser, or owning a founder table without FORCE ROW LEVEL
    SECURITY each make every policy above inert, and none of them shows up in
    pg_policies. The harness refuses to build such a schema, so this asserting
    separately is deliberate: it names the invariant in CI output and in the
    security report rather than leaving it as a fixture error.

    It speaks for this schema only. Ownership and role attributes in staging
    and production come from infrastructure, not the migration chain, so they
    need the same two checks run against them directly.
    """
    from tests import day4_pg_harness as harness
    assert harness.rls_bypass_violations(engine) == []


def test_founder_b_reads_none_of_founder_a_rows(engine, app_engine, world):
    a, b = world["a"], world["b"]
    seeded = {t: n for t, n in _owner_counts(engine, a["fid"]).items() if n}
    assert len(seeded) >= 30, "the seed must cover most founder tables to mean anything"

    db = _app_session(app_engine)
    try:
        set_founder_rls_context(db, b["uid"])
        leaks = {t: db.execute(text(f'SELECT count(*) FROM "{t}" WHERE {col} = :f'),
                               {"f": a["fid"]}).scalar()
                 for t, col in _tables(engine).items()}
        assert {t: n for t, n in leaks.items() if n} == {}
        db.rollback()

        set_founder_rls_context(db, a["uid"])
        own = {t: db.execute(text(f'SELECT count(*) FROM "{t}" WHERE {col} = :f'),
                             {"f": a["fid"]}).scalar() for t, col in _tables(engine).items()}
        assert {t: own[t] for t in seeded} == seeded
    finally:
        db.close()


def test_founder_b_cannot_change_or_forge_founder_a_rows(engine, app_engine, world):
    a, b = world["a"], world["b"]
    before = _owner_counts(engine, a["fid"])
    db = _app_session(app_engine)
    try:
        set_founder_rls_context(db, b["uid"])
        for table, col in _tables(engine).items():
            assert db.execute(text(f'DELETE FROM "{table}" WHERE {col} = :f'),
                              {"f": a["fid"]}).rowcount == 0, table
        assert db.execute(text("UPDATE founders SET full_name = 'pwned' WHERE founder_id = :f"),
                          {"f": a["fid"]}).rowcount == 0
        db.commit()
        set_founder_rls_context(db, b["uid"])
        with pytest.raises(Exception, match="row-level security"):
            db.execute(text("INSERT INTO conversations (founder_id, conversation_type, "
                            "external_id) VALUES (:f, 'chat', 'forged')"), {"f": a["fid"]})
        db.rollback()
    finally:
        db.close()
    assert _owner_counts(engine, a["fid"]) == before


def test_session_context_facts_are_isolated_through_their_session(engine, app_engine, world):
    """session_context_facts has no founder_id, so the founder-table checks above
    never looked at it -- which is how production ended up with RLS off on it
    (a3c6e19f72d4). Its policy defers to `sessions`; prove that holds."""
    a, b = world["a"], world["b"]

    def facts_of(fid):
        with engine.connect() as c:
            return c.execute(text(
                "SELECT f.session_id FROM session_context_facts f JOIN sessions s "
                "ON s.session_id::text = f.session_id WHERE s.founder_id = :f"),
                {"f": fid}).scalars().all()

    a_sessions, b_sessions = facts_of(a["fid"]), facts_of(b["fid"])
    assert a_sessions and b_sessions, "the seed must give both founders a session fact"
    a_sid = a_sessions[0]

    db = _app_session(app_engine)
    try:
        assert db.execute(text("SELECT count(*) FROM session_context_facts")).scalar() == 0
        db.rollback()

        set_founder_rls_context(db, b["uid"])
        visible = db.execute(text("SELECT session_id FROM session_context_facts")).scalars().all()
        assert sorted(visible) == sorted(b_sessions)
        assert db.execute(text("UPDATE session_context_facts SET value = 'pwned' "
                               "WHERE session_id = :s"), {"s": a_sid}).rowcount == 0
        assert db.execute(text("DELETE FROM session_context_facts WHERE session_id = :s"),
                          {"s": a_sid}).rowcount == 0
        db.commit()

        set_founder_rls_context(db, b["uid"])
        with pytest.raises(Exception, match="row-level security"):
            db.execute(text("INSERT INTO session_context_facts (session_id, token, value) "
                            "VALUES (:s, 't', 'forged')"), {"s": a_sid})
        db.rollback()

        set_admin_rls_context(db)
        seen = set(db.execute(text("SELECT session_id FROM session_context_facts")).scalars())
        assert set(a_sessions) | set(b_sessions) <= seen
    finally:
        db.close()
    assert facts_of(a["fid"]) == a_sessions


def test_no_context_sees_nothing_and_the_system_context_sees_both(engine, app_engine, world):
    a, b = world["a"], world["b"]
    db = _app_session(app_engine)
    try:
        assert db.execute(text("SELECT count(*) FROM conversations")).scalar() == 0
        db.rollback()
        set_admin_rls_context(db)
        n = db.execute(text("SELECT count(DISTINCT founder_id) FROM conversations WHERE "
                            "founder_id IN (:a, :b)"), {"a": a["fid"], "b": b["fid"]}).scalar()
        assert n == 2
    finally:
        db.close()


# =============================================================================
# 2. routes (D-100, D-104)
# =============================================================================

@pytest.fixture(scope="module")
def client(app_engine):
    from app.main import app

    saved = (settings.AUTH_PROVIDER, settings.ENVIRONMENT)
    settings.AUTH_PROVIDER, settings.ENVIRONMENT = "dev", "development"
    auth_factory.get_auth_provider.cache_clear()

    def override():
        db = sessionmaker(bind=app_engine, autoflush=False)()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.pop(get_db, None)
    settings.AUTH_PROVIDER, settings.ENVIRONMENT = saved
    auth_factory.get_auth_provider.cache_clear()


def _headers(f):
    token, _ = create_access_token(AuthUser(id=f["uid"], email=None, provider="dev"))
    return {"Authorization": f"Bearer {token}"}


def _a_ids(a) -> dict[str, str]:
    u = a["uid"].replace("-", "")
    return {"conversation_id": f"c-{u}", "attachment_id": f"att-{u}", "report_id": str(a["rid"]),
            "plan_id": f"p-{u}", "goal_id": f"g-{u}", "task_id": f"t-{u}",
            "call_id": str(a["call_id"]), "notification_id": str(a["notification_id"]),
            "token": a["share_token"], "suggestion_id": f"sg-{u}", "achievement_id": "ach-1",
            "reminder_id": "rem-1"}


# Minimal valid bodies, so request validation (422) passes and the ownership
# check is what answers.
_BODIES = {
    ("post", "/api/v1/chat/attachments/{attachment_id}/link"): {"message_id": "1"},
    ("patch", "/api/v1/chat/conversations/{conversation_id}"): {"title": "renamed by B"},
    ("put", "/api/v1/chat/conversations/{conversation_id}/memory"): {"remember": False},
    ("post", "/api/v1/chat/suggestions/{suggestion_id}/feedback"): {"feedback": "ignored"},
    ("post", "/api/v1/discovery/calls/{call_id}/reschedule"):
        {"scheduled_at": "2099-01-05T10:00:00+00:00"},
    ("post", "/api/v1/planning/goals/{goal_id}/tasks"): {"title": "task by B"},
    ("post", "/api/v1/planning/plans/{plan_id}/goals"): {"title": "goal by B"},
    ("post", "/api/v1/planning/tasks/{task_id}/reminders"):
        {"remind_at": "2099-01-05T09:00:00+00:00"},
}


# Routes keyed by something that is not founder-owned, or by the caller's own
# per-founder key: a 2xx there acts on B's own data, which is correct.
_NOT_OWNERSHIP_ROUTES = re.compile(
    r"^/api/v1/(knowledge/|frameworks/|plans/me/|vision/territories/|reports/shared/)")


def _founder_routes():
    from app.main import app
    for path, ops in sorted(app.openapi()["paths"].items()):
        if "{" not in path or any(x in path for x in ("/admin", "/internal", "/webhooks")):
            continue
        if _NOT_OWNERSHIP_ROUTES.match(path):
            continue
        for method in ops:
            yield method, path


def test_founder_b_gets_404_for_every_founder_a_resource(engine, client, world):
    a, b = world["a"], world["b"]
    ids = _a_ids(a)
    before = _owner_counts(engine, a["fid"])
    h = _headers(b)
    problems = []
    checked = 0
    for method, path in _founder_routes():
        url = re.sub(r"\{(\w+)\}", lambda m: ids.get(m.group(1), "1"), path)
        r = client.request(method.upper(), url, headers=h, json=_BODIES.get((method, path), {}))
        checked += 1
        if 200 <= r.status_code < 300:
            problems.append(f"{method.upper()} {path} -> {r.status_code} (served A's resource)")
        elif r.status_code != 404:
            problems.append(f"{method.upper()} {path} -> {r.status_code} (D-100 wants 404)")
    assert checked >= 30
    assert not problems, "\n".join(problems)
    assert _owner_counts(engine, a["fid"]) == before


def test_founder_a_can_reach_its_own_resources(client, world):
    """The negative test is only meaningful if the same ids work for their
    owner -- otherwise every 404 above could just be a broken route."""
    a = world["a"]
    ids = _a_ids(a)
    h = _headers(a)
    for url in (f"/api/v1/chat/conversations/{ids['conversation_id']}",
                f"/api/v1/chat/conversations/{ids['conversation_id']}/messages",
                f"/api/v1/chat/attachments/{ids['attachment_id']}",
                f"/api/v1/discovery/calls/{ids['call_id']}",
                f"/api/v1/reports/{ids['report_id']}/shares"):
        assert client.get(url, headers=h).status_code == 200, url


# =============================================================================
# 3. admin routes (D-104): the real PanelRegistry, no overrides
# =============================================================================

def test_a_non_admin_token_is_refused_on_every_admin_route(client, world, monkeypatch):
    from app.main import app
    # The panel allowlist is read from the environment by the real registry.
    monkeypatch.setenv("GOXL_ADMIN_PANEL_USERS", "")
    h = _headers(world["b"])
    paths = app.openapi()["paths"]
    problems, checked = [], 0
    for path, ops in sorted(paths.items()):
        if not path.startswith("/api/v1/admin"):
            continue
        url = re.sub(r"\{\w+\}", "1", path)
        for method in ops:
            r = client.request(method.upper(), url, headers=h, json={})
            checked += 1
            if r.status_code not in (401, 403):
                problems.append(f"{method.upper()} {path} -> {r.status_code}")
    assert checked >= 40
    assert not problems, "\n".join(problems)
