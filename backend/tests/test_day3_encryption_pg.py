"""Day 3 backend encryption integration, on a real PostgreSQL 16.

Every domain encrypted on Day 3 is exercised through the application's own
repositories / readers, not through CryptoService directly:

  chat        messages.content, conversations.title   (SqlConversationRepository,
                                                       admin viewer, dashboard)
  memory      founder_memory.content                   (SqlMemoryRepository)
  diagnosis   answers / founder_dna_answers / current_problem_answers.answer_text
              (DiagnosisRepository, FounderDnaRepository, CurrentProblemRepository,
               founder brief, report payload)
  report      founder_reports payload + projections, internal_intelligence_reports,
              sessions.category_risk_scores           (ORM, dashboard, quotes, export)
  attachments file_uploads bytes / S3 body             (SqlAttachmentRepository)

For each: encrypted new write (no plaintext in the row), legacy plaintext read,
encrypted read, corruption, cross-founder copy, cross-column copy, provider
unavailable, destroyed key -- all failing closed -- plus transaction rollback,
RLS as ally_app, authorization before decryption, and no plaintext in logs.

Opt-in: ALLY_DAY3_PG_DSN must name a THROWAWAY database whose name contains
"test" or "scratch" -- the schema `public` is DROPPED and rebuilt from the ORM
models (the real migration chain cannot build from empty: its baseline adopts a
pre-existing Supabase schema). Migration d8a3f1c05b42 is exercised by running
its downgrade then upgrade over that schema. CI runs this in crypto-postgres.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.crypto import factory
from app.core.crypto.catalog import ANSWER_TEXT, MESSAGE_CONTENT
from app.core.crypto.errors import (
    CryptoError,
    DecryptionError,
    EncryptionUnavailableError,
    KeyDestroyedError,
)
from app.core.logger import JSONFormatter
from app.db.session import Base, set_admin_rls_context, set_founder_rls_context

DSN = os.environ.get("ALLY_DAY3_PG_DSN", "")
pytestmark = pytest.mark.skipif(not DSN, reason="ALLY_DAY3_PG_DSN not set (needs a throwaway Postgres)")

MASTER = base64.urlsafe_b64encode(bytes(range(32))).decode()
SECRET = "Runway is 6 weeks; I have not told my co-founder."
MIGRATION = next((Path(__file__).resolve().parents[1] / "alembic" / "versions")
                 .glob("*d8a3f1c05b42_encrypted_sibling_columns.py"))

RLS_TABLES = ("messages", "conversations", "founder_memory", "answers", "founder_dna_answers",
              "current_problem_answers", "founder_reports", "internal_intelligence_reports",
              "sessions", "file_uploads", "founder_data_keys", "founders")


# =============================================================================
# schema + fixtures
# =============================================================================

def _run_migration(engine, fn: str) -> None:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    spec = importlib.util.spec_from_file_location("day3_migration", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        getattr(module, fn)()


@pytest.fixture(scope="module")
def engine():
    if not any(w in (make_url(DSN).database or "") for w in ("test", "scratch")):
        pytest.skip("refusing to run against a database not named *test* / *scratch*")
    import app.models  # noqa: F401 -- registers every table on Base.metadata

    eng = create_engine(DSN)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        c.execute(text("CREATE SCHEMA IF NOT EXISTS auth"))
        c.execute(text("CREATE TABLE IF NOT EXISTS auth.users (id uuid PRIMARY KEY)"))
    Base.metadata.create_all(eng)

    # The migration under test, both directions, over the real columns.
    _run_migration(eng, "downgrade")
    with eng.connect() as c:
        assert not c.execute(text("SELECT 1 FROM information_schema.columns WHERE "
                                  "table_name='messages' AND column_name='content_enc'")).scalar()
    _run_migration(eng, "upgrade")
    _run_migration(eng, "upgrade")  # idempotent

    with eng.begin() as c:
        c.execute(text("""DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ally_app') THEN
              CREATE ROLE ally_app NOLOGIN NOBYPASSRLS; END IF; END $$"""))
        c.execute(text("GRANT ally_app TO CURRENT_USER"))
        c.execute(text("GRANT USAGE ON SCHEMA public TO ally_app"))
        c.execute(text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ally_app"))
        c.execute(text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ally_app"))
        c.execute(text("""CREATE OR REPLACE FUNCTION public.get_founder_id() RETURNS integer
            LANGUAGE sql STABLE SECURITY DEFINER AS $$
              SELECT founder_id FROM founders WHERE user_id =
                NULLIF(current_setting('app.current_founder_uuid', true), '')::uuid $$"""))
        admin = ("COALESCE(NULLIF(current_setting('app.current_admin', true), '')"
                 "::boolean, false)")
        for t in RLS_TABLES:
            c.execute(text(f'ALTER TABLE public."{t}" ENABLE ROW LEVEL SECURITY'))
            c.execute(text(
                f'CREATE POLICY ally_founder_isolation ON public."{t}" AS PERMISSIVE FOR ALL '
                f"TO ally_app USING ((founder_id = public.get_founder_id()) OR ({admin})) "
                f"WITH CHECK ((founder_id = public.get_founder_id()) OR ({admin}))"))
        # Reference rows the answer tables point at (FKs off for brevity).
        c.execute(text("SET session_replication_role = replica"))
        c.execute(text("""INSERT INTO questions (question_id, question_code, category, question_text,
            problem_id, root_cause_id, question_type, difficulty_level, priority,
            primary_stage_group)
            VALUES (1, 'Q1', 'cash', 'How long is your runway?', 1, 1, 'open_text', 1, 'CORE',
                    'Stage 0')"""))
        c.execute(text("""INSERT INTO questions (question_id, question_code, category, question_text,
            problem_id, root_cause_id, question_type, difficulty_level, priority,
            primary_stage_group)
            VALUES (2, 'Q2', 'team', 'Who runs sales?', 1, 1, 'open_text', 1, 'CORE', 'Stage 0')"""))
        c.execute(text("""INSERT INTO founder_dna_questions (founder_dna_question_id,
            dimension_code, stage_group, question_text) VALUES (1, 'origin', 'Stage 0', 'Why start?')"""))
        c.execute(text("""INSERT INTO current_problem_questions (current_problem_question_id,
            stage_group, question_text, is_symptom) VALUES (1, 'Stage 0', 'What is wrong?', true)"""))
    yield eng
    eng.dispose()


@pytest.fixture
def Session(engine):
    return sessionmaker(bind=engine, autoflush=False)


@pytest.fixture
def founders(engine):
    out = []
    with engine.begin() as c:
        for _ in range(2):
            uid = uuid.uuid4()
            fid = c.execute(text(
                "INSERT INTO founders (user_id, full_name, email) VALUES (:u, 'F', :e) "
                "RETURNING founder_id"), {"u": uid, "e": f"{uid}@t.test"}).scalar_one()
            out.append((fid, str(uid)))
    return out


@pytest.fixture
def crypto_on(monkeypatch):
    factory.reset_for_tests()
    monkeypatch.setattr(settings, "ALLY_KEY_PROVIDER", "local")
    monkeypatch.setattr(settings, "ALLY_LOCAL_MASTER_KEY", MASTER)
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    yield
    factory.reset_for_tests()


def _crypto_off(monkeypatch):
    factory.reset_for_tests()
    monkeypatch.setattr(settings, "ALLY_KEY_PROVIDER", "")


def _raw(engine, sql, **params):
    with engine.connect() as c:
        return c.execute(text(sql), params).mappings().first()


def _session_row(db, fid):
    return db.execute(text("INSERT INTO sessions (founder_id) VALUES (:f) RETURNING session_id"),
                      {"f": fid}).scalar_one()


# =============================================================================
# chat
# =============================================================================

def _chat(db):
    from app.ai_chat.repositories.sql_conversation import SqlConversationRepository
    from app.ai_chat.services.conversation import build_conversation_service
    return build_conversation_service(SqlConversationRepository(db))


def test_chat_new_writes_are_encrypted_and_read_back(Session, engine, founders, crypto_on):
    fid, _ = founders[0]
    with Session() as db:
        svc = _chat(db)
        conv = svc.create_conversation(founder_id=fid)
        from app.ai_chat.schemas.conversation import MessageRole
        svc.append_message(conv.conversation_id, MessageRole.USER, SECRET)
        db.commit()
        cid = conv.conversation_id

    row = _raw(engine, "SELECT m.content, m.content_enc, c.title, c.title_enc FROM messages m "
                       "JOIN conversations c ON c.conversation_id = m.conversation_id "
                       "WHERE c.external_id = :x", x=cid)
    assert row["content"] == "" and row["content_enc"].startswith("ally1.chat.")
    assert row["title"] is None and row["title_enc"].startswith("ally1.chat.")
    assert SECRET not in json.dumps(dict(row))

    with Session() as db:  # a cold read through the repository
        svc = _chat(db)
        assert svc.get_history(cid)[0].content == SECRET
        assert svc.get_conversation(cid).title.startswith("Runway is 6 weeks")


def test_chat_legacy_plaintext_rows_still_read(Session, engine, founders, monkeypatch):
    _crypto_off(monkeypatch)
    fid, _ = founders[0]
    with Session() as db:
        svc = _chat(db)
        conv = svc.create_conversation(founder_id=fid, title="Legacy title")
        from app.ai_chat.schemas.conversation import MessageRole
        svc.append_message(conv.conversation_id, MessageRole.USER, "legacy words")
        db.commit()
    row = _raw(engine, "SELECT content, content_enc FROM messages WHERE founder_id=:f", f=fid)
    assert (row["content"], row["content_enc"]) == ("legacy words", None)

    # Turning encryption on later does not break the legacy row.
    monkeypatch.setattr(settings, "ALLY_KEY_PROVIDER", "local")
    monkeypatch.setattr(settings, "ALLY_LOCAL_MASTER_KEY", MASTER)
    factory.reset_for_tests()
    with Session() as db:
        assert _chat(db).get_history(conv.conversation_id)[0].content == "legacy words"


def _encrypted_message(Session, fid, text_value=SECRET):
    from app.ai_chat.schemas.conversation import MessageRole
    with Session() as db:
        svc = _chat(db)
        conv = svc.create_conversation(founder_id=fid, title="t")
        svc.append_message(conv.conversation_id, MessageRole.USER, text_value)
        db.commit()
        return conv.conversation_id


def test_chat_corrupted_ciphertext_fails_closed_without_plaintext_fallback(Session, engine, founders, crypto_on):
    fid, _ = founders[0]
    cid = _encrypted_message(Session, fid)
    with engine.begin() as c:
        # Plant a tempting plaintext copy AND corrupt the ciphertext.
        c.execute(text("UPDATE messages SET content = 'PLAINTEXT-DECOY', "
                       "content_enc = overlay(content_enc placing 'AAAA' from 30 for 4) "
                       "WHERE founder_id = :f"), {"f": fid})
    with Session() as db, pytest.raises(DecryptionError):
        _chat(db).get_history(cid)


def test_chat_ciphertext_copied_to_another_founder_fails(Session, engine, founders, crypto_on):
    (a, _), (b, _) = founders
    _encrypted_message(Session, a)
    cid_b = _encrypted_message(Session, b, "b's own words")
    with engine.begin() as c:
        c.execute(text("UPDATE messages SET content_enc = (SELECT content_enc FROM messages "
                       "WHERE founder_id = :a LIMIT 1) WHERE founder_id = :b"), {"a": a, "b": b})
    with Session() as db, pytest.raises(DecryptionError):
        _chat(db).get_history(cid_b)


def test_chat_ciphertext_copied_to_another_column_fails(Session, engine, founders, crypto_on):
    fid, _ = founders[0]
    cid = _encrypted_message(Session, fid)
    with engine.begin() as c:  # the message body pasted into the title slot
        c.execute(text("UPDATE conversations SET title_enc = (SELECT content_enc FROM messages "
                       "WHERE founder_id = :f LIMIT 1) WHERE external_id = :x"), {"f": fid, "x": cid})
    with Session() as db, pytest.raises(DecryptionError):
        _chat(db).get_conversation(cid)


def test_chat_provider_unavailable_fails_closed(Session, founders, crypto_on, monkeypatch):
    fid, _ = founders[0]
    cid = _encrypted_message(Session, fid)
    _crypto_off(monkeypatch)
    with Session() as db, pytest.raises(EncryptionUnavailableError):
        _chat(db).get_history(cid)


def test_chat_destroyed_key_fails_closed(Session, founders, crypto_on):
    fid, _ = founders[0]
    cid = _encrypted_message(Session, fid)
    with Session() as db:
        factory.get_crypto_service(db).destroy_founder_keys(
            fid, actor="system:test", reason="test", confirm=True)
        db.commit()
    with Session() as db, pytest.raises(KeyDestroyedError):
        _chat(db).get_history(cid)


def test_admin_viewer_and_dashboard_decrypt(Session, founders, crypto_on):
    from app.admin.conversations import SqlAlchemyConversationReadRepository
    from app.api.v1.dashboard.repository import DashboardRepository

    fid, _ = founders[0]
    cid = _encrypted_message(Session, fid)
    with Session() as db:
        set_admin_rls_context(db)
        view = SqlAlchemyConversationReadRepository(db).get_with_messages(
            db.execute(text("SELECT conversation_id FROM conversations WHERE external_id=:x"),
                       {"x": cid}).scalar_one())
        assert view.messages[0].content == SECRET
        assert DashboardRepository().recent_conversations(db, fid)[0]["title"] == "t"
        assert "title_enc" not in DashboardRepository().recent_conversations(db, fid)[0]


# =============================================================================
# memory
# =============================================================================

def _memory(db):
    from app.api.v1.ally.memory.sql_repository import build_db_memory_service
    return build_db_memory_service(db, resilient=False)


def test_memory_encrypted_write_correct_founder_read_and_metadata_preserved(Session, engine, founders, crypto_on):
    from app.api.v1.ally.memory.schemas import MemorySearchRequest, MemoryType
    fid, _ = founders[0]
    with Session() as db:
        item = _memory(db).store(fid, MemoryType.STRATEGIC, "Diagnosis: cash is the constraint.",
                                 importance=90, key="diagnosis_summary", actor="system")
    row = _raw(engine, "SELECT content, content_enc, importance, created_by, key, status, "
                       "created_at, updated_at FROM founder_memory WHERE memory_id=:m", m=item.memory_id)
    assert row["content"] == "" and row["content_enc"].startswith("ally1.memory.")
    # Provenance / confidence / state / timestamps are untouched by encryption.
    assert (row["importance"], row["created_by"], row["key"], row["status"]) == (
        90, "system", "diagnosis_summary", "active")
    assert row["created_at"] and row["updated_at"]
    with Session() as db:
        found = _memory(db).search(MemorySearchRequest(founder_id=fid)).items
    assert [i.content for i in found] == ["Diagnosis: cash is the constraint."]


def test_memory_cross_founder_isolation_and_wrong_context(Session, engine, founders, crypto_on):
    from app.api.v1.ally.memory.schemas import MemorySearchRequest, MemoryType
    (a, _), (b, _) = founders
    with Session() as db:
        _memory(db).store(a, MemoryType.STRATEGIC, "a's memory", importance=90, actor="system")
    with Session() as db:
        assert _memory(db).search(MemorySearchRequest(founder_id=b)).items == ()
    with engine.begin() as c:  # move a's row to b (ciphertext stays bound to a)
        c.execute(text("UPDATE founder_memory SET founder_id = :b WHERE founder_id = :a"),
                  {"a": a, "b": b})
    with Session() as db, pytest.raises(DecryptionError):
        _memory(db).search(MemorySearchRequest(founder_id=b))


def test_memory_corrupted_and_legacy(Session, engine, founders, crypto_on, monkeypatch):
    from app.api.v1.ally.memory.schemas import MemorySearchRequest, MemoryType
    fid, _ = founders[0]
    with Session() as db:
        _memory(db).store(fid, MemoryType.STRATEGIC, "x", importance=90, actor="system")
    with engine.begin() as c:
        c.execute(text("UPDATE founder_memory SET content='DECOY', content_enc = content_enc || 'x' "
                       "WHERE founder_id=:f"), {"f": fid})
    with Session() as db, pytest.raises(CryptoError):
        _memory(db).search(MemorySearchRequest(founder_id=fid))

    b, _ = founders[1]
    _crypto_off(monkeypatch)
    with Session() as db:
        _memory(db).store(b, MemoryType.PREFERENCE, "legacy preference", importance=95, actor="system")
    assert _raw(engine, "SELECT content FROM founder_memory WHERE founder_id=:f", f=b)["content"] \
        == "legacy preference"
    monkeypatch.setattr(settings, "ALLY_KEY_PROVIDER", "local")
    monkeypatch.setattr(settings, "ALLY_LOCAL_MASTER_KEY", MASTER)
    factory.reset_for_tests()
    with Session() as db:
        assert [i.content for i in _memory(db).search(MemorySearchRequest(founder_id=b)).items] \
            == ["legacy preference"]


def test_memory_resilient_layer_never_substitutes_plaintext(Session, engine, founders, crypto_on):
    from app.api.v1.ally.memory.schemas import MemorySearchRequest, MemoryType
    from app.api.v1.ally.memory.sql_repository import build_db_memory_service
    fid, _ = founders[0]
    with Session() as db:
        _memory(db).store(fid, MemoryType.STRATEGIC, "real", importance=90, actor="system")
    with engine.begin() as c:
        c.execute(text("UPDATE founder_memory SET content='DECOY', content_enc = content_enc || 'x' "
                       "WHERE founder_id=:f"), {"f": fid})
    with Session() as db:  # the chat path's degrade-not-fail wrapper
        items = build_db_memory_service(db, resilient=True).search(
            MemorySearchRequest(founder_id=fid)).items
    assert items == ()  # degraded to nothing -- never "DECOY"


# =============================================================================
# diagnosis free text
# =============================================================================

def test_answers_encrypted_through_every_reader(Session, engine, founders, crypto_on):
    from app.api.v1.current_problem.repository import CurrentProblemRepository
    from app.api.v1.diagnosis.founder_brief import build_founder_brief
    from app.api.v1.diagnosis.repository import DiagnosisRepository
    from app.api.v1.founder_dna.repository import FounderDnaRepository
    from app.models.schema import Answers, CurrentProblemAnswers, FounderDnaAnswers, Founders

    fid, _ = founders[0]
    with Session() as db:
        sid = _session_row(db, fid)
        db.add_all([
            Answers(session_id=sid, founder_id=fid, question_id=1, answer_text=SECRET,
                    score_label="green"),
            FounderDnaAnswers(founder_id=fid, founder_dna_question_id=1, answer_text="My dad's shop"),
            CurrentProblemAnswers(founder_id=fid, current_problem_question_id=1,
                                  answer_text="Sales stalled"),
        ])
        db.commit()

    for table in ("answers", "founder_dna_answers", "current_problem_answers"):
        row = _raw(engine, f"SELECT answer_text, answer_text_enc FROM {table} WHERE founder_id=:f", f=fid)
        assert row["answer_text"] == "" and row["answer_text_enc"].startswith("ally1.diagnosis.")

    with Session() as db:
        repo = DiagnosisRepository(db)
        assert repo.recent_qa(sid) == [("How long is your runway?", SECRET)]
        assert repo.full_qa_history(sid)[0][2] == SECRET
        assert db.get(Answers, db.execute(text("SELECT answer_id FROM answers WHERE founder_id=:f"),
                                         {"f": fid}).scalar_one()).answer_text == SECRET
        assert FounderDnaRepository(db).answered_history(fid)[0][2] == "My dad's shop"
        assert CurrentProblemRepository(db).answered_history(fid)[0][1] == "Sales stalled"
        brief = build_founder_brief(db, db.get(Founders, fid))
        assert "Sales stalled" in brief and "My dad's shop" in brief


def test_answer_copy_and_corruption_fail_closed(Session, engine, founders, crypto_on):
    from app.api.v1.diagnosis.repository import DiagnosisRepository
    from app.models.schema import Answers

    (a, _), (b, _) = founders
    with Session() as db:
        sa_, sb = _session_row(db, a), _session_row(db, b)
        db.add_all([Answers(session_id=sa_, founder_id=a, question_id=1, answer_text="a"),
                    Answers(session_id=sb, founder_id=b, question_id=1, answer_text="b")])
        db.commit()
    with engine.begin() as c:
        c.execute(text("UPDATE answers SET answer_text='DECOY', answer_text_enc = "
                       "(SELECT answer_text_enc FROM answers WHERE founder_id=:a) WHERE founder_id=:b"),
                  {"a": a, "b": b})
    with Session() as db, pytest.raises(DecryptionError):
        DiagnosisRepository(db).recent_qa(sb)


def test_report_payload_strength_evidence_filter_moved_to_python(Session, founders, crypto_on):
    from app.api.v1.reports.payload import _strength_evidence
    from app.models.schema import Answers

    fid, _ = founders[0]
    with Session() as db:
        sid = _session_row(db, fid)
        db.add_all([
            Answers(session_id=sid, founder_id=fid, question_id=1, answer_text="Strong cash",
                    score_label="green"),
            Answers(session_id=sid, founder_id=fid, question_id=2, answer_text="   ",
                    score_label="green"),
        ])
        db.commit()
        report = type("R", (), {"session_id": sid, "founder_id": fid})()
        assert _strength_evidence(db, report) == (("cash", "How long is your runway?", "Strong cash"),)


# =============================================================================
# reports
# =============================================================================

def _report(db, fid, **payload):
    from app.models.schema import FounderReports
    from app.api.v1.reasoning.service import business_dna_projections
    sid = _session_row(db, fid)
    r = FounderReports(founder_id=fid, session_id=sid, title="Cash · Oct 2026", **payload)
    r.business_health_band, r.has_red_flags = business_dna_projections(r.business_dna)
    db.add(r)
    db.commit()
    return r.report_id


BDNA = {"band": "fragile", "overall_score": 41, "red_flags": ["cash"], "pillars": []}


def test_report_payloads_encrypted_with_working_projections(Session, engine, founders, crypto_on):
    from app.api.v1.dashboard.repository import DashboardRepository
    from app.models.schema import FounderReports
    from app.quotes.service import build_context

    fid, _ = founders[0]
    with Session() as db:
        rid = _report(db, fid, summary=SECRET, insights={"executive_summary": SECRET},
                      founder_dna={"origin": "dad's shop"}, business_dna=BDNA,
                      narrative_snapshot={"sections": ["x"]})
    row = _raw(engine, "SELECT * FROM founder_reports WHERE report_id=:r", r=rid)
    for col in ("summary", "insights", "founder_dna", "business_dna", "narrative_snapshot"):
        assert row[col] is None, col
        assert row[f"{col}_enc"].startswith("ally1.report."), col
    assert (row["business_health_band"], row["has_red_flags"]) == ("fragile", True)
    assert SECRET not in json.dumps(dict(row), default=str)

    with Session() as db:
        r = db.get(FounderReports, rid)
        assert r.summary == SECRET and r.business_dna["band"] == "fragile"
        assert DashboardRepository().recent_reports(db, fid)[0]["band"] == "fragile"
        assert build_context(db, fid).flagged is True


def test_report_projections_fall_back_to_legacy_json(Session, engine, founders, monkeypatch):
    from app.api.v1.dashboard.repository import DashboardRepository
    from app.quotes.service import build_context

    _crypto_off(monkeypatch)
    fid, _ = founders[0]
    with Session() as db:
        rid = _report(db, fid, summary="legacy", business_dna=BDNA)
    with engine.begin() as c:  # a row written before the projections existed
        c.execute(text("UPDATE founder_reports SET business_health_band=NULL, has_red_flags=NULL "
                       "WHERE report_id=:r"), {"r": rid})
    with Session() as db:
        assert DashboardRepository().recent_reports(db, fid)[0]["band"] == "fragile"
        assert build_context(db, fid).flagged is True


def test_report_founder_dna_whole_value_update_reencrypts(Session, engine, founders, crypto_on):
    from app.models.schema import FounderReports
    fid, _ = founders[0]
    with Session() as db:
        rid = _report(db, fid, founder_dna={"origin": "x"})
    before = _raw(engine, "SELECT founder_dna_enc FROM founder_reports WHERE report_id=:r", r=rid)
    with Session() as db:  # the dna_summaries read-modify-write pattern
        r = db.get(FounderReports, rid)
        merged = dict(r.founder_dna)
        merged["_summaries"] = {"origin": ["s"]}
        r.founder_dna = merged
        db.commit()
    after = _raw(engine, "SELECT founder_dna, founder_dna_enc FROM founder_reports WHERE report_id=:r", r=rid)
    assert after["founder_dna"] is None and after["founder_dna_enc"] != before["founder_dna_enc"]
    with Session() as db:
        assert db.get(FounderReports, rid).founder_dna == {"origin": "x", "_summaries": {"origin": ["s"]}}


def test_internal_report_and_session_scores_encrypted(Session, engine, founders, crypto_on):
    from app.models.schema import InternalIntelligenceReports, Sessions
    fid, _ = founders[0]
    with Session() as db:
        sid = _session_row(db, fid)
        s = db.get(Sessions, sid)
        s.category_risk_scores = {"cash": 0.9}
        db.add(InternalIntelligenceReports(founder_id=fid, session_id=sid,
                                           internal_notes="Founder is in distress.",
                                           distress_signals=[{"signal": "panic"}]))
        db.commit()
    row = _raw(engine, "SELECT internal_notes, internal_notes_enc, distress_signals_enc "
                       "FROM internal_intelligence_reports WHERE founder_id=:f", f=fid)
    assert row["internal_notes"] is None and row["internal_notes_enc"].startswith("ally1.report.")
    srow = _raw(engine, "SELECT category_risk_scores, category_risk_scores_enc FROM sessions "
                        "WHERE session_id=:s", s=sid)
    assert srow["category_risk_scores"] == {} and srow["category_risk_scores_enc"].startswith("ally1.diagnosis.")
    with Session() as db:
        assert db.get(Sessions, sid).category_risk_scores == {"cash": 0.9}


def test_privacy_export_decrypts_and_never_exports_ciphertext(Session, founders, crypto_on):
    from app.privacy.db_repository import SqlAlchemyPrivacyRepository
    fid, _ = founders[0]
    _encrypted_message(Session, fid)
    with Session() as db:
        _report(db, fid, summary=SECRET, business_dna=BDNA)
        bundle = SqlAlchemyPrivacyRepository(db).gather_export(fid, datetime.now(timezone.utc))
    dumped = json.dumps(bundle.sections, default=str)
    assert "ally1." not in dumped and "_enc" not in dumped
    assert SECRET in dumped  # the founder gets their data back, decrypted


# =============================================================================
# attachments
# =============================================================================

class _FakeS3:
    def __init__(self):
        self.objects: dict[str, tuple[bytes, str]] = {}

    def put(self, key, content, *, content_type):
        self.objects[key] = (bytes(content), content_type)

    def get(self, key):
        return self.objects.get(key, (None,))[0]

    def delete(self, key):
        self.objects.pop(key, None)


def _upload(db, fid, storage=None, data=b"%PDF-1.4 secret plan"):
    from app.ai_chat.attachments.sql_repository import SqlAttachmentRepository
    from app.models.schema import FileUploads
    conv = _chat(db).create_conversation(founder_id=fid)
    cid = db.execute(text("SELECT conversation_id FROM conversations WHERE external_id=:x"),
                     {"x": conv.conversation_id}).scalar_one()
    ext = uuid.uuid4().hex
    db.add(FileUploads(founder_id=fid, conversation_id=cid, file_name="plan.pdf",
                       file_type="application/pdf", file_size_bytes=len(data),
                       upload_category="file", external_id=ext, checksum="0" * 64))
    db.flush()
    repo = SqlAttachmentRepository(db, storage)
    repo.add_content(ext, data)
    return repo, ext


@pytest.mark.parametrize("use_s3", [False, True])
def test_attachment_encrypted_before_storage_and_decrypted_for_owner_only(Session, engine, founders, crypto_on, use_s3):
    (a, _), (b, _) = founders
    s3 = _FakeS3() if use_s3 else None
    with Session() as db:
        repo, ext = _upload(db, a, s3)
        row = _raw(engine, "SELECT content, content_encryption, storage_path FROM file_uploads "
                           "WHERE external_id=:x", x=ext)
        stored = s3.objects[row["storage_path"]][0] if use_s3 else bytes(row["content"])
        assert row["content_encryption"] == "ally1.chat"
        assert stored.startswith(b"ALLY1") and b"secret plan" not in stored
        if use_s3:
            assert s3.objects[row["storage_path"]][1] == "application/octet-stream"
        assert repo.get_content(ext, founder_id=a) == b"%PDF-1.4 secret plan"
        # Authorization BEFORE decryption: another founder gets nothing back.
        assert repo.get_content(ext, founder_id=b) is None


def test_attachment_legacy_plaintext_and_tampering(Session, engine, founders, crypto_on, monkeypatch):
    fid, _ = founders[0]
    with Session() as db:
        repo, ext = _upload(db, fid)
    with engine.begin() as c:
        c.execute(text("UPDATE file_uploads SET content = overlay(content placing '\\xff'::bytea "
                       "from 40 for 1) WHERE external_id=:x"), {"x": ext})
    with Session() as db, pytest.raises(DecryptionError):
        from app.ai_chat.attachments.sql_repository import SqlAttachmentRepository
        SqlAttachmentRepository(db).get_content(ext, founder_id=fid)

    _crypto_off(monkeypatch)
    with Session() as db:
        repo, ext2 = _upload(db, fid, data=b"legacy bytes")
        assert _raw(engine, "SELECT content_encryption FROM file_uploads WHERE external_id=:x",
                    x=ext2)["content_encryption"] is None
        assert repo.get_content(ext2, founder_id=fid) == b"legacy bytes"


# =============================================================================
# transactions, RLS, logs
# =============================================================================

def test_rollback_leaves_no_ciphertext_and_no_unusable_key(Session, engine, founders, crypto_on):
    from app.models.schema import Answers
    fid, _ = founders[0]
    with Session() as db:
        sid = _session_row(db, fid)
        db.commit()
    with Session() as db:
        db.add(Answers(session_id=sid, founder_id=fid, question_id=1, answer_text="rolled back"))
        db.flush()
        db.rollback()
    assert _raw(engine, "SELECT count(*) AS n FROM answers WHERE session_id=:s", s=sid)["n"] == 0
    assert _raw(engine, "SELECT count(*) AS n FROM founder_data_keys WHERE founder_id=:f",
                f=fid)["n"] == 0
    with Session() as db:  # the next write works and is readable
        db.add(Answers(session_id=sid, founder_id=fid, question_id=1, answer_text="kept"))
        db.commit()
    with Session() as db:
        from app.api.v1.diagnosis.repository import DiagnosisRepository
        assert DiagnosisRepository(db).recent_qa(sid) == [("How long is your runway?", "kept")]


def test_rls_as_ally_app_encrypts_and_isolates(Session, engine, founders, crypto_on):
    from app.models.schema import Answers
    (a, a_uuid), (b, b_uuid) = founders
    with Session() as db:
        sa_ = _session_row(db, a)
        sb = _session_row(db, b)
        db.commit()
    for fid, fuuid, sid, words in ((a, a_uuid, sa_, "a words"), (b, b_uuid, sb, "b words")):
        with Session() as db:
            set_founder_rls_context(db, fuuid)
            db.execute(text("SET LOCAL ROLE ally_app"))
            db.add(Answers(session_id=sid, founder_id=fid, question_id=1, answer_text=words))
            db.commit()
    with Session() as db:
        set_founder_rls_context(db, a_uuid)
        db.execute(text("SET LOCAL ROLE ally_app"))
        seen = db.execute(text("SELECT founder_id FROM answers")).scalars().all()
        assert set(seen) == {a}
        from app.api.v1.diagnosis.repository import DiagnosisRepository
        assert DiagnosisRepository(db).recent_qa(sa_) == [("How long is your runway?", "a words")]
        # b's session is invisible under a's context, so nothing to decrypt.
        assert DiagnosisRepository(db).recent_qa(sb) == []
        assert set(db.execute(text("SELECT DISTINCT founder_id FROM founder_data_keys")).scalars()) == {a}


def test_no_plaintext_ciphertext_or_keys_in_logs(Session, engine, founders, crypto_on, caplog):
    from app.api.v1.ally.memory.schemas import MemorySearchRequest, MemoryType
    fid, _ = founders[0]
    with caplog.at_level(logging.DEBUG):
        cid = _encrypted_message(Session, fid)
        with Session() as db:
            _memory(db).store(fid, MemoryType.STRATEGIC, SECRET, importance=90, actor="system")
            _report(db, fid, summary=SECRET, business_dna=BDNA)
            _chat(db).get_history(cid)
            _memory(db).search(MemorySearchRequest(founder_id=fid))
        with engine.begin() as c:
            c.execute(text("UPDATE founder_memory SET content_enc = content_enc || 'x' "
                           "WHERE founder_id=:f"), {"f": fid})
        with Session() as db:
            from app.api.v1.ally.memory.sql_repository import build_db_memory_service
            build_db_memory_service(db, resilient=True).search(MemorySearchRequest(founder_id=fid))
    envelopes = [v for (v,) in _raw_all(engine, "SELECT content_enc FROM messages WHERE founder_id=:f", f=fid)]
    rendered = " ".join(JSONFormatter().format(r) + json.dumps(r.__dict__, default=str)
                        for r in caplog.records)
    assert SECRET not in rendered and "Runway is 6 weeks" not in rendered
    for env in envelopes:
        assert env not in rendered and env.split(".")[-1][:40] not in rendered
    assert MASTER not in rendered


def _raw_all(engine, sql, **params):
    with engine.connect() as c:
        return c.execute(text(sql), params).all()


def test_catalog_bindings_are_what_the_models_use():
    """The AAD triple each model attribute encrypts under must be the catalog
    entry -- a drift here would make every existing ciphertext unreadable."""
    from app.core.crypto.orm import encrypted_attributes
    from app.models.partitioned import Message
    from app.models.schema import Answers
    [m] = encrypted_attributes(Message)
    assert m.field == MESSAGE_CONTENT
    [a] = encrypted_attributes(Answers)
    assert a.field == ANSWER_TEXT
