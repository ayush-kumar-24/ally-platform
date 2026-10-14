"""The stored ciphertext format (app/core/crypto/envelope.py).

The envelope is persisted data: once a value is written in it, every future
version of this code has to read it back. These tests pin the format so a
refactor cannot quietly change it.
"""

from __future__ import annotations

import pytest

from app.core.crypto.domains import DataDomain
from app.core.crypto.envelope import (
    CiphertextEnvelope,
    associated_data,
    is_envelope,
)
from app.core.crypto.errors import EnvelopeFormatError, UnknownDomainError

NONCE = bytes(range(12))
SEALED = bytes(range(100, 140))


def _env(domain=DataDomain.CHAT, version=3):
    return CiphertextEnvelope(domain=domain, key_version=version, nonce=NONCE, sealed=SEALED)


def test_text_form_round_trips_and_is_self_describing():
    text = _env().to_text()
    assert text.startswith("ally1.chat.3.")
    parsed = CiphertextEnvelope.from_text(text)
    assert (parsed.domain, parsed.key_version, parsed.nonce, parsed.sealed) == (
        DataDomain.CHAT, 3, NONCE, SEALED)


def test_binary_form_round_trips():
    blob = _env(DataDomain.REPORT, 7).to_bytes()
    assert blob.startswith(b"ALLY1")
    parsed = CiphertextEnvelope.from_bytes(blob)
    assert (parsed.domain, parsed.key_version, parsed.nonce, parsed.sealed) == (
        DataDomain.REPORT, 7, NONCE, SEALED)


def test_domain_wire_ids_are_frozen():
    # Part of the stored binary format: renumbering silently misreads every
    # S3 object already written.
    assert {d.value: d.wire_id for d in DataDomain} == {
        "profile": 1, "chat": 2, "memory": 3, "diagnosis": 4, "report": 5,
        "workspace": 6, "support": 7, "integration": 8}


@pytest.mark.parametrize("value", [
    "",
    "plaintext",
    "ally1",
    "ally1.chat",
    "ally1.chat.1",
    "ally1.chat.1.",
    "ally1.chat.0.AAAA",                 # version 0 is not a version
    "ally1.nosuchdomain.1." + "A" * 60,  # unknown domain
    "ally1.chat.1.AAAA",                 # body shorter than nonce + tag
    "ally1.chat.1.!!!!" + "A" * 60,      # not base64url
    "ally2.chat.1." + "A" * 60,          # unknown construction
    "gAAAAABfakeFernetToken",            # legacy Fernet is not an envelope
])
def test_corrupted_text_envelopes_are_rejected(value):
    with pytest.raises(EnvelopeFormatError):
        CiphertextEnvelope.from_text(value)


@pytest.mark.parametrize("blob", [
    b"",
    b"ALLY1",
    b"ALLY1" + b"\x02\x00\x00\x00\x01" + b"\x00" * 10,   # too short
    b"ALLY2" + b"\x02\x00\x00\x00\x01" + b"\x00" * 40,   # wrong magic
    b"ALLY1" + b"\x63\x00\x00\x00\x01" + b"\x00" * 40,   # unknown domain id
    b"ALLY1" + b"\x02\x00\x00\x00\x00" + b"\x00" * 40,   # version 0
])
def test_corrupted_binary_envelopes_are_rejected(blob):
    with pytest.raises(EnvelopeFormatError):
        CiphertextEnvelope.from_bytes(blob)


def test_is_envelope_is_a_cheap_prefix_check():
    assert is_envelope(_env().to_text())
    assert is_envelope(_env().to_bytes())
    assert not is_envelope("gAAAAABlegacyFernet")
    assert not is_envelope("")
    assert not is_envelope(None)


def test_repr_never_shows_bytes():
    rendered = repr(_env())
    assert "chat" in rendered and SEALED.hex() not in rendered and str(list(SEALED)) not in rendered


def test_aad_binds_environment_domain_column_and_founder():
    base = associated_data("production", DataDomain.CHAT, "messages", "content", 7)
    assert base == b"ally1|production|chat|messages.content|7"
    assert base != associated_data("staging", DataDomain.CHAT, "messages", "content", 7)
    assert base != associated_data("production", DataDomain.MEMORY, "messages", "content", 7)
    assert base != associated_data("production", DataDomain.CHAT, "messages", "title", 7)
    assert base != associated_data("production", DataDomain.CHAT, "messages", "content", 8)


@pytest.mark.parametrize("table,column", [
    ("messages|x", "content"), ("messages", "content|7"), ("Messages", "content"), ("", "content"),
])
def test_aad_refuses_identifiers_that_could_forge_a_boundary(table, column):
    with pytest.raises(ValueError):
        associated_data("production", DataDomain.CHAT, table, column, 7)


def test_unknown_domain_is_refused():
    with pytest.raises(UnknownDomainError):
        DataDomain.parse("index")  # index keys are not a per-founder domain
