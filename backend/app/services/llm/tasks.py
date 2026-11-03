"""Task-oriented LLM factory -- the ONE entry point engines use.

Engines call `provider_for_task(db, LLMTask.X)` and get a ready provider: the
model is resolved from the DB (task->model routing), the concrete adapter comes
from the registry (nothing vendor-specific leaks here), and every call is logged
to llm_call_log. Adding a cheaper model for a task later is a DB UPDATE -- no
engine code changes.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.logger import logger
from app.services.llm.base import LLMProvider
from app.services.llm.failover import FailoverLLMProvider
from app.services.llm.registry import get_provider
from app.services.llm.router import LLMTask, TaskModel, resolve_task_model
from app.services.llm.telemetry import LoggingLLMProvider

__all__ = ["LLMTask", "TaskModel", "provider_for_task"]


def provider_for_task(
    db: Session,
    task: str,
    *,
    logged_as: str | None = None,
    founder_id: int | None = None,
    session_id: int | None = None,
) -> LLMProvider:
    """Build the telemetry-wrapped provider that serves `task`, per DB routing.

    `logged_as` separates WHAT A CALL WAS FOR from WHICH ROW ROUTED IT. Several
    jobs legitimately share one routing row -- four share `diagnosis_reasoning`
    -- and the spend report groups by the logged name, so without this they
    arrive as one line and it cannot say which of them is spending. Routing is
    unaffected: the row looked up is still `task`. See LLMJob in router.py.
    """
    tm = resolve_task_model(db, task)
    base = get_provider(tm.provider)

    founder_uuid = db.info.get("current_founder_uuid")
    if founder_id is None and founder_uuid:
        founder_id = db.execute(text("SELECT get_founder_id()")).scalar_one_or_none()
    # Pin the resolved model; providers build fresh per resolve, so this is safe.
    if hasattr(base, "with_model"):
        base = base.with_model(tm.model_id)

    def _wrap(inner: LLMProvider, provider_name: str, model_id: str) -> LoggingLLMProvider:
        """Telemetry around one vendor. Built per leg so a failover records the
        vendor and model that actually served the call, not the one we asked
        first."""
        return LoggingLLMProvider(
            inner,
            task=logged_as or task,
            provider=provider_name,
            model_id=model_id,
            founder_id=founder_id,
            founder_uuid=founder_uuid,
            session_id=session_id,
        )

    primary = _wrap(base, tm.provider, tm.model_id)
    backup = _build_backup(tm)
    return FailoverLLMProvider(primary, _wrap(*backup)) if backup else primary


def _build_backup(tm: TaskModel) -> tuple[LLMProvider, str, str] | None:
    """The second vendor to try, or None when there is not one to try.

    None in every case where a failover would be pointless or surprising:

      * nothing configured -- the shipped default, and byte-for-byte the old
        behaviour;
      * only one of provider/model set -- half a configuration would send the
        backup to its adapter's own default model, which is not a model anyone
        chose for this task;
      * the backup names the provider the task already uses -- retrying a
        revoked key against the same key is not failover, it is two failures
        and two rows.

    A backup that cannot be BUILT (not registered, no key) is also None rather
    than an exception: it would otherwise take down the primary call too, which
    would make configuring a safety net strictly worse than having none.
    """
    settings = _settings()
    name = (settings.LLM_FALLBACK_PROVIDER or "").strip()
    model = (settings.LLM_FALLBACK_MODEL or "").strip()
    if not name or not model or name == tm.provider:
        return None
    try:
        provider = get_provider(name)
    except Exception as exc:  # noqa: BLE001 -- see the docstring
        logger.warning(
            "llm fallback provider could not be built; serving without a backup",
            extra={"fallback": name, "task": tm.task, "error": str(exc)[:200]},
        )
        return None
    if hasattr(provider, "with_model"):
        provider = provider.with_model(model)
    return provider, name, model


def _settings():
    """Imported at call time, not module scope, so a test can set the fallback
    and have the very next call see it -- and so importing this module never
    requires the whole settings object to be constructible."""
    from app.core.config import settings
    return settings
