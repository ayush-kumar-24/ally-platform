"""The background cache fills must bind an RLS context before reading.

Production connects as `ally_app`, for which row-level security is on, and
`founder_reports` is one of the tables migration d91c6e4b72aa covers. A
session with no founder context set sees ZERO ROWS on it -- not an error,
just nothing. So a background task that opens a fresh session and calls
`db.get(FounderReport, id)` gets None, and the fill it was scheduled to do
never happens, silently, on every request, forever.

This is invisible everywhere it would normally be caught. Dev and CI connect
as `postgres`, which bypasses RLS, so every test passes and the code looks
right. It cost the action-plan methods and the Founder DNA previews: both
shipped, both were deployed, and neither had ever produced anything live.

These tests assert the binding happens, because the behaviour they protect
cannot be reproduced against a database that ignores RLS.
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.api.v1.reports import routes


class _FakeSession:
    def __init__(self, report=None):
        self.report = report
        self.bound = None

    def get(self, _model, _pk):
        # The real thing returns None when no context is bound -- that is the
        # whole failure being guarded, so the fake reproduces it exactly.
        return self.report if self.bound else None

    def close(self):
        pass


@pytest.fixture
def session(monkeypatch):
    s = _FakeSession(report=SimpleNamespace(report_id=15, founder_id=7))
    monkeypatch.setattr(routes, "SessionLocal", lambda: s)
    monkeypatch.setattr(routes, "set_founder_rls_context",
                        lambda db, uuid: setattr(db, "bound", uuid))
    return s


def test_the_action_plan_fill_binds_the_founder_before_reading(session, monkeypatch):
    seen = {}
    monkeypatch.setattr(routes, "ensure_action_methods",
                        lambda db, report: seen.setdefault("report", report))

    uuid = str(uuid4())
    routes._fill_action_methods(15, uuid)

    assert session.bound == uuid, "no RLS context bound -- the report reads as missing"
    assert seen.get("report") is session.report


def test_the_dna_fill_binds_the_founder_before_reading(session, monkeypatch):
    seen = {}
    monkeypatch.setattr(routes, "ensure_dna_reads", lambda db, report: None)
    monkeypatch.setattr(routes, "ensure_dna_summaries",
                        lambda db, report: seen.setdefault("report", report))

    uuid = str(uuid4())
    routes._fill_dna_summaries(15, uuid)

    assert session.bound == uuid
    assert seen.get("report") is session.report


def test_no_founder_uuid_does_nothing_rather_than_reading_unscoped(session, monkeypatch):
    """Without an identity there is nothing to bind, and reading anyway would
    mean a background job touching rows with no owner established."""
    called = []
    monkeypatch.setattr(routes, "ensure_action_methods",
                        lambda db, report: called.append(report))

    routes._fill_action_methods(15, None)

    assert session.bound is None
    assert called == []


@pytest.mark.parametrize("fill", ["_fill_action_methods", "_fill_dna_summaries"])
def test_the_scheduler_passes_the_founder_through(fill):
    """The task is scheduled with the founder's uuid, or the binding above has
    nothing to bind and the fill is a no-op again."""
    from pathlib import Path

    source = Path(routes.__file__).read_text(encoding="utf-8")
    assert f"background.add_task({fill}, report.report_id, founder.user_id)" in source
