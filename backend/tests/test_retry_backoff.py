"""Retries do not all wait the same amount, and never less than the vendor asked.

WHY THIS MATTERS

The wait was `backoff * 2**(attempt - 1)`, exactly. With several requests in
flight when a 429 arrives, every one of them waited precisely 0.5s, then
precisely 1s, and retried in lockstep -- reassembling on each round the retry
storm that provoked the 429 in the first place. That is how a brief rate limit
becomes a sustained one.

Both directions of error are visible, which is why the bounds below are checked
from both sides:

  no jitter    -> the lockstep above.
  full jitter  -> a uniform draw from [0, delay) can return a near-zero wait,
                  which on a 429 is worse than not backing off at all.

The same computation existed in three separate retry loops (LLM providers,
embedding providers, Whisper), and the Whisper copy was the expression inlined
at two call sites rather than a method. The last test here is the one that
keeps a fourth copy from appearing.
"""

from pathlib import Path

import pytest

from app.services.retry_backoff import RETRY_AFTER_SPREAD_SECONDS, delay_for

BASE = 0.5
LO = staticmethod(lambda: 0.0)


def _d(attempt, retry_after=None, *, draw=0.0, base=BASE):
    return delay_for(attempt, retry_after, base=base, rand=lambda: draw)


# --- the shape of the jitter ------------------------------------------------


def test_half_the_delay_is_always_kept():
    """Equal jitter, not full jitter: the lowest possible draw still waits half
    the intended delay. A near-zero wait on a 429 is the failure mode this
    avoids."""
    assert _d(1, draw=0.0) == pytest.approx(0.25)


def test_the_delay_never_reaches_the_undithered_value():
    """The upper bound is the OLD fixed delay, approached but not hit, so the
    change can only ever reduce the wait -- never extend a retry beyond what
    the previous behaviour would have allowed."""
    assert _d(1, draw=0.999999) < BASE
    assert _d(1, draw=0.999999) == pytest.approx(BASE, rel=1e-5)


def test_two_callers_drawing_differently_do_not_collide():
    """The whole point. Same attempt, same base, different waits."""
    assert _d(1, draw=0.1) != _d(1, draw=0.9)


def test_it_still_backs_off_exponentially():
    """Jitter must not flatten the curve: a later attempt still waits longer.
    Compared at a FIXED draw, so this measures the base and not the dice."""
    waits = [_d(a, draw=0.5) for a in (1, 2, 3, 4)]
    assert waits == sorted(waits)
    assert waits[3] > waits[0] * 4


def test_the_window_for_each_attempt_is_half_the_previous_ceiling():
    """attempt n draws from [base*2^(n-1)/2, base*2^(n-1)). Checked explicitly
    because an off-by-one in the exponent survives every test above."""
    for attempt in (1, 2, 3):
        ceiling = BASE * (2 ** (attempt - 1))
        assert _d(attempt, draw=0.0) == pytest.approx(ceiling / 2)
        assert _d(attempt, draw=0.999999) == pytest.approx(ceiling, rel=1e-5)


# --- the vendor's own answer wins ------------------------------------------


def test_a_retry_after_is_never_shortened():
    """Cutting into what the vendor's rate limiter asked for, in order to
    'spread the load', is us deciding we know better than they do."""
    for draw in (0.0, 0.5, 0.999999):
        assert _d(1, 60.0, draw=draw) >= 60.0


def test_a_retry_after_is_only_spread_a_little():
    """Enough to break up a synchronised crowd; not enough to look like we
    ignored the header."""
    assert _d(1, 60.0, draw=0.999999) < 60.0 + RETRY_AFTER_SPREAD_SECONDS + 0.001
    assert RETRY_AFTER_SPREAD_SECONDS <= 2.0


def test_a_retry_after_ignores_the_attempt_number():
    """It is an instruction, not an input to our own curve. Doubling it per
    attempt would turn a 60s header into eight minutes by attempt four."""
    assert _d(1, 60.0, draw=0.25) == _d(4, 60.0, draw=0.25)


def test_a_zero_retry_after_is_honoured_not_treated_as_absent():
    """`0` and `None` mean different things: "go now" and "no guidance". If a
    falsy check were used instead of `is None`, a Retry-After: 0 would silently
    become a full exponential wait."""
    assert _d(3, 0.0, draw=0.0) == pytest.approx(0.0)
    assert _d(3, None, draw=0.0) == pytest.approx(1.0)


# --- one copy, not four -----------------------------------------------------

RETRY_LOOPS = [
    "app/services/llm/providers/_base.py",
    "app/services/embeddings/providers/_base.py",
    "app/services/voice/openai_whisper.py",
]


@pytest.mark.parametrize("path", RETRY_LOOPS)
def test_every_retry_loop_uses_the_shared_helper(path):
    source = (Path(__file__).resolve().parents[1] / path).read_text(encoding="utf-8")
    assert "from app.services.retry_backoff import delay_for" in source, (
        f"{path} has its own backoff again"
    )


@pytest.mark.parametrize("path", RETRY_LOOPS)
def test_no_retry_loop_recomputes_the_delay_itself(path):
    """The pattern, not the file. This is the test that would have caught the
    upload bound being applied to one route out of four."""
    source = (Path(__file__).resolve().parents[1] / path).read_text(encoding="utf-8")
    assert "backoff * (2 ** (attempt - 1))" not in source, (
        f"{path} computes an undithered exponential delay inline"
    )
