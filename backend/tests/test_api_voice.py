"""API tests for the voice transcription endpoint.

Transport + plan-gating tests over the real FastAPI app via TestClient. The
transcription provider is a fake (dependency override) -- no network call, no
OpenAI dependency for these tests.
"""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_founder_record
from app.api.v1.voice.dependencies import get_transcription_provider
from app.api.v1.voice.validators import MAX_AUDIO_SIZE_BYTES
from app.main import app
from app.services.voice.base import (
    Transcript,
    TranscriptionError,
    TranscriptionProvider,
)


BASE = "/api/v1/voice"


# Several tests below describe the Free tier as it stands DURING THE TESTING
# PHASE, when it carries almost the whole product. At public launch Free is
# emptied (settings.PUBLIC_LAUNCH -- see app/plans/catalog.py) and those
# assertions stop being true by design, not by regression.
#
# They are skipped rather than deleted: the testing-phase shape is the live
# configuration today, and it is worth pinning while it is. Delete them the day
# PUBLIC_LAUNCH becomes the permanent default.
from app.core.config import settings as _settings

testing_phase_only = pytest.mark.skipif(
    _settings.PUBLIC_LAUNCH,
    reason="describes the Free tier before public launch; Free is empty once PUBLIC_LAUNCH is on",
)


class FakeTranscriptionProvider(TranscriptionProvider):
    name = "fake"
    model = "fake-1"

    def __init__(self, text: str = "This is my transcribed answer.",
                 raises: Exception | None = None, seconds: float | None = 8.5):
        self._text = text
        self._raises = raises
        self._seconds = seconds

    def transcribe(self, audio: bytes, *, filename: str,
                   content_type: str) -> Transcript:
        if self._raises is not None:
            raise self._raises
        return Transcript(text=self._text, seconds=self._seconds, model=self.model)


def _client(*, plan_type: str, provider: TranscriptionProvider):
    app.dependency_overrides[get_founder_record] = lambda: SimpleNamespace(
        founder_id=1, plan_type=plan_type,
    )
    app.dependency_overrides[get_transcription_provider] = lambda: provider
    return TestClient(app)


def _teardown():
    app.dependency_overrides.pop(get_founder_record, None)
    app.dependency_overrides.pop(get_transcription_provider, None)


def _audio_file(content: bytes = b"fake-audio-bytes"):
    return {"file": ("note.webm", content, "audio/webm")}


# --- plan gating ---------------------------------------------------------------


def test_free_plan_blocked_from_chat_voice():
    client = _client(plan_type="free", provider=FakeTranscriptionProvider())
    try:
        resp = client.post(f"{BASE}/transcribe", data={"context": "chat"}, files=_audio_file())
        assert resp.status_code == 403
        assert resp.json()["error"] == "FeatureNotInPlanError"
    finally:
        _teardown()


@testing_phase_only
def test_free_plan_allowed_in_diagnosis():
    client = _client(plan_type="free", provider=FakeTranscriptionProvider(text="Churn is the issue."))
    try:
        resp = client.post(f"{BASE}/transcribe", data={"context": "diagnosis"}, files=_audio_file())
        assert resp.status_code == 200
        assert resp.json()["text"] == "Churn is the issue."
    finally:
        _teardown()


@pytest.mark.parametrize("plan", ["starter", "pro"])  # "enterprise" is a DB-level value the catalog doesn't model yet (falls back to Free)
def test_paid_plans_allowed_in_chat(plan):
    client = _client(plan_type=plan, provider=FakeTranscriptionProvider(text="Paid plan works."))
    try:
        resp = client.post(f"{BASE}/transcribe", data={"context": "chat"}, files=_audio_file())
        assert resp.status_code == 200
        assert resp.json()["text"] == "Paid plan works."
    finally:
        _teardown()


@pytest.mark.parametrize("plan", ["starter", "pro"])  # "enterprise" is a DB-level value the catalog doesn't model yet (falls back to Free)
def test_paid_plans_allowed_in_diagnosis(plan):
    client = _client(plan_type=plan, provider=FakeTranscriptionProvider())
    try:
        resp = client.post(f"{BASE}/transcribe", data={"context": "diagnosis"}, files=_audio_file())
        assert resp.status_code == 200
    finally:
        _teardown()


# --- validation ------------------------------------------------------------------


def test_empty_audio_rejected():
    client = _client(plan_type="pro", provider=FakeTranscriptionProvider())
    try:
        resp = client.post(f"{BASE}/transcribe", data={"context": "chat"}, files=_audio_file(b""))
        assert resp.status_code == 422
    finally:
        _teardown()


def test_oversized_audio_rejected():
    client = _client(plan_type="pro", provider=FakeTranscriptionProvider())
    try:
        big = b"x" * (MAX_AUDIO_SIZE_BYTES + 1)
        resp = client.post(f"{BASE}/transcribe", data={"context": "chat"}, files=_audio_file(big))
        assert resp.status_code == 413
    finally:
        _teardown()


def test_invalid_context_rejected():
    client = _client(plan_type="pro", provider=FakeTranscriptionProvider())
    try:
        resp = client.post(f"{BASE}/transcribe", data={"context": "not_a_real_context"}, files=_audio_file())
        assert resp.status_code == 422
    finally:
        _teardown()


# --- provider failure --------------------------------------------------------------


def test_provider_failure_returns_503():
    client = _client(plan_type="pro", provider=FakeTranscriptionProvider(
        raises=TranscriptionError("openai: HTTP 500 after retries"),
    ))
    try:
        resp = client.post(f"{BASE}/transcribe", data={"context": "chat"}, files=_audio_file())
        assert resp.status_code == 503
    finally:
        _teardown()


# --- gating checked BEFORE the paid transcription call runs -----------------------


def test_free_plan_chat_never_reaches_provider():
    """The provider must not be invoked at all for a blocked request -- no wasted
    (paid) API call for a request that was always going to be rejected."""
    class ExplodingProvider(TranscriptionProvider):
        name = "exploding"

        def transcribe(self, audio, *, filename, content_type):
            raise AssertionError("provider.transcribe() must not be called for a blocked request")

    client = _client(plan_type="free", provider=ExplodingProvider())
    try:
        resp = client.post(f"{BASE}/transcribe", data={"context": "chat"}, files=_audio_file())
        assert resp.status_code == 403
    finally:
        _teardown()


# --- telemetry ----------------------------------------------------------------
#
# Voice was the one paid AI call in the product that wrote no row anywhere. It
# shows up in OpenAI's invoice, so the provider total on the AI spend page was
# right -- but nothing could say how many clips were transcribed, for whom, or
# whose share of the bill it was.

def _recorded(monkeypatch) -> list[dict]:
    """Capture what the endpoint hands the telemetry writer."""
    import app.api.v1.voice.router as router_module

    calls: list[dict] = []
    monkeypatch.setattr(router_module, "record_transcription_call",
                        lambda **kw: calls.append(kw))
    return calls


def test_a_transcription_is_recorded_against_the_founder(monkeypatch):
    recorded = _recorded(monkeypatch)
    client = _client(plan_type="pro",
                     provider=FakeTranscriptionProvider(seconds=9.25))
    try:
        resp = client.post(f"{BASE}/transcribe", data={"context": "chat"},
                           files=_audio_file())
        assert resp.status_code == 200
    finally:
        _teardown()

    assert len(recorded) == 1
    row = recorded[0]
    assert row["status"] == "ok"
    assert row["founder_id"] == 1
    assert row["provider"] == "fake"
    assert row["model_id"] == "fake-1"
    assert row["audio_seconds"] == 9.25
    assert row["latency_ms"] >= 0


def test_a_failed_transcription_is_recorded_too(monkeypatch):
    """The error row is the one you most want: a provider that has started
    failing shows up here and nowhere else."""
    recorded = _recorded(monkeypatch)
    client = _client(plan_type="pro", provider=FakeTranscriptionProvider(
        raises=TranscriptionError("openai: HTTP 500")))
    try:
        resp = client.post(f"{BASE}/transcribe", data={"context": "chat"},
                           files=_audio_file())
        assert resp.status_code >= 400
    finally:
        _teardown()

    assert len(recorded) == 1
    assert recorded[0]["status"] == "error"
    assert recorded[0]["founder_id"] == 1
    assert "500" in recorded[0]["error"]


def test_a_blocked_request_records_nothing(monkeypatch):
    """No call was made, so there is nothing to record. A row here would invent
    spend out of a plan refusal."""
    recorded = _recorded(monkeypatch)
    client = _client(plan_type="free", provider=FakeTranscriptionProvider())
    try:
        resp = client.post(f"{BASE}/transcribe", data={"context": "chat"},
                           files=_audio_file())
        assert resp.status_code >= 400
    finally:
        _teardown()

    assert recorded == []


def test_a_clip_with_no_duration_is_still_recorded(monkeypatch):
    """None rather than 0: the call happened and was billed, it is the minutes
    that are unknown."""
    recorded = _recorded(monkeypatch)
    client = _client(plan_type="pro",
                     provider=FakeTranscriptionProvider(seconds=None))
    try:
        client.post(f"{BASE}/transcribe", data={"context": "chat"},
                    files=_audio_file())
    finally:
        _teardown()

    assert recorded[0]["audio_seconds"] is None
    assert recorded[0]["status"] == "ok"
