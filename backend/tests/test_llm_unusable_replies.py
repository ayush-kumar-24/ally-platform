"""Tier 1, step 5, part 2: a reply we paid for and could not use says so.

`status` answers "did the vendor reply". It does not answer "could we use the
reply". A reply that arrives whole and then fails to parse leaves status 'ok'
with the full cost recorded -- correct, we were billed -- but it reads in the
spend report as money well spent. It is not: the caller fell back and the
founder got the deterministic path.

This is not hypothetical. It is the path that produced "Emotional
Intelligence: Farhan." on live reports: the summariser's reply was cut off
mid-JSON, parsing failed, every card quietly fell back to the founder's raw
answer, and nothing anywhere recorded that we had paid for a summary and lost
it.
"""

from __future__ import annotations

import asyncio

import pytest

from app.models.llm import LLMCallLog
from app.services.llm.base import LLMResponse, LLMUsage
from app.services.llm.telemetry import (
    UNUSABLE_NOT_JSON, LoggingLLMProvider, mark_unusable,
)


class _FakeQuery:
    def __init__(self, sink):
        self.sink = sink

    def filter(self, *a, **k):
        return self

    def update(self, values):
        self.sink.append(values)
        return 1


class _FakeSession:
    """Records what would have been written, without a database."""

    def __init__(self, sink, *, fail=False):
        self.sink = sink
        self.fail = fail
        self.committed = False
        self.closed = False
        self.added = []
        # The writer sets an RLS context on its own session before adding the
        # row -- see telemetry.apply_call_log_rls_context.
        self.info = {}

    def in_transaction(self):
        return False

    def query(self, *a, **k):
        if self.fail:
            raise RuntimeError("database is down")
        return _FakeQuery(self.sink)

    def add(self, row):
        self.added.append(row)

    def commit(self):
        self.committed = True

    def close(self):
        self.closed = True


def _response(call_id=7):
    return LLMResponse(text="not json at all", model="claude-sonnet-5",
                       provider="anthropic", usage=LLMUsage(10, 5),
                       call_id=call_id)


# --- the mark itself ---------------------------------------------------------

def test_the_reason_is_recorded_against_the_call_we_paid_for():
    sink = []
    session = _FakeSession(sink)
    mark_unusable(_response(), UNUSABLE_NOT_JSON, session_factory=lambda: session)
    assert sink == [{"unusable_reason": "not_json"}]
    assert session.committed and session.closed


def test_a_call_that_was_never_logged_is_skipped_quietly():
    """An unwrapped provider, or a telemetry write that itself failed, leaves
    no row to annotate. That is not an error."""
    sink = []
    mark_unusable(_response(call_id=None), UNUSABLE_NOT_JSON,
                  session_factory=lambda: _FakeSession(sink))
    assert sink == []


def test_a_database_failure_never_reaches_the_caller():
    """This is bookkeeping about a call that already returned. Failing here
    must not cost the caller the answer it already has."""
    mark_unusable(_response(), UNUSABLE_NOT_JSON,
                  session_factory=lambda: _FakeSession([], fail=True))


def test_a_long_reason_is_cut_to_fit_the_column():
    sink = []
    mark_unusable(_response(), "x" * 200,
                  session_factory=lambda: _FakeSession(sink))
    assert len(sink[0]["unusable_reason"]) == 60


# --- the id has to reach the caller -----------------------------------------

def test_a_logged_call_carries_its_row_id_back_to_the_caller():
    """Without this the mark has nothing to attach to, and the whole feature is
    a no-op that looks like it works."""

    class _Inner:
        name = "anthropic"

        async def generate(self, request):
            return LLMResponse(text="hi", model="claude-sonnet-5",
                               provider="anthropic", usage=LLMUsage(10, 5))

    rows = []

    class _Session(_FakeSession):
        def add(self, row):
            row.call_id = 4242          # what the DB would assign
            rows.append(row)

    wrapped = LoggingLLMProvider(
        _Inner(), task="t", provider="anthropic", model_id="claude-sonnet-5",
        session_factory=lambda: _Session([]),
    )
    out = asyncio.run(wrapped.generate(object()))
    assert out.call_id == 4242
    assert rows and rows[0].status == "ok"


def test_the_cost_and_status_are_left_alone():
    """The call DID succeed and we WERE billed. Marking the reply unusable adds
    a reason; it must not rewrite either of those, or the spend report stops
    adding up to the real bill."""
    sink = []
    mark_unusable(_response(), UNUSABLE_NOT_JSON,
                  session_factory=lambda: _FakeSession(sink))
    assert set(sink[0]) == {"unusable_reason"}


# --- the column exists as the model describes it ----------------------------

def test_the_column_is_on_the_model_and_indexed():
    col = LLMCallLog.__table__.c.unusable_reason
    assert col.nullable is True
    assert col.index is True


# --- the call sites actually report -----------------------------------------

def test_the_next_question_advisor_reports_a_reply_it_could_not_parse(monkeypatch):
    """The advisor falls back to the deterministic pick -- which we could have
    made for free. That is the whole point of recording it."""
    from app.api.v1.diagnosis import advisor as advisor_mod

    marks = []
    monkeypatch.setattr(advisor_mod, "mark_unusable",
                        lambda resp, reason: marks.append(reason))

    class _Provider:
        async def generate(self, request):
            return LLMResponse(text="I'm afraid I can't do that",
                               model="m", provider="p", call_id=1)

    adv = advisor_mod.LLMNextQuestionAdvisor(_Provider())

    class _Q:
        question_id, category, question_text = 1, "Cash", "How is cash?"

    out = asyncio.run(adv.analyze(
        answered_question=_Q(), answer_text="fine",
        shortlist=[_Q()], history=[]))
    assert out is None
    assert marks == ["not_json"]


def test_the_advisor_stays_quiet_when_the_reply_was_usable(monkeypatch):
    from app.api.v1.diagnosis import advisor as advisor_mod

    marks = []
    monkeypatch.setattr(advisor_mod, "mark_unusable",
                        lambda resp, reason: marks.append(reason))

    class _Provider:
        async def generate(self, request):
            return LLMResponse(
                text='{"score_label": "green", "next_question_id": 1}',
                model="m", provider="p", call_id=1)

    adv = advisor_mod.LLMNextQuestionAdvisor(_Provider())

    class _Q:
        question_id, category, question_text = 1, "Cash", "How is cash?"

    out = asyncio.run(adv.analyze(
        answered_question=_Q(), answer_text="fine",
        shortlist=[_Q()], history=[]))
    assert out is not None
    assert marks == []


def test_the_founder_dna_reads_report_a_reply_that_bought_no_cards(monkeypatch):
    """The live "Emotional Intelligence: Farhan." path."""
    from app.api.v1.reasoning.engines import founder_dna_reads as reads_mod

    marks = []
    monkeypatch.setattr(reads_mod, "mark_unusable",
                        lambda resp, reason: marks.append(reason))

    class _Provider:
        async def generate(self, request):
            return LLMResponse(text='{"core_values": ', model="m",
                               provider="p", call_id=9)   # cut off mid-JSON

    out = reads_mod.read_dimensions(
        _Provider(),
        {"core_values": {"question": "What matters?", "answers": ["Promises."]}})
    assert out == {}
    assert marks == ["not_json"]


def test_text_handed_back_directly_is_still_read(monkeypatch):
    """A caller or stub that returns the text itself has no log row to mark --
    but its reply is perfectly good. Treating it as "no text" would turn a
    working reply into an empty Founder DNA section, which is the silent
    failure this change removes, not one to add."""
    from app.api.v1.reasoning.engines import founder_dna_reads as reads_mod

    marks = []
    monkeypatch.setattr(reads_mod, "mark_unusable",
                        lambda resp, reason: marks.append(reason))
    monkeypatch.setattr(reads_mod, "run_sync", lambda coro: coro)
    monkeypatch.setattr(
        reads_mod, "_generate",
        lambda p, r, t: '{"core_values": "You keep your promises."}')

    out = reads_mod.read_dimensions(
        object(),
        {"core_values": {"question": "What matters?", "answers": ["Promises."]}})
    assert out == {"core_values": "You keep your promises."}
    assert marks == []
