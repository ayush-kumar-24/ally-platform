"""An oversized attachment must be refused without being buffered first.

WHAT WAS WRONG

The upload route did `content = file.file.read()` and handed the bytes to
AttachmentService.add_attachment, which checks the size. So the limit described
what could be STORED, not what could be RECEIVED, and nothing bounded the gap:
a logged-in founder POSTing a multi-gigabyte body had it pulled into the
process in full, and only then was told it was too large. One request, one
authenticated user, memory gone.

The limit itself was always there and is still the service's to define. What
changed is WHEN it is consulted -- while reading rather than after.

The test that matters here is the last one. Every other assertion would pass
against a plain read() followed by a size check; only counting the bytes
actually pulled from the stream can tell "refused after reading 2GB" from
"refused after reading 1MB".
"""

import io

import pytest

from app.ai_chat.attachments.errors import AttachmentTooLargeError
from app.api.v1.chat.router import _UPLOAD_CHUNK_BYTES, _read_bounded

LIMIT = 4 * _UPLOAD_CHUNK_BYTES          # 4 MB, a few chunks wide


class FakeUpload:
    """Stands in for UploadFile, counting what is actually pulled from it."""

    def __init__(self, data: bytes):
        self.file = _CountingStream(data)

    @property
    def bytes_read(self) -> int:
        return self.file.bytes_read


class _CountingStream(io.BytesIO):
    def __init__(self, data: bytes):
        super().__init__(data)
        self.bytes_read = 0

    def read(self, size: int = -1) -> bytes:
        chunk = super().read(size)
        self.bytes_read += len(chunk)
        return chunk


def test_a_small_file_is_read_whole():
    upload = FakeUpload(b"x" * 100)
    assert _read_bounded(upload, LIMIT) == b"x" * 100


def test_a_file_spanning_several_chunks_is_reassembled_in_order():
    """Chunked reading must not corrupt or reorder the content -- the checksum
    and every later read of this attachment depend on the bytes being exact."""
    data = bytes(range(256)) * (3 * _UPLOAD_CHUNK_BYTES // 256)
    assert _read_bounded(FakeUpload(data), LIMIT) == data


def test_a_file_exactly_on_the_limit_is_accepted():
    """The boundary. Refusing at exactly the limit would silently move the
    documented maximum down by one byte."""
    data = b"y" * LIMIT
    assert _read_bounded(FakeUpload(data), LIMIT) == data


def test_one_byte_over_the_limit_is_refused():
    with pytest.raises(AttachmentTooLargeError):
        _read_bounded(FakeUpload(b"z" * (LIMIT + 1)), LIMIT)


def test_an_empty_file_is_returned_as_empty_rather_than_hanging():
    """The loop ends on a falsy chunk; an empty body must terminate it, not
    spin."""
    assert _read_bounded(FakeUpload(b""), LIMIT) == b""


def test_the_refusal_names_the_limit():
    """Support reads these. 413 alone does not say what the cap is."""
    with pytest.raises(AttachmentTooLargeError) as caught:
        _read_bounded(FakeUpload(b"z" * (LIMIT + 1)), LIMIT)
    assert str(LIMIT) in caught.value.message


# --- the one that proves the fix -------------------------------------------


def test_an_oversized_upload_is_refused_without_reading_all_of_it():
    """THE POINT OF THE CHANGE.

    A 100x-oversized body must cost roughly one chunk past the limit, not its
    full size. Against the old `file.file.read()` this assertion fails by two
    orders of magnitude, which is exactly the memory an attacker was able to
    spend per request.
    """
    oversized = b"z" * (LIMIT * 100)
    upload = FakeUpload(oversized)

    with pytest.raises(AttachmentTooLargeError):
        _read_bounded(upload, LIMIT)

    assert upload.bytes_read <= LIMIT + _UPLOAD_CHUNK_BYTES, (
        f"read {upload.bytes_read} bytes to refuse a {len(oversized)}-byte upload; "
        "the whole point is to stop at the limit rather than buffer the body first"
    )
    assert upload.bytes_read < len(oversized) / 10, "nowhere near the whole file"
