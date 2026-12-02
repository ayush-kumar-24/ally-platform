"""Voice transcription endpoint.

Transport + plan-gating only. Gating goes through the same entitlement catalog
as every other plan-gated feature (app/plans/catalog.py): VOICE_DIAGNOSIS is
universal (free plan included), VOICE_CHAT is paid-only. That catalog is the
one place tier/feature rules are declared -- this endpoint doesn't decide
"free plan" itself, it just asks the catalog, same as chat_gate/PlanGate do.
`require_feature` (unlike chat_gate's usage/credit checks) is pure catalog
lookup with no DB usage table involved, so this works regardless of whether
PLAN_ENFORCEMENT_ENABLED (the token-metering rollout switch) is on.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import get_founder_record as get_current_founder
from app.api.uploads import read_bounded
from app.middleware.rate_limit import founder_rate_limit
from app.api.v1.voice.dependencies import get_transcription_provider
from app.api.v1.voice.errors import TranscriptionUnavailableError
from app.api.v1.voice.schemas import TranscriptionResponse, VoiceContext
from app.api.v1.voice.errors import AudioTooLargeError
from app.api.v1.voice.validators import MAX_AUDIO_SIZE_BYTES, validate_audio
from app.core.container import container
from app.db.session import get_db
from app.models import Founder
from app.plans.catalog import Feature
from app.services.voice.base import TranscriptionError, TranscriptionProvider
from app.services.voice.telemetry import record_transcription_call

router = APIRouter(prefix="/voice", tags=["voice"])

# Transcription is billed PER MINUTE OF AUDIO by the provider, so an
# unthrottled loop here spends real money rather than merely CPU -- the plan
# gate below decides WHETHER a founder may transcribe, never how often.
#
# 12/minute, keyed to the founder rather than the IP: a recording takes at
# least a few seconds to make, so a dozen a minute is far beyond honest use
# while leaving a founder who re-records a sentence several times untouched.
# Keyed per founder for the reason founder_rate_limit documents -- an IP key
# would throttle unrelated founders behind one office connection and let a
# determined one dodge it by changing networks.
transcribe_rate_limit = founder_rate_limit(
    key="voice-transcribe", limit=12, window_seconds=60,
    founder_id_dependency=get_current_founder,
)

_FEATURE_FOR_CONTEXT = {
    "chat": Feature.VOICE_CHAT,
    "diagnosis": Feature.VOICE_DIAGNOSIS,
    # The identity half of the same journey -- same entitlement. See the note
    # on VoiceContext in schemas.py for why it isn't its own feature.
    "founder_dna": Feature.VOICE_DIAGNOSIS,
}


@router.post("/transcribe", response_model=TranscriptionResponse,
             summary="Transcribe a voice recording",
             dependencies=[Depends(transcribe_rate_limit)])
def transcribe(
    context: VoiceContext = Form(...),
    file: UploadFile = File(...),
    founder: Founder = Depends(get_current_founder),
    provider: TranscriptionProvider = Depends(get_transcription_provider),
    db: Session = Depends(get_db),
) -> TranscriptionResponse:
    entitlements = container.entitlement_service(db)
    entitlements.require_feature(founder.plan_type, _FEATURE_FOR_CONTEXT[context])

    # Bounded, not a plain read(): validate_audio checks the size, but a plain
    # read() has already spent the memory by the time it runs. See
    # app/api/uploads.py. validate_audio still runs below and stays the
    # authority on everything else about the recording.
    content = read_bounded(file, MAX_AUDIO_SIZE_BYTES,
                           too_large=lambda size, limit: AudioTooLargeError(size, limit))
    validate_audio(content)

    # Recorded like every other AI call. This one is billed per minute of audio
    # rather than by tokens, and used to write no row at all -- so a founder who
    # talks instead of typing cost real money and appeared on no page.
    started = time.perf_counter()

    def _elapsed_ms() -> int:
        return int(round((time.perf_counter() - started) * 1000))

    try:
        transcript = provider.transcribe(
            content, filename=file.filename or "recording.webm",
            content_type=file.content_type or "audio/webm",
        )
    except TranscriptionError as exc:
        record_transcription_call(
            provider=getattr(provider, "name", "unknown"),
            model_id=getattr(provider, "model", "unknown"),
            status="error",
            founder_id=founder.founder_id,
            founder_uuid=db.info.get("current_founder_uuid"),
            latency_ms=_elapsed_ms(),
            error=str(exc),
        )
        raise TranscriptionUnavailableError(str(exc)) from exc

    record_transcription_call(
        provider=getattr(provider, "name", "unknown"),
        model_id=transcript.model or getattr(provider, "model", "unknown"),
        status="ok",
        founder_id=founder.founder_id,
        founder_uuid=db.info.get("current_founder_uuid"),
        latency_ms=_elapsed_ms(),
        audio_seconds=transcript.seconds,
    )

    return TranscriptionResponse(text=transcript.text)
