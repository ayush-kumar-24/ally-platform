"""Voice-path AI telemetry -- the third writer of `llm_call_log`, and the one
that was missing.

WHAT WAS MISSING. Voice typing is a paid call to OpenAI, offered on five
screens (Ally chat, the diagnosis, the current problem, the Founder DNA chat
and the onboarding profile build), and it wrote nothing anywhere. It showed up
in OpenAI's own invoice, so the AI spend page's provider total was right, but
nothing could say how many clips were transcribed, for whom, or how much of
the bill was theirs. "Which founder is expensive to serve" silently excluded
everyone who talks instead of types.

WHY IT IS ITS OWN WRITER rather than LoggingLLMProvider. That decorator wraps
an `LLMProvider` and measures prompts and tokens; a transcription has neither.
What it has is a DURATION, which is what it is billed on. The row's shape is
the same, the arithmetic is not.

Same two rules as the other two writers, for the same reasons: the row is
written on its OWN short-lived session (so it survives the request rolling
back), and a logging failure is logged and swallowed. A founder being told
"your recording could not be transcribed" because telemetry failed would be
trading a product outage for an observability gap.
"""

from __future__ import annotations

from app.core.logger import logger
from app.models.llm import LLMCallLog
from app.services.llm.telemetry import apply_call_log_rls_context, estimate_audio_cost

#: What these rows are FOR, in `llm_call_log.task`. Not an `LLMTask`: there is
#: no `model_task_routing` row behind it, because the transcription provider is
#: chosen by configuration rather than by the task router.
VOICE_TASK = "voice_transcription"


def record_transcription_call(
    *,
    provider: str,
    model_id: str,
    status: str,
    founder_id: int | None,
    founder_uuid: str | None = None,
    latency_ms: int,
    audio_seconds: float | None = None,
    error: str | None = None,
    session_factory=None,
) -> None:
    """Write one `llm_call_log` row for a transcription attempt.

    `audio_seconds` is the clip's length as the provider reported it, and the
    only thing that makes the call costable -- see the column's own note in
    models/llm.py. Token columns stay NULL rather than 0: a transcription has
    no prompt, and 0 would read as one that was measured and found empty.
    """
    row = LLMCallLog(
        task=VOICE_TASK,
        provider=provider,
        model_id=model_id,
        status=status,
        audio_seconds=audio_seconds,
        latency_ms=latency_ms,
        estimated_cost_usd=(
            estimate_audio_cost(model_id, audio_seconds) if status == "ok" else None
        ),
        founder_id=founder_id,
        session_id=None,
        error=error[:500] if error else None,
    )

    factory = session_factory
    if factory is None:
        from app.db.session import SessionLocal  # lazy: own short-lived session

        factory = SessionLocal
    try:
        session = factory()
        try:
            apply_call_log_rls_context(session, founder_uuid)
            session.add(row)
            session.commit()
        finally:
            closer = getattr(session, "close", None)
            if callable(closer):
                closer()
    except Exception as exc:  # noqa: BLE001 -- never break the transcription
        logger.warning("voice llm_call_log write failed (ignored)", exc_info=exc)
