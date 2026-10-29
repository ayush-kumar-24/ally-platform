"""Pricing a transcription, which is billed by the minute and not by tokens.

The rate is read off OpenAI's own pricing page and recorded with the date it
was read (telemetry._AUDIO_PRICING). These tests pin the published figure the
same way test_llm_routing pins $2/$10 for Sonnet: if someone edits the rate,
a test should say so rather than the panel quietly reporting different money.

They also pin the thing that matters more than the arithmetic -- that anything
we cannot price reports as UNKNOWN rather than as zero. A zero is added into
totals and presented as a complete figure; a None is shown as "not priced".
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.llm import telemetry
from app.services.llm.telemetry import audio_rate_per_minute, estimate_audio_cost

MODEL = "whisper-1"
#: developers.openai.com/api/docs/pricing, read 2026-10-29:
#: "Whisper | Transcription | $0.006 / minute".
PUBLISHED_RATE = Decimal("0.006")


def test_the_published_rate_is_what_we_charge_ourselves():
    assert audio_rate_per_minute(MODEL) == PUBLISHED_RATE


def test_a_minute_costs_the_per_minute_rate():
    assert estimate_audio_cost(MODEL, 60) == PUBLISHED_RATE


def test_a_part_minute_is_charged_pro_rata():
    """Not rounded up to a whole minute: most clips in this product are a
    sentence or two, so rounding up would overstate the voice bill several
    times over."""
    assert estimate_audio_cost(MODEL, 30) == PUBLISHED_RATE / 2
    assert estimate_audio_cost(MODEL, 90) == PUBLISHED_RATE * Decimal("1.5")


def test_a_fractional_second_is_not_thrown_away():
    assert estimate_audio_cost(MODEL, 12.5) == (
        PUBLISHED_RATE * Decimal("12.5") / Decimal("60")
    )


# --- what we cannot price -----------------------------------------------------

def test_a_model_with_no_rate_on_file_is_unknown_not_free():
    """THE POINT. Zero would be added into a total and that total presented as
    complete. The panel has to be able to say "we do not know"."""
    assert audio_rate_per_minute("some-future-stt-model") is None
    assert estimate_audio_cost("some-future-stt-model", 60) is None


@pytest.mark.parametrize("seconds", [None, 0, 0.0, -5])
def test_a_missing_or_impossible_duration_is_unknown_not_free(seconds):
    """A priced model with no duration is still uncostable -- the provider does
    not always report one -- and a 0 would hide that behind a number."""
    assert estimate_audio_cost(MODEL, seconds) is None


def test_no_rate_and_no_duration_are_both_reported_as_unknown_but_are_different():
    """`estimate_audio_cost` folds them together because the cost is unknown
    either way. `audio_rate_per_minute` keeps them apart, because the panel
    says different things: "no price on file for this model" is a gap in our
    price list, a missing duration is a gap in the provider's answer."""
    assert estimate_audio_cost(MODEL, None) is None          # rate, no duration
    assert audio_rate_per_minute(MODEL) is not None
    assert audio_rate_per_minute("some-future-stt-model") is None


# --- the two price lists stay apart -------------------------------------------

def test_audio_rates_do_not_leak_into_the_token_price_list():
    """Separate maps on purpose: the token list is dollars per MILLION tokens,
    so an audio rate landing in it would be divided by a million and a
    transcription would read as costing essentially nothing."""
    assert MODEL not in telemetry._PRICING


def test_token_models_have_no_audio_rate():
    assert audio_rate_per_minute("claude-sonnet-5") is None
