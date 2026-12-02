"""Reading an uploaded file without letting its size decide our memory use.

THE PROBLEM THIS SOLVES

Every upload route in this API validated size the same way: read the whole body
into memory, then check how big it was. That makes the limit a statement about
what may be STORED, not about what may be RECEIVED, and nothing bounded the gap
between them. One authenticated founder POSTing a multi-gigabyte body had it
pulled into the process in full, and was only then told it was too large.
Four routes, four copies of the same mistake: chat attachments, voice
transcription, avatars and vision images.

Reading forward in chunks closes it. The refusal lands at limit + one chunk
rather than at whatever size the client chose to send, so an oversized upload
costs a megabyte instead of its own weight.

WHY THIS LIVES HERE AND NOT IN EACH ROUTER

It was fixed once, in the chat router, and the other three were missed -- the
fix was applied to the file being worked on rather than to the pattern. One
shared helper is the difference between fixing this once and fixing it four
times, and it is the only reason a fifth upload route added later starts out
correct.

Each caller keeps its OWN error type: a founder uploading a photo should be
told about photos, not handed an attachment error. `too_large` is therefore a
factory the caller supplies, not something decided here.
"""

from __future__ import annotations

from typing import Callable

from fastapi import UploadFile

#: One megabyte per read. Small enough that an oversized upload is refused
#: having cost a megabyte rather than its full size; large enough that an
#: ordinary file is a handful of iterations.
CHUNK_BYTES = 1024 * 1024

#: Built by the caller from the bytes seen so far and the limit. The size it is
#: given is a LOWER BOUND on the real one -- deliberately, since establishing
#: the true size would mean reading the thing we are refusing to read.
TooLargeFactory = Callable[[int, int], Exception]


def _guard(total: int, limit: int, too_large: TooLargeFactory) -> None:
    # Strictly greater, so a file exactly ON the limit is accepted. Refusing at
    # equality would quietly move every documented maximum down by one byte.
    if total > limit:
        raise too_large(total, limit)


def read_bounded(file: UploadFile, limit: int, *, too_large: TooLargeFactory) -> bytes:
    """Read a whole upload, refusing as soon as it passes `limit`.

    For the sync routes. `file.file` is the underlying SpooledTemporaryFile, so
    this does not touch the event loop and is safe to call from a `def`
    endpoint, which FastAPI already runs in its threadpool.
    """
    chunks: list[bytes] = []
    total = 0
    while chunk := file.file.read(CHUNK_BYTES):
        total += len(chunk)
        _guard(total, limit, too_large)
        chunks.append(chunk)
    return b"".join(chunks)


async def read_bounded_async(file: UploadFile, limit: int, *,
                             too_large: TooLargeFactory) -> bytes:
    """The same, for `async def` endpoints.

    Separate from read_bounded rather than one function that guesses: awaiting
    UploadFile.read() from a sync route is a bug, and calling the sync path from
    an async route blocks the event loop for the length of the upload. Which one
    a route needs is a property of the route, so the route picks.
    """
    chunks: list[bytes] = []
    total = 0
    while chunk := await file.read(CHUNK_BYTES):
        total += len(chunk)
        _guard(total, limit, too_large)
        chunks.append(chunk)
    return b"".join(chunks)
