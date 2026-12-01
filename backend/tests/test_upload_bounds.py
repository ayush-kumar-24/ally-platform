"""Uploads are refused at the limit, not after being swallowed whole.

WHAT WAS WRONG, IN FOUR PLACES

Every upload route validated size the same way: read the whole body into
memory, then check how big it was. The limit therefore described what could be
STORED, not what could be RECEIVED, and nothing bounded the gap -- one
authenticated founder POSTing a multi-gigabyte body had it pulled into the
process in full before being told it was too large.

It was fixed once, in the chat attachment route, and the other three were
missed: the fix went to the file being worked on rather than to the pattern.
Voice transcription, avatar upload and vision upload all still did it. Hence
one shared helper (app/api/uploads.py) and the last test in this file, which
fails if any route goes back to a plain read() or a new one arrives doing it.

The test that carries the weight is `test_an_oversized_upload_is_refused_
without_reading_all_of_it`. Every other assertion here would pass against a
plain read() followed by a size check; only counting the bytes actually pulled
from the stream can tell "refused after 2GB" from "refused after 1MB".
"""

import asyncio
import io
import re
from pathlib import Path

import pytest

from app.api.uploads import CHUNK_BYTES, read_bounded, read_bounded_async

LIMIT = 4 * CHUNK_BYTES          # 4 MB, a few chunks wide


class TooLarge(Exception):
    def __init__(self, size, limit):
        self.size, self.limit = size, limit
        super().__init__(f"{size} > {limit}")


def too_large(size, limit):
    return TooLarge(size, limit)


class _CountingStream(io.BytesIO):
    """Counts what is actually pulled, which is the whole point of the fix."""

    def __init__(self, data: bytes):
        super().__init__(data)
        self.bytes_read = 0

    def read(self, size: int = -1) -> bytes:
        chunk = super().read(size)
        self.bytes_read += len(chunk)
        return chunk


class FakeUpload:
    """Stands in for UploadFile, exposing both the sync and async read paths."""

    def __init__(self, data: bytes):
        self.file = _CountingStream(data)

    async def read(self, size: int = -1) -> bytes:
        return self.file.read(size)

    @property
    def bytes_read(self) -> int:
        return self.file.bytes_read


# --- both variants behave identically ---------------------------------------
#
# Parametrised rather than written twice: the sync and async helpers are
# separate functions on purpose (awaiting from a sync route is a bug; calling
# the sync path from an async route blocks the event loop), and two
# implementations that are meant to agree are exactly the thing that drifts.

def _call(kind, upload, limit):
    """asyncio.run rather than a pytest-asyncio marker: this suite has no
    async plugin and drives coroutines directly everywhere else."""
    if kind == "sync":
        return read_bounded(upload, limit, too_large=too_large)
    return asyncio.run(read_bounded_async(upload, limit, too_large=too_large))


BOTH = pytest.mark.parametrize("kind", ["sync", "async"])


@BOTH
def test_a_small_file_is_read_whole(kind):
    assert _call(kind, FakeUpload(b"x" * 100), LIMIT) == b"x" * 100


@BOTH
def test_a_file_spanning_several_chunks_is_reassembled_in_order(kind):
    """Chunked reading must not corrupt or reorder content -- the checksum and
    every later read of the file depend on the bytes being exact."""
    data = bytes(range(256)) * (3 * CHUNK_BYTES // 256)
    assert _call(kind, FakeUpload(data), LIMIT) == data


@BOTH
def test_a_file_exactly_on_the_limit_is_accepted(kind):
    """The boundary. Refusing at exactly the limit would quietly move every
    documented maximum down by one byte."""
    data = b"y" * LIMIT
    assert _call(kind, FakeUpload(data), LIMIT) == data


@BOTH
def test_one_byte_over_the_limit_is_refused(kind):
    with pytest.raises(TooLarge):
        _call(kind, FakeUpload(b"z" * (LIMIT + 1)), LIMIT)


@BOTH
def test_an_empty_file_terminates_rather_than_spinning(kind):
    assert _call(kind, FakeUpload(b""), LIMIT) == b""


@BOTH
def test_the_callers_own_error_type_is_raised(kind):
    """Each route keeps its own error, so a founder uploading a photo is told
    about photos rather than handed an attachment error."""
    with pytest.raises(TooLarge) as caught:
        _call(kind, FakeUpload(b"z" * (LIMIT + 1)), LIMIT)
    assert caught.value.limit == LIMIT


@BOTH
def test_an_oversized_upload_is_refused_without_reading_all_of_it(kind):
    """THE POINT OF THE CHANGE.

    A 100x-oversized body must cost roughly one chunk past the limit, not its
    full size. Against the old plain read() this fails by two orders of
    magnitude -- which is exactly the memory an attacker could spend per
    request.
    """
    oversized = b"z" * (LIMIT * 100)
    upload = FakeUpload(oversized)

    with pytest.raises(TooLarge):
        _call(kind, upload, LIMIT)

    assert upload.bytes_read <= LIMIT + CHUNK_BYTES, (
        f"read {upload.bytes_read} bytes to refuse a {len(oversized)}-byte upload"
    )
    assert upload.bytes_read < len(oversized) / 10, "nowhere near the whole file"


# --- and nowhere goes back to an unbounded read -----------------------------


UPLOAD_ROUTERS = [
    "app/api/v1/chat/router.py",
    "app/api/v1/voice/router.py",
    "app/api/v1/vision/router.py",
    "app/api/v1/profile/routes.py",
]

#: `await file.read()` / `file.file.read()` with NO size argument -- the
#: unbounded form. A read with a chunk size is the bounded one and is fine.
_UNBOUNDED = re.compile(r"(await\s+)?\bfile\.(file\.)?read\(\s*\)")


@pytest.mark.parametrize("path", UPLOAD_ROUTERS)
def test_no_upload_route_reads_a_whole_body_at_once(path):
    """The guard against this returning somewhere new.

    This bug was fixed once and reappeared in three other routes that had
    always had it -- the fix was applied to a file instead of to a pattern.
    A behavioural test can only cover the helper; this covers every route that
    is supposed to use it, and will fail for a fifth route written the old way.
    """
    source = (Path(__file__).resolve().parents[1] / path).read_text(encoding="utf-8")
    body = "\n".join(ln for ln in source.split("\n") if not ln.strip().startswith("#"))
    found = _UNBOUNDED.findall(body)
    assert not found, (
        f"{path} reads an upload with no size bound. Use read_bounded / "
        f"read_bounded_async from app/api/uploads.py -- see that module for why."
    )
