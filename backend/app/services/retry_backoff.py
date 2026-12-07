"""How long to wait before retrying, without everyone waiting the same amount.

THE PROBLEM THIS SOLVES

Three retry loops -- the LLM providers, the embedding providers and Whisper
transcription -- each computed their wait as `backoff * 2**(attempt - 1)`,
exactly. With several requests in flight when a 429 arrives, every one of them
waits precisely 0.5s, then precisely 1s, and retries in lockstep. The retry
storm that provoked the 429 is reassembled on each round, which is how a brief
rate limit becomes a sustained one.

WHY THIS LIVES HERE AND NOT IN EACH LOOP

The same four-line computation was written out three times, and the third copy
(Whisper) was not even a method -- it was the expression inlined at two call
sites. Fixing it in one of them and leaving the other two is how the upload
bound ended up applied to one route out of four. One shared function is the
only version of this that stays fixed.

EQUAL JITTER, NOT FULL JITTER

Full jitter -- a uniform draw from [0, delay) -- can return a near-zero wait,
which on a 429 is worse than not backing off at all. Half the delay is kept
fixed and half is random, so callers are de-correlated while every one of them
still waits at least half of what was intended.
"""

from __future__ import annotations

import random
from typing import Callable

#: Added to a vendor-supplied Retry-After, never subtracted from it. Enough to
#: break up a synchronised crowd, small enough that it cannot be mistaken for
#: us disregarding what the vendor asked for.
RETRY_AFTER_SPREAD_SECONDS = 1.0


def delay_for(
    attempt: int,
    retry_after: float | None,
    *,
    base: float,
    rand: Callable[[], float] = random.random,
) -> float:
    """Seconds to wait before `attempt + 1`.

    `retry_after` is the vendor's own answer, parsed from the Retry-After
    header. It is honoured as given and only ever has a small random amount
    ADDED: shortening what the vendor asked for in order to "spread the load"
    would be us deciding we know better than their rate limiter.

    `rand` returns [0.0, 1.0) and exists so a test can pin the draw. Without it
    the only testable property of a jittered delay is its range, which cannot
    distinguish equal jitter from full jitter.
    """
    if retry_after is not None:
        return retry_after + rand() * RETRY_AFTER_SPREAD_SECONDS
    delay = base * (2 ** (attempt - 1))
    return delay / 2 + rand() * (delay / 2)
