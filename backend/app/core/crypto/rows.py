"""Dual-format decryption for readers that see WHOLE ROWS (`select *`).

Raw-SQL readers that return every column -- the privacy export, the admin user
detail view -- would otherwise hand out an ally1 envelope next to an empty
placeholder. `decrypt_row` replaces each encrypted field with its value and
removes the `_enc` column, following the same rule as everywhere else: the
ciphertext wins and any failure raises; plaintext is used only when no
ciphertext exists. The row's own `founder_id` is the decryption binding.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.core.crypto.catalog import BY_TABLE
from app.core.crypto.fields import has_ciphertext, open_json, open_text


def decrypt_row(db, table: str, row: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(row)
    specs = BY_TABLE.get(table, ())
    if not specs:
        return out
    founder_id = out.get("founder_id")
    for field, is_json in specs:
        # Same "is there ciphertext" rule as open_text: '' in `_enc` is none.
        if founder_id is None and has_ciphertext(out.get(field.enc_column)):
            raise ValueError(f"{table}: an encrypted row was read without its founder_id")
        enc_value = out.pop(field.enc_column, None)
        if field.column not in out and enc_value is None:
            continue
        opener = open_json if is_json else open_text
        out[field.column] = opener(db, field, int(founder_id) if founder_id is not None else 0,
                                   out.get(field.column), enc_value)
    return out


def decrypt_rows(db, table: str, rows) -> list[dict[str, Any]]:
    return [decrypt_row(db, table, r) for r in rows]
