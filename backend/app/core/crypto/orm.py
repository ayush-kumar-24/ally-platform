"""Encrypted ORM attributes for the Day 3 dual-format migration.

`EncryptedAttribute` replaces a mapped plaintext attribute on a model with a
Python descriptor of the SAME name, so the many call sites that read
`row.answer_text` / `report.insights` keep working, while storage moves to the
`<column>_enc` sibling column:

    class Answers(Base):
        answer_text_plain = mapped_column("answer_text", Text, nullable=False)
        answer_text_enc   = mapped_column("answer_text_enc", Text)
        answer_text = EncryptedAttribute(ANSWER_TEXT, plain_attr="answer_text_plain",
                                         enc_attr="answer_text_enc", placeholder="")

READ (`row.answer_text`)
  * a value assigned in this unit of work -> that value;
  * `<column>_enc` populated -> decrypted with the row's founder_id through the
    row's own Session. ANY failure raises (CryptoError). The plaintext column is
    never consulted when ciphertext exists;
  * otherwise -> the legacy plaintext column.

WRITE (`row.answer_text = v`)
  The plaintext attribute is set immediately, which marks the row dirty and is
  exactly the old behaviour when no key provider is configured. A Session-wide
  `before_flush` hook then, if a provider IS configured, encrypts the value into
  `<column>_enc` and replaces the plaintext attribute with the placeholder --
  before anything is sent to the database. So with encryption on, plaintext for
  that field is never written.

SQL that names the column (select / where / order by) must use the `_plain` and
`_enc` attributes explicitly and decrypt with app.core.crypto.fields.open_text;
the descriptor deliberately is not a SQL expression.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session, object_session

from app.core.crypto import fields
from app.core.crypto.errors import EncryptionUnavailableError
from app.core.crypto.fields import EncryptedField

_PENDING = "_ally_enc_pending"
_CACHE = "_ally_enc_cache"


class EncryptedAttribute:
    def __init__(self, field: EncryptedField, *, plain_attr: str, enc_attr: str,
                 placeholder: Any = None, json: bool = False,
                 founder_attr: str = "founder_id"):
        self.field = field
        self.plain_attr = plain_attr
        self.enc_attr = enc_attr
        self.placeholder = placeholder
        self.json = json
        self.founder_attr = founder_attr
        self.name = field.column

    def __set_name__(self, owner, name):
        self.name = name

    # --- read ---------------------------------------------------------------

    def __get__(self, obj, owner=None):
        if obj is None:
            return self
        pending = obj.__dict__.get(_PENDING)
        if pending and self.name in pending:
            return pending[self.name]
        enc_value = getattr(obj, self.enc_attr)
        if not fields.has_ciphertext(enc_value):
            return getattr(obj, self.plain_attr)
        cache = obj.__dict__.setdefault(_CACHE, {})
        hit = cache.get(self.name)
        if hit is not None and hit[0] == enc_value:
            return hit[1]
        db = object_session(obj)
        if db is None:
            raise EncryptionUnavailableError(
                f"{self.field.table}.{self.field.column} is encrypted and the row is "
                "not attached to a session")
        founder_id = getattr(obj, self.founder_attr)
        opener = fields.open_json if self.json else fields.open_text
        value = opener(db, self.field, founder_id, None, enc_value)
        cache[self.name] = (enc_value, value)
        return value

    # --- write --------------------------------------------------------------

    def __set__(self, obj, value):
        obj.__dict__.setdefault(_PENDING, {})[self.name] = value
        obj.__dict__.get(_CACHE, {}).pop(self.name, None)
        # Marks the row dirty and is the final write when encryption is off.
        setattr(obj, self.plain_attr, value)
        setattr(obj, self.enc_attr, None)

    def seal_pending(self, session: Session, obj) -> None:
        pending = obj.__dict__.get(_PENDING) or {}
        if self.name not in pending:
            return
        value = pending.pop(self.name)
        if not fields.encryption_enabled():
            return  # plaintext already set by __set__ -- previous behaviour
        founder_id = getattr(obj, self.founder_attr)
        if founder_id is None:
            raise ValueError(f"{self.field.table}.{self.field.column}: founder_id must be "
                             "set before an encrypted value can be stored")
        sealer = fields.seal_json if self.json else fields.seal_text
        plain, enc_value = sealer(session, self.field, founder_id, value,
                                  placeholder=self.placeholder)
        setattr(obj, self.plain_attr, plain)
        setattr(obj, self.enc_attr, enc_value)
        if enc_value is not None:
            obj.__dict__.setdefault(_CACHE, {})[self.name] = (enc_value, value)


def encrypted_attributes(cls) -> list[EncryptedAttribute]:
    found = []
    for klass in cls.__mro__:
        for value in vars(klass).values():
            if isinstance(value, EncryptedAttribute):
                found.append(value)
    return found


@event.listens_for(Session, "before_flush")
def _seal_encrypted_attributes(session: Session, flush_context, instances) -> None:
    for obj in list(session.new) + list(session.dirty):
        if not obj.__dict__.get(_PENDING):
            continue
        for attribute in encrypted_attributes(type(obj)):
            attribute.seal_pending(session, obj)
