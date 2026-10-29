"""Meta Conversions API: what is sent, and above all when nothing is."""
from __future__ import annotations

import hashlib

import pytest

from app.integrations import meta_capi


class _Row:
    def __init__(self, marketing: bool):
        self.marketing = marketing


class _Query:
    def __init__(self, row):
        self._row = row

    def filter(self, *_a, **_k):
        return self

    def order_by(self, *_a, **_k):
        return self

    def first(self):
        return self._row


class _Db:
    """Just enough of a Session for marketing_allowed()."""

    def __init__(self, row):
        self._row = row

    def query(self, *_a, **_k):
        return _Query(self._row)


@pytest.fixture
def switched_on(monkeypatch):
    monkeypatch.setattr(meta_capi.settings, "META_CAPI_ENABLED", True)
    monkeypatch.setattr(meta_capi.settings, "META_PIXEL_ID", "1438720988159394")
    monkeypatch.setattr(meta_capi.settings, "META_CAPI_ACCESS_TOKEN", "test-token")


@pytest.fixture
def sent(monkeypatch):
    calls = []

    class _NoThread:
        def __init__(self, target, args, daemon):
            self._target, self._args = target, args

        def start(self):
            calls.append(self._args[0])

    monkeypatch.setattr(meta_capi.threading, "Thread", _NoThread)
    return calls


def test_off_by_default_sends_nothing(sent):
    assert meta_capi.send_event(_Db(_Row(True)), "CompleteRegistration", event_id="signup-1",
                                founder_id=1, email="a@b.com") is False
    assert sent == []


def test_on_but_no_marketing_choice_sends_nothing(switched_on, sent):
    assert meta_capi.send_event(_Db(None), "CompleteRegistration", event_id="signup-1",
                                founder_id=1, email="a@b.com") is False
    assert sent == []


def test_on_but_marketing_declined_sends_nothing(switched_on, sent):
    assert meta_capi.send_event(_Db(_Row(False)), "Purchase", event_id="purchase-9",
                                founder_id=1, email="a@b.com", value_inr=199) is False
    assert sent == []


def test_on_and_marketing_allowed_sends_one_hashed_event(switched_on, sent):
    assert meta_capi.send_event(_Db(_Row(True)), "Purchase", event_id="purchase-9",
                                founder_id=7, email="  Founder@Example.COM ", value_inr=499,
                                content_name="starter") is True
    assert len(sent) == 1
    event = sent[0]
    assert event["event_name"] == "Purchase"
    assert event["event_id"] == "purchase-9"
    assert event["action_source"] == "website"
    assert event["custom_data"] == {"value": 499.0, "currency": "INR", "content_name": "starter"}
    # The address goes out hashed, trimmed and lower-cased, never in clear.
    expected = hashlib.sha256(b"founder@example.com").hexdigest()
    assert event["user_data"]["em"] == [expected]
    assert "Founder@Example.COM" not in str(event)


def test_signup_event_id_is_stable_per_founder():
    assert meta_capi.signup_event_id(42) == meta_capi.signup_event_id(42) == "signup-42"
