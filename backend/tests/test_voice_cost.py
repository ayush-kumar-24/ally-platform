"""Pricing a transcription, which is billed by the minute and not by tokens.

The rate itself is deliberately ABSENT from the code (see
telemetry._AUDIO_PRICING): no per-minute figure has been read off OpenAI's own
pricing page yet, and a number from a search result or a comparison site is
indistinguishable in that map from a sourced one -- which is how a wrong Sonnet
rate sat in it for weeks.

So these tests pin the two things that must hold whether or not a rate is on
file: an unpriced call reports "not known" rather than zero, and the arithmetic
is pro-rata per minute once a rate is added.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.llm import telemetry
from app.services.llm.telemetry import estimate_audio_cost

MODEL = "whisper-1"


def test_no_rate_on_file_means_the_cost_is_unknown_not_free():
    """The whole point. Zero would read as a call that cost nothing, and the
    panel would add it to a total and present that total as complete."""
    assert estimate_audio_cost(MODEL, 60) is None


@pytest.fixture
def priced(monkeypatch):
    """A rate on file, so the arithmetic can be checked without putting an
    unsourced number into the shipped map."""
    monkeypatch.setitem(telemetry._AUDIO_PRICING, MODEL, Decimal("0.006"))


def test_a_minute_costs_the_per_minute_rate(priced):
    assert estimate_audio_cost(MODEL, 60) == Decimal("0.006")


def test_a_part_minute_is_charged_pro_rata(priced):
    """Not rounded up to a minute: most clips in this product are a sentence or
    two, so rounding would overstate the voice bill several times over."""
    assert estimate_audio_cost(MODEL, 30) == Decimal("0.003")
    assert estimate_audio_cost(MODEL, 90) == Decimal("0.009")


def test_a_fractional_second_is_not_thrown_away(priced):
    assert estimate_audio_cost(MODEL, 12.5) == pytest.approx(
        Decimal("0.006") * Decimal("12.5") / Decimal("60")
    )


@pytest.mark.parametrize("seconds", [None, 0, 0.0, -5])
def test_a_missing_or_impossible_duration_is_unknown_not_free(priced, seconds):
    """A priced model with no duration is still uncostable -- and reporting 0
    would hide that behind a number."""
    assert estimate_audio_cost(MODEL, seconds) is None


def test_an_unknown_model_is_unknown_even_when_another_is_priced(priced):
    assert estimate_audio_cost("some-future-stt-model", 60) is None


def test_audio_rates_do_not_leak_into_the_token_price_list():
    """Separate maps on purpose: the token list is dollars per MILLION tokens,
    so an audio rate landing in it would be divided by a million."""
    assert MODEL not in telemetry._PRICING
