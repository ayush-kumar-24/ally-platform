"""Admin user detail: per-session answer counts (scored / not applicable / unscored).

An answer with neither score nor score_label is silently dropped from the
founder's diagnosis. These counts let an admin see that from the panel instead
of needing a privileged production query.
"""
from __future__ import annotations

from app.admin import users_db_repository as mod
from app.admin.users_db_repository import SqlAlchemyAdminUserRepository


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return self._rows


class _FakeDb:
    """Answers each query by what it selects from. Anything else returns no rows."""

    def __init__(self, sessions, counts, counts_fail=False):
        self.sessions, self.counts, self.counts_fail = sessions, counts, counts_fail

    def execute(self, stmt, params=None):
        sql = str(stmt)
        if "from founders" in sql:
            return _Result([{"founder_id": 1, "user_id": None}])
        if "from sessions" in sql:
            return _Result(self.sessions)
        if "from answers" in sql:
            if self.counts_fail:
                raise RuntimeError("boom")
            return _Result(self.counts)
        if "count(*) as n" in sql:
            return _Result([{"n": 0}])
        return _Result([])

    def rollback(self):
        pass


def _detail(monkeypatch, db):
    monkeypatch.setattr(mod, "decrypt_rows", lambda _db, _t, rows: [dict(r) for r in rows])
    from app.services import supabase_admin
    monkeypatch.setattr(supabase_admin, "last_sign_in_at", lambda _uid: None)
    return SqlAlchemyAdminUserRepository(db).get_detail(1)


def test_counts_are_attached_to_each_session(monkeypatch):
    db = _FakeDb(
        sessions=[{"session_id": 33}, {"session_id": 5}, {"session_id": 9}],
        counts=[
            {"session_id": 33, "total": 30, "not_applicable": 7, "unscored": 0},
            {"session_id": 5, "total": 30, "not_applicable": 0, "unscored": 30},
        ],
    )
    d = _detail(monkeypatch, db)
    by_id = {s["session_id"]: s["answer_counts"] for s in d.diagnosis_history}
    assert by_id[33] == {"total": 30, "scored": 23, "not_applicable": 7, "unscored": 0}
    assert by_id[5] == {"total": 30, "scored": 0, "not_applicable": 0, "unscored": 30}
    # A session with no answers yet reads zeros, not missing.
    assert by_id[9] == {"total": 0, "scored": 0, "not_applicable": 0, "unscored": 0}
    assert "answer_counts" not in d.unavailable_sections


def test_failed_count_query_is_named_not_shown_as_zero(monkeypatch):
    db = _FakeDb(sessions=[{"session_id": 33}], counts=[], counts_fail=True)
    d = _detail(monkeypatch, db)
    assert "answer_counts" in d.unavailable_sections
    # No fabricated zeros: the key is absent so the panel says "could not load".
    assert "answer_counts" not in d.diagnosis_history[0]
