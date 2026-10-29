from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.api import deps as api_deps
from app.db.session import _apply_rls_context, set_founder_rls_context
from app.services import provisioning


FOUNDER_UUID = "11111111-1111-4111-8111-111111111111"


def test_after_begin_applies_transaction_local_founder_context():
    session = MagicMock()
    session.info = {"current_founder_uuid": FOUNDER_UUID}
    connection = MagicMock()

    _apply_rls_context(session, None, connection)

    connection.execute.assert_called_once()
    statement, params = connection.execute.call_args.args
    sql = str(statement)

    assert "app.current_founder_uuid" in sql
    assert "true" in sql.lower()
    assert params == {"founder_uuid": FOUNDER_UUID}


def test_set_founder_context_applies_immediately_inside_active_transaction():
    db = MagicMock()
    db.info = {}
    db.in_transaction.return_value = True

    set_founder_rls_context(db, FOUNDER_UUID)

    assert db.info["current_founder_uuid"] == FOUNDER_UUID
    db.execute.assert_called_once()

    statement, params = db.execute.call_args.args
    assert "app.current_founder_uuid" in str(statement)
    assert "true" in str(statement).lower()
    assert params == {"founder_uuid": FOUNDER_UUID}


def test_provisioning_sets_context_before_founder_lookup(monkeypatch):
    events = []
    existing = object()
    db = MagicMock()

    identity = SimpleNamespace(
        id=FOUNDER_UUID,
        email="founder@example.com",
        provider="supabase",
    )

    monkeypatch.setattr(
        provisioning,
        "set_founder_rls_context",
        lambda db, founder_uuid: events.append(("context", founder_uuid)),
    )

    monkeypatch.setattr(
        provisioning.founder_repository,
        "get_by_user_id",
        lambda db, user_uuid: events.append(("lookup", str(user_uuid))) or existing,
    )

    result = provisioning.ensure_founder(identity, db)

    assert result is existing
    assert events == [
        ("context", FOUNDER_UUID),
        ("lookup", FOUNDER_UUID),
    ]


def test_api_dependency_sets_context_before_founder_lookup(monkeypatch):
    events = []
    founder = object()
    db = MagicMock()

    auth_user = SimpleNamespace(id=FOUNDER_UUID)

    monkeypatch.setattr(
        api_deps,
        "set_founder_rls_context",
        lambda db, founder_uuid: events.append(("context", founder_uuid)),
    )

    monkeypatch.setattr(
        api_deps.founder_repository,
        "get_by_user_id",
        lambda db, user_uuid: events.append(("lookup", str(user_uuid))) or founder,
    )

    result = api_deps.get_founder_record(auth_user=auth_user, db=db)

    assert result is founder
    assert events == [
        ("context", FOUNDER_UUID),
        ("lookup", FOUNDER_UUID),
    ]

# --- acting_for_founder ------------------------------------------------------
#
# Used where a server-initiated job works through founders one at a time on a
# session that already belongs to somebody else: the report reconciliation
# sweep (admin context, so it can find orphaned sessions) and the admin
# panel's "regenerate this founder's report" (the admin's own request
# session). Restoring is the point -- the session outlives the block.

class _Sess:
    """A session double that carries context the way a real one does."""

    def __init__(self, info=None):
        self.info = dict(info or {})
        self.statements = []

    def in_transaction(self):
        return True

    def execute(self, statement, params=None):
        self.statements.append((str(statement), params))


def test_acting_for_founder_switches_and_puts_the_previous_one_back():
    from app.db.session import acting_for_founder

    other = "22222222-2222-4222-8222-222222222222"
    db = _Sess({"current_founder_uuid": FOUNDER_UUID})

    with acting_for_founder(db, other):
        assert db.info["current_founder_uuid"] == other

    assert db.info["current_founder_uuid"] == FOUNDER_UUID


def test_acting_for_founder_clears_an_identity_the_session_did_not_have():
    """The sweep's session starts with no founder at all (it runs under the
    admin context). Leaving the last founder it happened to process on the
    session would silently re-scope whatever ran next."""
    from app.db.session import acting_for_founder

    db = _Sess()

    with acting_for_founder(db, FOUNDER_UUID):
        assert db.info["current_founder_uuid"] == FOUNDER_UUID

    assert "current_founder_uuid" not in db.info
    # And cleared in the database too, not just in the session's own bookkeeping
    # -- the setting is read by get_founder_id() inside this same transaction.
    assert any("app.current_founder_uuid" in sql and "''" in sql
               for sql, _ in db.statements)


def test_acting_for_founder_restores_even_when_the_block_raises():
    from app.db.session import acting_for_founder

    db = _Sess({"current_founder_uuid": FOUNDER_UUID})

    with pytest.raises(RuntimeError):
        with acting_for_founder(db, "33333333-3333-4333-8333-333333333333"):
            raise RuntimeError("the pipeline failed")

    assert db.info["current_founder_uuid"] == FOUNDER_UUID
