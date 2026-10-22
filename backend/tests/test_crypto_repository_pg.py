"""founder_data_keys against a REAL PostgreSQL: the migration, its constraints,
row level security as the `ally_app` runtime role, and the SQL repository's
transaction semantics.

Opt-in: runs only when ALLY_CRYPTO_PG_DSN points at a THROWAWAY database whose
name contains "test" or "scratch" (the test creates a stub `founders` table, a
stub `get_founder_id()`, the `ally_app` role, and drops `founder_data_keys` when
it finishes). CI runs it in the `crypto-postgres` job against a postgres:16
service container. The main backend CI job has no Postgres, so it is skipped
there -- it is NOT a substitute for checking the real RDS role and policies
([UNKNOWN] J-2 in docs/security/DAY1_SECURITY_DECISIONS.md).
"""

from __future__ import annotations

import importlib.util
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import sessionmaker

from app.core.crypto.cache import DataKeyCache
from app.core.crypto.domains import DataDomain
from app.core.crypto.errors import KeyDestroyedError
from app.core.crypto.providers import LocalKeyProvider
from app.core.crypto.repository import SqlFounderDataKeyRepository
from app.core.crypto.service import CryptoService
from app.db.session import set_admin_rls_context, set_founder_rls_context

DSN = os.environ.get("ALLY_CRYPTO_PG_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="ALLY_CRYPTO_PG_DSN not set (needs a throwaway Postgres)")

MIGRATION = next((Path(__file__).resolve().parents[1] / "alembic" / "versions")
                 .glob("*c4e7a2d91f30_founder_data_keys.py"))
REPAIR_MIGRATION = next((Path(__file__).resolve().parents[1] / "alembic" / "versions")
                        .glob("*7a4e2d91c6b3_revoke_founder_data_keys_delete.py"))
MASTER = bytes(range(32))
LOC = {"table": "messages", "column": "content"}


def _load_migration(path=MIGRATION):
    spec = importlib.util.spec_from_file_location("founder_data_keys_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine, fn_name: str, path=MIGRATION) -> None:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    migration = _load_migration(path)
    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(migration, fn_name)()


@pytest.fixture(scope="module")
def engine():
    db_name = make_url(DSN).database or ""
    if "test" not in db_name and "scratch" not in db_name:
        pytest.skip("refusing to run against a database not named *test* / *scratch*")
    eng = create_engine(DSN)
    with eng.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS founder_data_keys"))
        conn.execute(text("""
            DO $$ BEGIN
              IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ally_app') THEN
                CREATE ROLE ally_app NOLOGIN NOBYPASSRLS;
              END IF;
            END $$"""))
        conn.execute(text("GRANT ally_app TO CURRENT_USER"))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS founders (
              founder_id serial PRIMARY KEY, user_id uuid UNIQUE NOT NULL)"""))
        conn.execute(text("""
            CREATE OR REPLACE FUNCTION public.get_founder_id() RETURNS integer
            LANGUAGE sql STABLE SECURITY DEFINER AS $$
              SELECT founder_id FROM founders
               WHERE user_id = NULLIF(current_setting('app.current_founder_uuid', true), '')::uuid
            $$"""))
    _run(eng, "upgrade")
    yield eng
    _run(eng, "downgrade")
    eng.dispose()


@pytest.fixture
def founders(engine):
    made = []
    with engine.begin() as conn:
        for _ in range(2):
            uid = uuid.uuid4()
            fid = conn.execute(text("INSERT INTO founders (user_id) VALUES (:u) RETURNING founder_id"),
                               {"u": uid}).scalar_one()
            made.append((fid, str(uid)))
    yield made


@pytest.fixture
def Session(engine):
    return sessionmaker(bind=engine, autoflush=False)


def _service(db, cache=None):
    return CryptoService(provider=LocalKeyProvider(MASTER), repository=SqlFounderDataKeyRepository(db),
                         cache=cache or DataKeyCache(), env="test")


# --- migration ---------------------------------------------------------------------

def test_migration_creates_the_table_with_rls_and_least_privilege_grants(engine):
    with engine.connect() as conn:
        rls = conn.execute(text(
            "SELECT relrowsecurity FROM pg_class WHERE relname = 'founder_data_keys'")).scalar_one()
        policies = conn.execute(text(
            "SELECT policyname, roles::text FROM pg_policies WHERE tablename = 'founder_data_keys'")).all()
        grants = {r[0] for r in conn.execute(text(
            "SELECT privilege_type FROM information_schema.role_table_grants "
            "WHERE table_name = 'founder_data_keys' AND grantee = 'ally_app'"))}
    assert rls is True
    assert policies == [("ally_founder_isolation", "{ally_app}")]
    assert grants == {"SELECT", "INSERT", "UPDATE"}  # no DELETE


def test_repair_migration_revokes_accidental_delete_grant(engine):
    with engine.begin() as conn:
        conn.execute(text("GRANT DELETE ON public.founder_data_keys TO ally_app"))
        assert conn.execute(text(
            "SELECT has_table_privilege('ally_app', 'public.founder_data_keys', 'DELETE')"
        )).scalar_one() is True

    _run(engine, "upgrade", REPAIR_MIGRATION)

    with engine.connect() as conn:
        assert conn.execute(text(
            "SELECT has_table_privilege('ally_app', 'public.founder_data_keys', 'DELETE')"
        )).scalar_one() is False


# --- constraints ---------------------------------------------------------------------

def test_only_one_active_key_per_founder_and_domain(engine, founders):
    fid = founders[0][0]
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            for version in (1, 2):
                conn.execute(text(
                    "INSERT INTO founder_data_keys (founder_id, domain, key_version, provider, key_ref, wrapped_dek) "
                    "VALUES (:f, 'chat', :v, 'local', 'r', '\\x00')"), {"f": fid, "v": version})


@pytest.mark.parametrize("sql", [
    # destroyed but still holding key material
    "INSERT INTO founder_data_keys (founder_id, domain, key_version, provider, key_ref, wrapped_dek, status, destroyed_at) "
    "VALUES (:f, 'chat', 1, 'local', 'r', '\\x00', 'destroyed', now())",
    # live key with no material
    "INSERT INTO founder_data_keys (founder_id, domain, key_version, provider, key_ref, wrapped_dek) "
    "VALUES (:f, 'chat', 1, 'local', 'r', NULL)",
    "INSERT INTO founder_data_keys (founder_id, domain, key_version, provider, key_ref, wrapped_dek) "
    "VALUES (:f, 'passwords', 1, 'local', 'r', '\\x00')",
    "INSERT INTO founder_data_keys (founder_id, domain, key_version, provider, key_ref, wrapped_dek) "
    "VALUES (:f, 'chat', 0, 'local', 'r', '\\x00')",
    "INSERT INTO founder_data_keys (founder_id, domain, key_version, provider, key_ref, wrapped_dek) "
    "VALUES (999999, 'chat', 1, 'local', 'r', '\\x00')",
])
def test_constraints_reject_invalid_rows(engine, founders, sql):
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(text(sql), {"f": founders[0][0]})


# --- the service on real Postgres ---------------------------------------------------

def test_round_trip_rotation_and_destruction_on_postgres(Session, founders):
    fid = founders[0][0]
    with Session() as db:
        svc = _service(db)
        v1 = svc.encrypt(DataDomain.CHAT, fid, "hello", **LOC)
        db.commit()
        assert svc.rotate_founder_key(DataDomain.CHAT, fid, actor="system:test", reason="t") == 2
        v2 = svc.encrypt(DataDomain.CHAT, fid, "world", **LOC)
        db.commit()

    with Session() as db:  # a cold process
        svc = _service(db)
        assert svc.decrypt(DataDomain.CHAT, fid, v1, **LOC) == "hello"
        assert svc.decrypt(DataDomain.CHAT, fid, v2, **LOC) == "world"
        receipt = svc.destroy_founder_keys(fid, actor="system:erasure", reason="test", confirm=True)
        db.commit()
        assert receipt.keys_destroyed == 2

    with Session() as db:
        svc = _service(db)
        with pytest.raises(KeyDestroyedError):
            svc.decrypt(DataDomain.CHAT, fid, v1, **LOC)
        row = db.execute(text(
            "SELECT status, wrapped_dek, destroyed_by FROM founder_data_keys "
            "WHERE founder_id = :f AND key_version = 1"), {"f": fid}).one()
        assert (row.status, row.wrapped_dek, row.destroyed_by) == ("destroyed", None, "system:erasure")


def test_a_rolled_back_key_is_never_cached_or_used(Session, founders):
    fid = founders[1][0]
    cache = DataKeyCache()
    with Session() as db:
        _service(db, cache).encrypt(DataDomain.MEMORY, fid, "lost", **LOC)
        db.rollback()
    assert cache.get_active_version(fid, "memory") is None

    with Session() as db:
        stored = _service(db, cache).encrypt(DataDomain.MEMORY, fid, "kept", **LOC)
        db.commit()
    assert cache.get_active_version(fid, "memory") == 1
    with Session() as db:
        assert _service(db).decrypt(DataDomain.MEMORY, fid, stored, **LOC) == "kept"


def test_key_creation_keeps_the_callers_transaction_intact(Session, founders):
    """A savepoint around key creation: the caller's own pending writes survive."""
    fid = founders[0][0]
    with Session() as db:
        db.execute(text("CREATE TEMP TABLE scratch_writes (v text)"))
        db.execute(text("INSERT INTO scratch_writes VALUES ('before')"))
        _service(db).encrypt(DataDomain.WORKSPACE, fid, "x", **LOC)
        assert db.execute(text("SELECT count(*) FROM scratch_writes")).scalar_one() == 1
        db.rollback()


# --- RLS as the runtime role ---------------------------------------------------------

def _as_ally_app(db):
    db.execute(text("SET LOCAL ROLE ally_app"))


def test_rls_isolates_founders_for_the_runtime_role(Session, founders):
    (a, a_uuid), (b, _) = founders
    with Session() as db:  # set up keys for both as the owner
        _service(db).encrypt(DataDomain.SUPPORT, a, "a", **LOC)
        _service(db).encrypt(DataDomain.SUPPORT, b, "b", **LOC)
        db.commit()

    with Session() as db:
        set_founder_rls_context(db, a_uuid)
        _as_ally_app(db)
        seen = {r[0] for r in db.execute(text("SELECT DISTINCT founder_id FROM founder_data_keys"))}
        assert seen == {a}
        # Founder A cannot create a key row for founder B ...
        with pytest.raises(ProgrammingError):
            with db.begin_nested():
                db.execute(text(
                    "INSERT INTO founder_data_keys (founder_id, domain, key_version, provider, key_ref, wrapped_dek) "
                    "VALUES (:f, 'profile', 1, 'local', 'r', '\\x00')"), {"f": b})
        # ... and cannot destroy B's keys: the UPDATE matches no visible rows.
        assert db.execute(text(
            "UPDATE founder_data_keys SET status = 'destroyed', wrapped_dek = NULL, destroyed_at = now() "
            "WHERE founder_id = :f"), {"f": b}).rowcount == 0
        # ... and the runtime role has no DELETE at all.
        with pytest.raises(ProgrammingError):
            with db.begin_nested():
                db.execute(text("DELETE FROM founder_data_keys WHERE founder_id = :f"), {"f": a})
        db.rollback()


def test_the_service_works_as_the_runtime_role_under_founder_context(Session, founders):
    a, a_uuid = founders[0]
    with Session() as db:
        set_founder_rls_context(db, a_uuid)
        _as_ally_app(db)
        svc = _service(db)
        stored = svc.encrypt(DataDomain.DIAGNOSIS, a, "answer", **LOC)
        assert svc.decrypt(DataDomain.DIAGNOSIS, a, stored, **LOC) == "answer"
        db.rollback()


def test_admin_context_sees_every_founder(Session, founders):
    (a, _), (b, _) = founders
    with Session() as db:
        _service(db).encrypt(DataDomain.REPORT, a, "a", **LOC)
        _service(db).encrypt(DataDomain.REPORT, b, "b", **LOC)
        db.commit()
    with Session() as db:
        set_admin_rls_context(db)
        _as_ally_app(db)
        seen = {r[0] for r in db.execute(text("SELECT DISTINCT founder_id FROM founder_data_keys"))}
        assert {a, b} <= seen
        db.rollback()


def test_no_context_sees_nothing(Session, founders):
    with Session() as db:
        _as_ally_app(db)
        assert db.execute(text("SELECT count(*) FROM founder_data_keys")).scalar_one() == 0
        db.rollback()
