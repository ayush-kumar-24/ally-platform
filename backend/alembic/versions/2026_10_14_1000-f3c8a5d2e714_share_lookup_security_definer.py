"""Day 5: resolve report share tokens without the admin RLS context (D-102)

Revision ID: f3c8a5d2e714
Revises: e2b7c4d9a161
Create Date: 2026-10-14 10:00:00

The public share routes (/reports/shared/{token}) have no founder identity, so
they used the admin RLS context -- which lets that request see every founder's
rows, and is only safe as long as nothing after the token lookup ever widens.

This adds one SECURITY DEFINER function that does exactly the lookup and
nothing else:

    public.resolve_report_share(token) -> (share_id, founder_uuid)

It returns a row only for an active, unexpired share with exactly that token,
records the access, and returns the OWNER's identity. The route then runs under
that founder's own RLS context -- it can read the one founder whose link was
opened, never anyone else.

Same pattern as public.get_founder_id(): owned by the migration role, fixed
search_path, EXECUTE revoked from PUBLIC and granted to ally_app only.
[UNKNOWN] (J-2) if the owner role is subject to FORCE ROW LEVEL SECURITY on
report_shares, the function sees nothing; get_founder_id() would fail the same
way, so the existing deployment already proves it is not.

ADDITIVE: no table or row is changed.
"""

from typing import Sequence, Union

from sqlalchemy import text

from alembic import op

revision: str = "f3c8a5d2e714"
down_revision: Union[str, Sequence[str], None] = "e2b7c4d9a161"
branch_labels = None
depends_on = None

ALLY_APP_ROLE = "ally_app"
SIGNATURE = "public.resolve_report_share(text)"


def _ally_app_exists() -> bool:
    """Duplicated per-migration on purpose -- see the note in 7c4f0f1a9d2e."""
    return bool(op.get_bind().execute(
        text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": ALLY_APP_ROLE}).scalar())


def upgrade() -> None:
    op.execute("""
CREATE OR REPLACE FUNCTION public.resolve_report_share(p_token text)
RETURNS TABLE (share_id integer, founder_uuid uuid)
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_share_id integer;
    v_founder_id integer;
BEGIN
    IF p_token IS NULL OR length(p_token) < 16 OR length(p_token) > 200 THEN
        RETURN;
    END IF;
    SELECT s.share_id, s.founder_id INTO v_share_id, v_founder_id
      FROM report_shares s
     WHERE s.share_token = p_token
       AND s.is_active
       AND (s.expires_at IS NULL OR s.expires_at > now());
    IF v_share_id IS NULL THEN
        RETURN;
    END IF;
    UPDATE report_shares
       SET access_count = access_count + 1, last_accessed_at = now()
     WHERE report_shares.share_id = v_share_id;
    RETURN QUERY
        SELECT v_share_id, f.user_id FROM founders f
         WHERE f.founder_id = v_founder_id AND f.deletion_executed_at IS NULL;
END
$$
""")
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    if _ally_app_exists():
        op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO {ALLY_APP_ROLE}")
    else:
        print("[f3c8a5d2e714] ally_app absent: function created, EXECUTE granted to "
              "nobody beyond the owner (the connection role bypasses RLS here).")


def downgrade() -> None:
    """Drops the function. The share routes then fail closed (404) until the
    code is rolled back too."""
    op.execute(f"DROP FUNCTION IF EXISTS {SIGNATURE}")
