"""The endpoints that cost money per call are rate-limited.

WHY THESE THREE

Rate limits in this codebase sit on the doors that are either guessable (auth)
or expensive (chat). Voice and vision were neither: both are plan-gated, so an
audit of "who may call this" looked clean -- but a plan gate decides WHETHER a
founder may use a feature, never HOW OFTEN. Transcription is billed per minute
of audio and vision uploads buy S3 storage we keep paying for, so an entitled
founder in a loop spent real money at full speed.

The /auth/session figure is pinned here because its name invites a wrong
reading. It does not check a password and does not send or verify an emailed
code -- both happen at Supabase, which limits them separately. It bounds how
often an ALREADY VERIFIED identity is exchanged for Ally tokens, and it is
keyed by IP, so the number has to leave room for several founders behind one
office connection.
"""

import pytest

from app.api.v1.auth import routes as auth_routes
from app.api.v1.vision import router as vision_router
from app.api.v1.voice import router as voice_router


def _limited_paths(module) -> set[str]:
    """Routes carrying at least one rate-limit dependency.

    Read off the built router rather than the source, so a limit that is
    declared but never attached to the endpoint does not pass.
    """
    out = set()
    for route in module.router.routes:
        deps = list(getattr(route, "dependencies", []))
        # route.dependencies holds Depends() markers (.dependency); the
        # resolved tree on route.dependant holds Dependant objects (.call).
        names = [getattr(getattr(d, "dependency", None), "__qualname__", "") for d in deps]
        dependant = getattr(route, "dependant", None)
        if dependant is not None:
            names += [getattr(sub.call, "__qualname__", "")
                      for sub in dependant.dependencies]
        if any("rate_limit" in n for n in names):
            out.add(route.path)
    return out


def test_voice_transcription_is_rate_limited():
    """Billed per minute of audio by the provider -- the one endpoint here
    where a loop spends money rather than CPU."""
    assert "/voice/transcribe" in _limited_paths(voice_router)


def test_vision_image_upload_is_rate_limited():
    """Each call is an S3 PUT plus storage we keep paying for."""
    assert "/vision/territories/{territory_key}/image" in _limited_paths(vision_router)


@pytest.mark.parametrize("name, ceiling", [
    ("voice-transcribe", 12),
    ("vision-upload-image", 20),
])
def test_the_expensive_limits_stay_tight(name, ceiling):
    """A limit that drifts upward is a limit that stops limiting. Pinning the
    ceiling makes raising one a deliberate edit with a reason, not a nudge."""
    import app.api.v1.voice.router as v
    import app.api.v1.vision.router as vi
    found = {
        "voice-transcribe": v.transcribe_rate_limit,
        "vision-upload-image": vi.upload_image_rate_limit,
    }[name]
    assert found is not None
    # The factory closes over its limit; read it back off the closure so the
    # assertion is about the value actually in force, not a repeated literal.
    closed = dict(zip(found.__code__.co_freevars,
                      (c.cell_contents for c in (found.__closure__ or ()))))
    assert closed.get("limit") == ceiling, (
        f"{name} is set to {closed.get('limit')}, expected {ceiling}"
    )


def test_session_exchange_is_limited_but_leaves_room_for_shared_connections():
    """Keyed by IP, so this budget is shared by everyone behind one address.

    Too high and it stops meaning anything; too low and an office arriving
    together locks itself out. The upper bound is the limit doing its job; the
    lower bound is the one a plausible-sounding "make it stricter" would break.
    """
    closed = dict(zip(auth_routes.session_rate_limit.__code__.co_freevars,
                      (c.cell_contents for c in
                       (auth_routes.session_rate_limit.__closure__ or ()))))
    limit = closed.get("limit")
    assert limit <= 10, "a verified-identity exchange does not need a wide door"
    assert limit >= 8, (
        "below this an office or mobile-carrier connection shares too small a "
        "budget -- this endpoint is keyed by IP, not by account"
    )
