"""Step 9 backfill, rollback and verification on a real PostgreSQL 16.

What is proven here (docs/security/STEP9_BACKFILL_PLAN.md):

  * JSON NULL: what the ORM stores for a JSONB placeholder, and that the
    backfill and verify treat SQL NULL and JSON null as "no value".
  * Empty values: '' answers ARE encrypted; '' in an `_enc` column means "no
    ciphertext"; {} / [] are values and are encrypted.
  * Every catalog field + attachments (inline and S3) is converted, reads back
    through the app's ORM unchanged, and no plaintext is left in the row.
  * founder_reports projections are derived from the plaintext BEFORE it is
    replaced, so the dashboard band and the quotes red-flag test still answer.
  * Batching, resume from the saved cursor, idempotent re-runs, the advisory
    lock against a second runner, per-row failure isolation + retry, and a
    systemic abort.
  * The rollback: ALLY_ENCRYPT_NEW_WRITES=false, decrypt, verify, provider off
    -- every row still reads. Decrypt refuses while writes are still encrypted.
  * The Day 3 migration's downgrade refuses while ciphertext exists.
  * The privacy export now carries attachment metadata, never the bytes.

Opt-in: ALLY_BACKFILL_PG_DSN must name a THROWAWAY database whose name contains
"test" or "scratch" -- schema `public` is DROPPED and rebuilt from the ORM.
"""

from __future__ import annotations

import base64
import itertools
import importlib.util
import json
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.crypto import backfill as bf
from app.core.crypto import factory
from app.db.session import Base

DSN = os.environ.get("ALLY_BACKFILL_PG_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="ALLY_BACKFILL_PG_DSN not set (needs a throwaway Postgres)")

MASTER = base64.urlsafe_b64encode(bytes(range(32))).decode()
SECRET = "Runway is 6 weeks; I have not told my co-founder."
VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"
BDNA = {"band": "fragile", "red_flags": ["cash"], "pillars": {"cash": 1}}
_QIDS = itertools.count(1)
TABLES = ("messages", "conversations", "founder_memory", "answers", "founder_dna_answers",
          "current_problem_answers", "founder_reports", "internal_intelligence_reports",
          "sessions", "file_uploads", "founders", "founder_data_keys",
          "pending_object_deletions")


def _migration(rev: str):
    path = next(VERSIONS.glob(f"*{rev}_*.py"))
    spec = importlib.util.spec_from_file_location(f"m_{rev}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine, rev: str, fn: str) -> None:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    module = _migration(rev)
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        getattr(module, fn)()


# =============================================================================
# schema + fixtures
# =============================================================================

@pytest.fixture(scope="module")
def engine():
    if not any(w in (make_url(DSN).database or "") for w in ("test", "scratch")):
        pytest.skip("refusing to run against a database not named *test* / *scratch*")
    import app.lifecycle.models  # noqa: F401 -- pending_object_deletions
    import app.models  # noqa: F401

    eng = create_engine(DSN)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        c.execute(text("CREATE SCHEMA IF NOT EXISTS auth"))
        c.execute(text("CREATE TABLE IF NOT EXISTS auth.users (id uuid PRIMARY KEY)"))
        c.execute(text("""DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ally_app') THEN
              CREATE ROLE ally_app NOLOGIN NOBYPASSRLS; END IF; END $$"""))
        c.execute(text("GRANT ally_app TO CURRENT_USER"))
    Base.metadata.create_all(eng)
    _run(eng, "5e1b7c9d2a40", "upgrade")   # the Step 9 progress tables (+ RLS policy)
    _run(eng, "5e1b7c9d2a40", "upgrade")   # idempotent
    admin = "COALESCE(NULLIF(current_setting('app.current_admin', true), '')::boolean, false)"
    with eng.begin() as c:
        c.execute(text("GRANT USAGE ON SCHEMA public TO ally_app"))
        c.execute(text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public "
                       "TO ally_app"))
        c.execute(text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ally_app"))
        for t in TABLES:
            c.execute(text(f'ALTER TABLE public."{t}" ENABLE ROW LEVEL SECURITY'))
            c.execute(text(f'CREATE POLICY ally_admin_only ON public."{t}" FOR ALL TO ally_app '
                           f"USING ({admin}) WITH CHECK ({admin})"))
        c.execute(text("SET session_replication_role = replica"))
        c.execute(text("""INSERT INTO questions (question_id, question_code, category, question_text,
            problem_id, root_cause_id, question_type, difficulty_level, priority, primary_stage_group)
            VALUES (1, 'Q1', 'cash', 'Runway?', 1, 1, 'open_text', 1, 'CORE', 'Stage 0')"""))
    yield eng
    eng.dispose()


@pytest.fixture
def Session(engine):
    return sessionmaker(bind=engine, autoflush=False)


@pytest.fixture(autouse=True)
def clean(engine):
    with engine.begin() as c:
        c.execute(text("TRUNCATE crypto_backfill_progress, crypto_backfill_failures, "
                       "pending_object_deletions, founder_data_keys"))
        c.execute(text("TRUNCATE founders CASCADE"))
    factory.reset_for_tests()
    yield
    factory.reset_for_tests()


def _crypto(monkeypatch, *, provider: str = "local", writes: bool = True) -> None:
    factory.reset_for_tests()
    monkeypatch.setattr(settings, "ALLY_KEY_PROVIDER", provider)
    monkeypatch.setattr(settings, "ALLY_LOCAL_MASTER_KEY", MASTER)
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "ALLY_ENCRYPT_NEW_WRITES", writes)


@pytest.fixture
def crypto_on(monkeypatch):
    _crypto(monkeypatch)


def _raw(engine, sql, **params):
    with engine.connect() as c:
        return c.execute(text(sql), params).mappings().first()


def _rows(engine, sql, **params):
    with engine.connect() as c:
        return c.execute(text(sql), params).mappings().all()


def _founder(engine) -> int:
    uid = uuid.uuid4()
    with engine.begin() as c:
        return c.execute(text("INSERT INTO founders (user_id, full_name, email) "
                              "VALUES (:u, 'F', :e) RETURNING founder_id"),
                         {"u": uid, "e": f"{uid}@t.test"}).scalar_one()


def _legacy(engine, fid: int, *, answer: str = SECRET, bdna=BDNA, s3=None) -> dict:
    """One plaintext row per encrypted field, as written before Day 3 (enc NULL,
    projections NULL). Returns their ids."""
    ids: dict = {}
    with engine.begin() as c:
        c.execute(text("SET session_replication_role = replica"))  # FKs/triggers off
        ids["conv"] = c.execute(text(
            "INSERT INTO conversations (founder_id, conversation_type, external_id, title) "
            "VALUES (:f, 'chat', :x, :t) RETURNING conversation_id"),
            {"f": fid, "x": uuid.uuid4().hex, "t": "Legacy title"}).scalar_one()
        ids["msg"] = c.execute(text(
            "INSERT INTO messages (founder_id, conversation_id, role, content) "
            "VALUES (:f, :c, 'user', :v) RETURNING message_id"),
            {"f": fid, "c": ids["conv"], "v": SECRET}).scalar_one()
        ids["mem"] = f"mem:{uuid.uuid4().hex[:16]}"
        c.execute(text(
            "INSERT INTO founder_memory (memory_id, founder_id, memory_type, content, retention, "
            "created_by, updated_by) VALUES (:m, :f, 'strategic', :v, 'long_term', 's', 's')"),
            {"m": ids["mem"], "f": fid, "v": SECRET})
        ids["sess"] = c.execute(text(
            "INSERT INTO sessions (founder_id, category_risk_scores) VALUES (:f, :j) "
            "RETURNING session_id"), {"f": fid, "j": json.dumps({"cash": "0.9"})}).scalar_one()
        ids["ans"] = c.execute(text(
            "INSERT INTO answers (founder_id, session_id, question_id, answer_text) "
            "VALUES (:f, :s, 1, :v) RETURNING answer_id"),
            {"f": fid, "s": ids["sess"], "v": answer}).scalar_one()
        ids["dna"] = c.execute(text(
            "INSERT INTO founder_dna_answers (founder_id, founder_dna_question_id, answer_text) "
            "VALUES (:f, :q, :v) RETURNING founder_dna_answer_id"),
            {"f": fid, "q": next(_QIDS), "v": SECRET}).scalar_one()
        ids["cpa"] = c.execute(text(
            "INSERT INTO current_problem_answers (founder_id, current_problem_question_id, "
            "answer_text) VALUES (:f, :q, :v) RETURNING current_problem_answer_id"),
            {"f": fid, "q": next(_QIDS), "v": SECRET}).scalar_one()
        ids["rep"] = c.execute(text(
            "INSERT INTO founder_reports (founder_id, session_id, summary, insights, founder_dna, "
            "business_dna, narrative_snapshot, is_active) VALUES (:f, :s, :v, :i, :d, :b, :n, true) "
            "RETURNING report_id"),
            {"f": fid, "s": ids["sess"], "v": SECRET, "i": json.dumps({"executive_summary": SECRET}),
             "d": json.dumps({"origin": SECRET}),
             "b": json.dumps(bdna) if bdna is not None else None,
             "n": json.dumps({"sections": [SECRET]})}).scalar_one()
        ids["iir"] = c.execute(text(
            "INSERT INTO internal_intelligence_reports (founder_id, session_id, internal_notes, "
            "distress_signals) VALUES (:f, :s, :v, :j) RETURNING internal_report_id"),
            {"f": fid, "s": ids["sess"], "v": SECRET,
             "j": json.dumps([{"signal": SECRET}])}).scalar_one()
        data = b"%PDF-1.4 " + SECRET.encode()
        ext = uuid.uuid4().hex
        path = None
        if s3 is not None:
            path = f"attachments/{fid}/{ext}.pdf"
            s3.put(path, data, content_type="application/pdf")
        ids["file"] = c.execute(text(
            "INSERT INTO file_uploads (founder_id, conversation_id, file_name, file_type, "
            "file_size_bytes, upload_category, external_id, checksum, content, storage_path) "
            "VALUES (:f, :c, 'plan.pdf', 'application/pdf', :n, 'file', :x, :k, :b, :p) "
            "RETURNING upload_id"),
            {"f": fid, "c": ids["conv"], "n": len(data), "x": ext, "k": "0" * 64,
             "b": None if s3 is not None else data, "p": path}).scalar_one()
        ids["file_ext"] = ext
    return ids


class FakeS3:
    def __init__(self):
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.fail_puts = False

    def put(self, key, content, *, content_type):
        if self.fail_puts:
            raise RuntimeError("s3 down")
        self.objects[key] = (bytes(content), content_type)

    def get(self, key):
        return self.objects.get(key, (None,))[0]

    def delete(self, key):
        self.objects.pop(key, None)


def _runner(Session, mode, **kw):
    kw.setdefault("sleep_seconds", 0)
    return bf.Backfill(Session, mode=mode, **kw)


def _verify(Session, **kw):
    with Session() as db:
        return {v.key: v for v in bf.verify(db, **kw)}


def _orm_values(Session, ids) -> dict:
    """Every field as the APP reads it (EncryptedAttribute descriptors)."""
    from app.models.memory import FounderMemory
    from app.models.partitioned import Message
    from app.models.schema import (Answers, Conversations, CurrentProblemAnswers,
                                   FounderDnaAnswers, FounderReports,
                                   InternalIntelligenceReports, Sessions)
    with Session() as db:
        r = db.get(FounderReports, ids["rep"])
        i = db.get(InternalIntelligenceReports, ids["iir"])
        return {
            "messages.content": db.get(Message, ids["msg"]).content,
            "conversations.title": db.get(Conversations, ids["conv"]).title,
            "founder_memory.content": db.get(FounderMemory, ids["mem"]).content,
            "answers.answer_text": db.get(Answers, ids["ans"]).answer_text,
            "founder_dna_answers.answer_text": db.get(FounderDnaAnswers, ids["dna"]).answer_text,
            "current_problem_answers.answer_text":
                db.get(CurrentProblemAnswers, ids["cpa"]).answer_text,
            "sessions.category_risk_scores": db.get(Sessions, ids["sess"]).category_risk_scores,
            "founder_reports.summary": r.summary,
            "founder_reports.insights": r.insights,
            "founder_reports.founder_dna": r.founder_dna,
            "founder_reports.business_dna": r.business_dna,
            "founder_reports.narrative_snapshot": r.narrative_snapshot,
            "internal_intelligence_reports.internal_notes": i.internal_notes,
            "internal_intelligence_reports.distress_signals": i.distress_signals,
        }


def _attachment(Session, ext, fid, s3=None):
    from app.ai_chat.attachments.sql_repository import SqlAttachmentRepository
    with Session() as db:
        return SqlAttachmentRepository(db, s3).get_content(ext, founder_id=fid)


def _dump_no_secret(engine) -> None:
    """No plaintext of SECRET anywhere in the founder tables."""
    for t in ("messages", "conversations", "founder_memory", "answers", "founder_dna_answers",
              "current_problem_answers", "sessions", "founder_reports",
              "internal_intelligence_reports"):
        for row in _rows(engine, f'SELECT * FROM public."{t}"'):
            assert SECRET not in json.dumps(dict(row), default=str), t
    for row in _rows(engine, "SELECT content FROM file_uploads WHERE content IS NOT NULL"):
        assert SECRET.encode() not in bytes(row["content"])


# =============================================================================
# coverage of the catalog
# =============================================================================

def test_specs_cover_every_catalog_field_with_the_orm_placeholders():
    from app.core.crypto.catalog import BY_TABLE
    specs = {s.key: s for s in bf.field_specs()}
    assert set(specs) == {f"{f.table}.{f.column}" for fs in BY_TABLE.values() for f, _ in fs}
    assert specs["messages.content"].placeholder == ""
    assert specs["conversations.title"].placeholder is None
    assert specs["sessions.category_risk_scores"].placeholder == {}
    assert specs["founder_memory.content"].pk == "memory_id"
    assert not specs["founder_memory.content"].pk_is_int
    assert [s.key for s in bf.field_specs() if s.projections] == ["founder_reports.business_dna"]


# =============================================================================
# JSON NULL and empty values
# =============================================================================

def test_orm_json_placeholder_is_json_null_and_backfill_writes_sql_null(Session, engine, crypto_on):
    """Pins the Day 3 behaviour found in the audit: an ORM write of placeholder
    None to a JSONB column stores JSON null ('null'::jsonb), NOT SQL NULL --
    SQLAlchemy's JSON type persists None as JSON null by default. Both read back
    as None in Python, so the app is unaffected; SQL that tests `IS NULL` is not.
    The backfill writes a real SQL NULL."""
    from app.models.schema import FounderReports, InternalIntelligenceReports
    fid = _founder(engine)
    with engine.begin() as c:
        sid = c.execute(text("INSERT INTO sessions (founder_id) VALUES (:f) RETURNING session_id"),
                        {"f": fid}).scalar_one()
    with Session() as db:
        db.add(FounderReports(founder_id=fid, session_id=sid, business_dna=BDNA,
                              insights={"x": 1}))
        db.add(InternalIntelligenceReports(founder_id=fid, session_id=sid,
                                           distress_signals=[{"s": 1}]))
        db.commit()
    row = _raw(engine, "SELECT jsonb_typeof(business_dna) b, business_dna IS NULL b_null, "
                       "jsonb_typeof(insights) i, jsonb_typeof(founder_dna) f, founder_dna IS NULL "
                       "f_null FROM founder_reports WHERE founder_id=:f", f=fid)
    assert (row["b"], row["b_null"]) == ("null", False)   # encrypted -> JSON null placeholder
    assert row["i"] == "null"
    assert row["f_null"] is True                           # never assigned -> SQL NULL
    assert _raw(engine, "SELECT jsonb_typeof(distress_signals) t FROM internal_intelligence_reports "
                        "WHERE founder_id=:f", f=fid)["t"] == "null"

    # verify counts the JSON-null placeholder as "no value", not as plaintext.
    v = _verify(Session, sample=5)["founder_reports.business_dna"]
    assert v.plaintext_rows == 0 and v.encrypted_rows == 1 and v.json_null_placeholders == 1

    # A legacy row's backfilled placeholder is a real SQL NULL.
    ids = _legacy(engine, fid)
    _runner(Session, bf.MODE_ENCRYPT).run(["founder_reports.business_dna"])
    row = _raw(engine, "SELECT business_dna IS NULL n FROM founder_reports WHERE report_id=:r",
               r=ids["rep"])
    assert row["n"] is True


def test_empty_and_null_values(Session, engine, crypto_on):
    fid = _founder(engine)
    ids = _legacy(engine, fid, answer="", bdna=None)
    with engine.begin() as c:
        # '' in _enc is "no ciphertext" (fields.has_ciphertext): must be backfilled.
        c.execute(text("UPDATE founder_dna_answers SET answer_text_enc = '' WHERE founder_id=:f"),
                  {"f": fid})
        c.execute(text("UPDATE sessions SET category_risk_scores = '{}'::jsonb WHERE session_id=:s"),
                  {"s": ids["sess"]})
        c.execute(text("UPDATE internal_intelligence_reports SET distress_signals = '[]'::jsonb "
                       "WHERE founder_id=:f"), {"f": fid})
        c.execute(text("UPDATE founder_reports SET founder_dna = 'null'::jsonb WHERE report_id=:r"),
                  {"r": ids["rep"]})
    before = _verify(Session, sample=0)
    assert before["answers.answer_text"].plaintext_rows == 1          # '' is a value
    assert before["founder_dna_answers.answer_text"].plaintext_rows == 1
    assert before["founder_reports.business_dna"].empty_rows == 1     # SQL NULL
    assert before["founder_reports.founder_dna"].empty_rows == 1      # JSON null
    assert before["founder_reports.founder_dna"].json_null_placeholders == 1

    _runner(Session, bf.MODE_ENCRYPT).run()
    row = _raw(engine, "SELECT answer_text, answer_text_enc FROM answers WHERE answer_id=:a",
               a=ids["ans"])
    assert row["answer_text"] == "" and row["answer_text_enc"].startswith("ally1.diagnosis.")
    s = _raw(engine, "SELECT category_risk_scores, category_risk_scores_enc FROM sessions "
                     "WHERE session_id=:s", s=ids["sess"])
    assert s["category_risk_scores"] == {} and s["category_risk_scores_enc"]
    r = _raw(engine, "SELECT business_dna, business_dna_enc, founder_dna_enc, "
                     "jsonb_typeof(founder_dna) t, business_health_band, has_red_flags "
                     "FROM founder_reports WHERE report_id=:r", r=ids["rep"])
    assert r["business_dna_enc"] is None and r["founder_dna_enc"] is None  # nothing to encrypt
    assert r["t"] == "null"
    assert (r["business_health_band"], r["has_red_flags"]) == (None, None)

    values = _orm_values(Session, ids)
    assert values["answers.answer_text"] == ""
    assert values["founder_dna_answers.answer_text"] == SECRET
    assert values["sessions.category_risk_scores"] == {}
    assert values["internal_intelligence_reports.distress_signals"] == []
    assert values["founder_reports.business_dna"] is None
    assert values["founder_reports.founder_dna"] is None
    after = _verify(Session, sample=5)
    assert all(v.plaintext_rows == 0 and v.sample_failures == 0 for v in after.values())


# =============================================================================
# the full backfill
# =============================================================================

def test_encrypt_backfill_converts_every_field_and_app_reads_are_unchanged(Session, engine, crypto_on):
    s3 = FakeS3()
    (a, b) = (_founder(engine), _founder(engine))
    ids_a = _legacy(engine, a)
    ids_b = _legacy(engine, b, s3=s3)
    expected = _orm_values(Session, ids_a)
    assert expected["founder_reports.business_dna"] == BDNA

    results = _runner(Session, bf.MODE_ENCRYPT, storage=s3, batch_size=3).run()
    assert all(r.finished and r.failed == 0 for r in results)
    assert sum(r.converted for r in results) == 2 * 15

    _dump_no_secret(engine)
    assert _orm_values(Session, ids_a) == expected
    assert _orm_values(Session, ids_b)["founder_reports.summary"] == SECRET
    assert _attachment(Session, ids_a["file_ext"], a) == b"%PDF-1.4 " + SECRET.encode()
    assert _attachment(Session, ids_b["file_ext"], b, s3) == b"%PDF-1.4 " + SECRET.encode()

    # S3: the new object is an envelope at a fresh key with no plaintext
    # extension; the old plaintext object is queued for deletion, same txn.
    f = _raw(engine, "SELECT storage_path, content_encryption FROM file_uploads WHERE upload_id=:u",
             u=ids_b["file"])
    assert f["content_encryption"] == "ally1.chat" and f["storage_path"].endswith(".ally1")
    assert s3.objects[f["storage_path"]][0].startswith(b"ALLY1")
    queued = [r["ref"] for r in _rows(engine, "SELECT ref FROM pending_object_deletions")]
    assert queued == [f"attachments/{b}/{ids_b['file_ext']}.pdf"]

    # founder_data_keys: one key per (founder, domain) touched, created by the run.
    keys = _rows(engine, "SELECT founder_id, domain FROM founder_data_keys ORDER BY 1, 2")
    assert {(k["founder_id"], k["domain"]) for k in keys} == {
        (fid, d) for fid in (a, b) for d in ("chat", "diagnosis", "memory", "report")}

    v = _verify(Session, sample=50)
    assert all(x.plaintext_rows == 0 and x.sample_failures == 0 and x.open_failures == 0
               for x in v.values())
    assert v["messages.content"].encrypted_rows == 2

    # Idempotent: a second run (cursor reset) converts nothing.
    again = _runner(Session, bf.MODE_ENCRYPT, storage=s3, restart=True).run()
    assert sum(r.converted for r in again) == 0


def test_projections_are_derived_before_business_dna_is_encrypted(Session, engine, crypto_on):
    from app.api.v1.dashboard.repository import DashboardRepository
    from app.quotes.service import build_context
    fid = _founder(engine)
    ids = _legacy(engine, fid)
    other = _legacy(engine, fid, bdna={"band": "steady", "red_flags": []})
    with engine.begin() as c:  # one row already carries (writer-computed) projections
        c.execute(text("UPDATE founder_reports SET business_health_band='kept', has_red_flags=false "
                       "WHERE report_id=:r"), {"r": other["rep"]})
        c.execute(text("UPDATE founder_reports SET is_active=false WHERE report_id=:r"),
                  {"r": other["rep"]})

    with Session() as db:  # before: answered from the legacy JSON
        assert DashboardRepository().recent_reports(db, fid)[-1]["band"] == "fragile"
        assert build_context(db, fid).flagged is True

    _runner(Session, bf.MODE_ENCRYPT).run(["founder_reports.business_dna"])
    r = _raw(engine, "SELECT business_dna, business_dna_enc, business_health_band, has_red_flags "
                     "FROM founder_reports WHERE report_id=:r", r=ids["rep"])
    assert r["business_dna"] is None and r["business_dna_enc"]
    assert (r["business_health_band"], r["has_red_flags"]) == ("fragile", True)
    kept = _raw(engine, "SELECT business_health_band, has_red_flags FROM founder_reports "
                        "WHERE report_id=:r", r=other["rep"])
    assert (kept["business_health_band"], kept["has_red_flags"]) == ("kept", False)

    with Session() as db:  # after: same answers, from the projections
        bands = {x["band"] for x in DashboardRepository().recent_reports(db, fid)}
        assert "fragile" in bands
        assert build_context(db, fid).flagged is True
    assert _verify(Session, sample=0)["founder_reports.business_dna"].projection_gaps == 0


# =============================================================================
# batching, resume, concurrency, failures
# =============================================================================

def test_resume_from_cursor_after_a_bounded_run(Session, engine, crypto_on):
    fid = _founder(engine)
    for _ in range(5):
        _legacy(engine, fid)
    first = _runner(Session, bf.MODE_ENCRYPT, batch_size=2, max_rows=3).run(["messages.content"])
    assert first[0].converted == 3 and not first[0].finished
    p = _raw(engine, "SELECT status, rows_converted, cursor FROM crypto_backfill_progress "
                     "WHERE field='messages.content' AND mode='encrypt'")
    assert p["status"] == "stopped" and p["rows_converted"] == 3 and p["cursor"]
    assert _verify(Session, sample=0)["messages.content"].plaintext_rows == 2

    second = _runner(Session, bf.MODE_ENCRYPT, batch_size=2).run(["messages.content"])
    assert second[0].converted == 2 and second[0].finished
    p = _raw(engine, "SELECT status, rows_converted, finished_at FROM crypto_backfill_progress "
                     "WHERE field='messages.content' AND mode='encrypt'")
    assert p["status"] == "done" and p["rows_converted"] == 5 and p["finished_at"]


def test_a_second_runner_is_refused_while_the_lock_is_held(Session, engine, crypto_on):
    with engine.connect() as holder:
        assert holder.execute(text("SELECT pg_try_advisory_lock(:k)"),
                              {"k": bf.ADVISORY_LOCK_ID}).scalar()
        with pytest.raises(bf.BackfillLocked):
            _runner(Session, bf.MODE_ENCRYPT).run()
        holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": bf.ADVISORY_LOCK_ID})
    _runner(Session, bf.MODE_ENCRYPT).run(["messages.content"])  # free again


def test_live_writer_holding_a_row_lock_does_not_skip_it(Session, engine, crypto_on):
    """A row locked by a live transaction is waited for (bounded), never skipped:
    after the writer commits, the batch converts it."""
    fid = _founder(engine)
    ids = _legacy(engine, fid)
    with engine.connect() as live:
        live.execute(text("SELECT 1 FROM messages WHERE message_id=:m FOR UPDATE"),
                     {"m": ids["msg"]})
        with pytest.raises(bf.BackfillAborted):  # all retries time out while it is held
            _runner(Session, bf.MODE_ENCRYPT, lock_timeout_ms=100).run(["messages.content"])
        live.rollback()
    assert _raw(engine, "SELECT content_enc FROM messages WHERE message_id=:m",
                m=ids["msg"])["content_enc"] is None
    _runner(Session, bf.MODE_ENCRYPT).run(["messages.content"])
    assert _raw(engine, "SELECT content_enc FROM messages WHERE message_id=:m",
                m=ids["msg"])["content_enc"]


def test_a_bad_row_is_isolated_recorded_and_retried(Session, engine, crypto_on, monkeypatch):
    from app.core.crypto.service import CryptoService
    good, bad = _founder(engine), _founder(engine)
    gids, bids = _legacy(engine, good), _legacy(engine, bad)
    real = CryptoService.encrypt

    def flaky(self, domain, founder_id, plaintext, **kw):
        if founder_id == bad:
            raise ValueError("simulated per-row failure")
        return real(self, domain, founder_id, plaintext, **kw)

    monkeypatch.setattr(CryptoService, "encrypt", flaky)
    res = _runner(Session, bf.MODE_ENCRYPT, batch_size=10).run(["messages.content"])[0]
    assert (res.converted, res.failed, res.finished) == (1, 1, True)
    assert res.error_types == {"ValueError": 1}
    f = _raw(engine, "SELECT row_pk, error_type, resolved_at FROM crypto_backfill_failures")
    assert f["row_pk"] == str(bids["msg"]) and f["error_type"] == "ValueError"
    assert f["resolved_at"] is None
    assert _raw(engine, "SELECT content_enc FROM messages WHERE message_id=:m",
                m=gids["msg"])["content_enc"]
    assert _verify(Session, sample=0)["messages.content"].open_failures == 1

    monkeypatch.setattr(CryptoService, "encrypt", real)  # the cause is fixed
    retry = _runner(Session, bf.MODE_ENCRYPT, retry_failures=True).run(["messages.content"])[0]
    assert (retry.converted, retry.failed) == (1, 0)
    assert _raw(engine, "SELECT resolved_at FROM crypto_backfill_failures")["resolved_at"]
    assert _verify(Session, sample=0)["messages.content"].open_failures == 0


def test_destroyed_keys_fail_the_row_not_the_run(Session, engine, crypto_on):
    """An erased founder's leftover plaintext cannot get a new key: recorded, skipped."""
    erased, live = _founder(engine), _founder(engine)
    eids = _legacy(engine, erased)
    _legacy(engine, live)
    with Session() as db:  # give `erased` a key, then shred it
        from app.models.partitioned import Message
        db.add(Message(founder_id=erased, conversation_id=eids["conv"], role="user", content="x"))
        db.commit()
        factory.get_crypto_service(db).destroy_founder_keys(erased, actor="system:erasure", reason="t",
                                                            confirm=True)
        db.commit()
    res = _runner(Session, bf.MODE_ENCRYPT).run(["messages.content"])[0]
    assert res.failed == 1 and res.converted == 1 and res.error_types == {"KeyDestroyedError": 1}


def test_systemic_failure_aborts_and_keeps_committed_batches(Session, engine, crypto_on):
    s3 = FakeS3()
    fid = _founder(engine)
    inline = _legacy(engine, fid)
    remote = _legacy(engine, fid, s3=s3)
    # No storage configured but an S3-backed row exists: abort, not 1000 failures.
    with pytest.raises(bf.BackfillAborted, match="StorageNotConfigured"):
        _runner(Session, bf.MODE_ENCRYPT, attachment_batch_size=1).run([bf.ATTACHMENTS_KEY])
    assert _raw(engine, "SELECT content_encryption FROM file_uploads WHERE upload_id=:u",
                u=inline["file"])["content_encryption"] == "ally1.chat"   # batch 1 committed
    assert _raw(engine, "SELECT status, last_error_type FROM crypto_backfill_progress "
                        "WHERE field=:f", f=bf.ATTACHMENTS_KEY)["status"] == "aborted"
    assert _raw(engine, "SELECT count(*) n FROM crypto_backfill_failures")["n"] == 0
    # A failed S3 put rolls the row back and leaves no orphan object.
    s3.fail_puts = True
    res = _runner(Session, bf.MODE_ENCRYPT, storage=s3).run([bf.ATTACHMENTS_KEY])[0]
    assert res.failed == 1
    assert list(s3.objects) == [f"attachments/{fid}/{remote['file_ext']}.pdf"]
    s3.fail_puts = False
    res = _runner(Session, bf.MODE_ENCRYPT, storage=s3, retry_failures=True).run(
        [bf.ATTACHMENTS_KEY])[0]
    assert res.converted == 1
    assert _attachment(Session, remote["file_ext"], fid, s3) == b"%PDF-1.4 " + SECRET.encode()


def test_preconditions(Session, engine, monkeypatch):
    _crypto(monkeypatch, provider="")
    with pytest.raises(bf.BackfillRefused, match="not configured"):
        _runner(Session, bf.MODE_ENCRYPT).run()
    _crypto(monkeypatch, writes=False)
    with pytest.raises(bf.BackfillRefused, match="writing plaintext"):
        _runner(Session, bf.MODE_ENCRYPT).run()
    _crypto(monkeypatch, writes=True)
    with pytest.raises(bf.BackfillRefused, match="ALLY_ENCRYPT_NEW_WRITES=false"):
        _runner(Session, bf.MODE_DECRYPT).run()
    with pytest.raises(ValueError):
        _runner(Session, bf.MODE_ENCRYPT).run(["no_such.field"])
    with pytest.raises(ValueError):
        bf.Backfill(Session, mode="encrypt", batch_size=0)


def test_runs_as_ally_app_under_the_admin_rls_context(engine, crypto_on):
    """Production runs as the RLS-bound runtime role; the job's admin context is
    what lets it see every founder's rows (and nothing else does)."""
    from sqlalchemy import event
    fid = _founder(engine)
    ids = _legacy(engine, fid)
    app_engine = create_engine(DSN)

    @event.listens_for(app_engine, "connect")
    def _as_app(dbapi_conn, _record):
        with dbapi_conn.cursor() as cur:
            cur.execute("SET ROLE ally_app")
        dbapi_conn.commit()

    try:
        AppSession = sessionmaker(bind=app_engine, autoflush=False)
        with AppSession() as db:  # without the admin context: sees nothing
            assert db.execute(text("SELECT count(*) FROM messages")).scalar() == 0
        res = _runner(AppSession, bf.MODE_ENCRYPT).run(["messages.content", "founder_reports.summary"])
        assert [r.converted for r in res] == [1, 1]
        with AppSession() as db:
            assert {v.key: v for v in bf.verify(db, sample=5)}["messages.content"].sample_failures == 0
    finally:
        app_engine.dispose()
    assert _raw(engine, "SELECT content_enc FROM messages WHERE message_id=:m",
                m=ids["msg"])["content_enc"]


# =============================================================================
# rollback
# =============================================================================

def test_rollback_writes_switch_then_decrypt_then_provider_off(Session, engine, monkeypatch):
    from app.models.partitioned import Message
    s3 = FakeS3()
    _crypto(monkeypatch)
    fid = _founder(engine)
    ids = _legacy(engine, fid)
    rids = _legacy(engine, fid, s3=s3)
    expected = _orm_values(Session, ids)
    _runner(Session, bf.MODE_ENCRYPT, storage=s3).run()
    assert _verify(Session, sample=0)["messages.content"].encrypted_rows == 2

    # Step 1: stop encrypting new writes; the provider stays on, so ciphertext reads.
    _crypto(monkeypatch, writes=False)
    with Session() as db:
        db.add(Message(founder_id=fid, conversation_id=ids["conv"], role="user",
                       content="new while rolling back"))
        m = db.get(Message, ids["msg"])
        assert m.content == SECRET              # encrypted row still decrypts
        db.commit()
    assert _raw(engine, "SELECT content, content_enc FROM messages WHERE content = :c",
                c="new while rolling back")["content_enc"] is None

    # Step 2: decrypt everything back.
    res = _runner(Session, bf.MODE_DECRYPT, storage=s3, batch_size=4).run()
    assert all(r.finished and r.failed == 0 for r in res)
    v = _verify(Session, sample=0)
    assert all(x.encrypted_rows == 0 for x in v.values())
    f = _raw(engine, "SELECT storage_path, content_encryption FROM file_uploads WHERE upload_id=:u",
             u=rids["file"])
    assert f["content_encryption"] is None and f["storage_path"].endswith(".pdf")
    assert s3.objects[f["storage_path"]] == (b"%PDF-1.4 " + SECRET.encode(), "application/pdf")
    r = _raw(engine, "SELECT business_dna, business_dna_enc, has_red_flags FROM founder_reports "
                     "WHERE report_id=:r", r=ids["rep"])
    assert r["business_dna"] == BDNA and r["business_dna_enc"] is None and r["has_red_flags"]

    # Step 3: only now is it safe to clear the provider -- every row reads.
    _crypto(monkeypatch, provider="")
    assert _orm_values(Session, ids) == expected
    assert _attachment(Session, rids["file_ext"], fid, s3) == b"%PDF-1.4 " + SECRET.encode()
    assert _attachment(Session, ids["file_ext"], fid) == b"%PDF-1.4 " + SECRET.encode()
    # founder_data_keys were NOT touched: backups taken while encrypted still decrypt.
    assert _raw(engine, "SELECT count(*) n FROM founder_data_keys WHERE status='active'")["n"] == 4


def test_provider_off_with_ciphertext_fails_closed(Session, engine, monkeypatch):
    """Why the rollback order matters: clearing the provider first breaks reads."""
    from app.core.crypto.errors import EncryptionUnavailableError
    _crypto(monkeypatch)
    fid = _founder(engine)
    ids = _legacy(engine, fid)
    _runner(Session, bf.MODE_ENCRYPT).run(["messages.content"])
    _crypto(monkeypatch, provider="")
    from app.models.partitioned import Message
    with Session() as db, pytest.raises(EncryptionUnavailableError):
        db.get(Message, ids["msg"]).content


def test_day3_downgrade_refuses_while_ciphertext_exists(Session, engine, crypto_on):
    fid = _founder(engine)
    _legacy(engine, fid)
    _runner(Session, bf.MODE_ENCRYPT).run(["conversations.title"])
    with pytest.raises(RuntimeError, match="downgrade refused.*conversations.title_enc"):
        _run(engine, "d8a3f1c05b42", "downgrade")
    assert _raw(engine, "SELECT count(*) n FROM conversations WHERE title_enc IS NOT NULL")["n"] == 1


# =============================================================================
# privacy export
# =============================================================================

def test_privacy_export_includes_attachment_metadata_not_bytes(Session, engine, crypto_on):
    from datetime import datetime, timezone
    from app.db.session import set_admin_rls_context
    from app.privacy.db_repository import SqlAlchemyPrivacyRepository
    fid = _founder(engine)
    ids = _legacy(engine, fid)
    _runner(Session, bf.MODE_ENCRYPT).run()
    for kind in ("access", "portability"):
        with Session() as db:
            set_admin_rls_context(db)
            bundle = SqlAlchemyPrivacyRepository(db).gather_export(
                fid, datetime.now(timezone.utc), kind=kind)
        files = bundle.sections["attachments"]
        assert isinstance(files, list) and len(files) == 1, kind
        assert files[0]["external_id"] == ids["file_ext"] and files[0]["file_name"] == "plan.pdf"
        assert not {"content", "storage_path", "content_encryption", "storage_url"} & set(files[0])
        assert bundle.sections["messages"][0]["content"] == SECRET  # decrypted, as before
