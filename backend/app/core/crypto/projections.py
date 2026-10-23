"""Plaintext projections of encrypted JSON (ENCRYPTION_BOUNDARY.md D-14).

`founder_reports.business_dna` is encrypted whole, but two facts from it are
needed in SQL: the dashboard band and the quotes red-flag test. They live in
plaintext projection columns written beside the ciphertext. This is the ONE
definition of how they are derived, shared by the report writer
(reasoning/service.py) and the Step 9 backfill, so a backfilled row and a
freshly written row can never disagree.
"""

from __future__ import annotations


def business_dna_projections(business_dna) -> tuple[str | None, bool | None]:
    """(business_health_band, has_red_flags) for founder_reports.

    Exactly what the legacy SQL computed from the JSON: `business_dna->>'band'`
    and `jsonb_array_length(coalesce(business_dna->'red_flags', '[]')) > 0`
    (NULL business_dna -> no red flags)."""
    if not isinstance(business_dna, dict):
        return None, None
    band = business_dna.get("band")
    flags = business_dna.get("red_flags") or []
    return (str(band) if band is not None else None,
            bool(len(flags)) if isinstance(flags, (list, tuple)) else False)
