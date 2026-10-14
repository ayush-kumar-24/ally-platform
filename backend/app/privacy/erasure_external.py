"""The parts of account erasure that live outside our database (D-90 step 2).

Kept behind one small interface so AccountDeletionExecutor can be tested
without network access, and so the executor's own rule -- external revocation
must succeed (or be retried) before the founder is stamped erased -- does not
depend on which vendor is behind each call.

Outcomes are short fixed strings, never a vendor error body. Every call is
idempotent: erasure re-runs from the start after any failure.

  identity   Supabase Auth user delete. "deleted" / "absent" / "not_applicable"
             (AUTH_PROVIDER is not supabase). Anything else raises.
  calendar   Google OAuth grant revoke for every calendar_connections row.
             "revoked" / "absent" / "unrevocable" (the stored token cannot be
             decrypted -- its key is gone or the envelope is corrupt, so no
             retry can ever succeed; the row is still deleted with the rest).
             A transport error, a 5xx, or a temporarily unavailable key
             provider raises so the run is retried.
  events     Calendar events Ally created for planning tasks, deleted from the
             founder's own Google calendar while the grant still works.
             Best effort ([UNKNOWN] in RETENTION_AND_ERASURE_POLICY.md §3):
             returns (deleted, failed) counts and never blocks erasure, because
             once the grant is revoked no retry could reach them anyway.

Not covered here, documented as gaps: Cognito AdminDeleteUser (no live Cognito
path in this codebase), and the team-calendar event for a discovery call
(app/services/calendar.py has no cancel API yet).
"""

from __future__ import annotations

from typing import Protocol

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto.errors import EncryptionUnavailableError
from app.core.logger import logger

_GOOGLE_REVOKE = "https://oauth2.googleapis.com/revoke"
_TIMEOUT = 15.0


class ExternalErasureError(RuntimeError):
    """A retryable failure in an external erasure step. The run aborts."""


class ErasureExternal(Protocol):
    def delete_identity(self, user_id: str) -> str: ...
    def revoke_calendar(self, db: Session, founder_id: int) -> str: ...
    def delete_calendar_events(self, db: Session, founder_id: int,
                               event_ids: list[str]) -> tuple[int, int]: ...


class DefaultErasureExternal:
    def delete_identity(self, user_id: str) -> str:
        if (settings.AUTH_PROVIDER or "").strip().lower() != "supabase":
            return "not_applicable"
        from app.services import supabase_admin
        try:
            return supabase_admin.delete_auth_user(user_id)
        except Exception as exc:  # noqa: BLE001 -- normalised to one retryable type
            raise ExternalErasureError(f"identity delete failed ({type(exc).__name__})") from None

    def revoke_calendar(self, db: Session, founder_id: int) -> str:
        from app.calendar_sync import crypto as cal_crypto
        rows = db.execute(text(
            "SELECT refresh_token_encrypted, access_token_encrypted FROM calendar_connections "
            "WHERE founder_id = :fid"), {"fid": founder_id}).all()
        if not rows:
            return "absent"
        outcome = "revoked"
        for refresh_enc, access_enc in rows:
            try:
                token = (cal_crypto.decrypt(refresh_enc, founder_id=founder_id, db=db,
                                            column=cal_crypto.REFRESH_TOKEN_COLUMN)
                         or cal_crypto.decrypt(access_enc, founder_id=founder_id, db=db,
                                               column=cal_crypto.ACCESS_TOKEN_COLUMN))
            except EncryptionUnavailableError:
                raise ExternalErasureError("calendar token key provider unavailable") from None
            except Exception:  # noqa: BLE001 -- unreadable forever: nothing to revoke with
                outcome = "unrevocable"
                continue
            if not token:
                outcome = "unrevocable"
                continue
            try:
                response = httpx.post(_GOOGLE_REVOKE, data={"token": token}, timeout=_TIMEOUT)
            except httpx.HTTPError as exc:
                raise ExternalErasureError(
                    f"google revoke unreachable ({type(exc).__name__})") from None
            # 400 invalid_token: the grant is already gone, which is the goal.
            if response.status_code not in (200, 400):
                raise ExternalErasureError(f"google revoke refused ({response.status_code})")
        return outcome

    def delete_calendar_events(self, db: Session, founder_id: int,
                               event_ids: list[str]) -> tuple[int, int]:
        if not event_ids:
            return 0, 0
        from app.calendar_sync import sync
        deleted = failed = 0
        for event_id in event_ids:
            try:
                ok = sync.delete_event(db, founder_id, event_id)
            except Exception:  # noqa: BLE001 -- best effort by contract
                ok = False
            deleted += int(ok)
            failed += int(not ok)
        if failed:
            logger.warning("erasure: some calendar events could not be deleted",
                           extra={"founder_id": founder_id, "failed_count": failed})
        return deleted, failed
