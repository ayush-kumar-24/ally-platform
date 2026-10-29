"""Provider-agnostic speech-to-text interface. Mirrors the embeddings/LLM layers:
the voice endpoint depends only on `TranscriptionProvider`, never on a vendor."""

from __future__ import annotations

import abc
from dataclasses import dataclass


class TranscriptionError(Exception):
    """The provider was reached but failed, or is not configured."""


@dataclass(frozen=True)
class Transcript:
    """What came back from one transcription call.

    It used to be the text alone. The rest is here because a voice clip is a
    paid AI call like any other and was the one kind this product never
    recorded: speech-to-text is billed by the MINUTE, not by tokens, so there
    is nothing in a token count that can stand in for how long the recording
    was. `seconds` is what makes the call costable at all.

    `seconds` is None when the provider did not say -- recorded as "not known"
    rather than as zero, which would read as a free call.
    """

    text: str
    seconds: float | None = None
    model: str | None = None


class TranscriptionProvider(abc.ABC):
    name: str

    @abc.abstractmethod
    def transcribe(self, audio: bytes, *, filename: str,
                   content_type: str) -> Transcript:
        """Return the transcript. Raises TranscriptionError on failure."""
        raise NotImplementedError
