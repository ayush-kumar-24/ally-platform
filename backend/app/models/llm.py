"""LLM operations tables: task->model routing and per-call telemetry.

`model_task_routing` is the DB-driven task->model map (same principle as
scoring_rules): which model serves which task is data, changed with an UPDATE, not
a deploy. `llm_call_log` is append-only per-call telemetry (model, tokens, latency,
estimated cost) so token-budget and cost questions can be answered from real data.
"""

from __future__ import annotations

import datetime

from sqlalchemy import Boolean, DateTime, Integer, Numeric, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class ModelTaskRouting(Base):
    """Which provider+model serves a given LLM task. One active row per task."""

    __tablename__ = "model_task_routing"

    task: Mapped[str] = mapped_column(String(50), primary_key=True)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    model_id: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    notes: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(True), server_default=text("now()")
    )


class LLMCallLog(Base):
    """One row per LLM call. Append-only observability -- writing it must never
    break the call it describes. founder/session are plain ids (no FK) so a log
    row never blocks on referential integrity or cleanup."""

    __tablename__ = "llm_call_log"

    call_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    model_id: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # ok | error
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    # Prompt caching: text stored on this call, and text served from the store.
    # NULL means not recorded (a provider that does not cache, or a row from
    # before caching); 0 means caching ran and stored or read nothing. Note that
    # input_tokens is the UNCACHED remainder, so prompt size is the sum of all
    # three, not input_tokens alone.
    cache_write_tokens: Mapped[int | None] = mapped_column(Integer)
    cache_read_tokens: Mapped[int | None] = mapped_column(Integer)
    # HOW MANY TIMES WE ACTUALLY SENT THIS PROMPT.
    #
    # One call can send it up to four times: the retry loop lives inside the
    # provider and the telemetry wrapper sits outside it, so this table recorded
    # one row -- and one call's tokens -- no matter how many attempts were made
    # and paid for. Spend reporting read that as the whole bill.
    #
    # `attempts` is every HTTP request. `wasted_attempts` is the subset the
    # vendor answered with a 200 and a body we could not use: billed, generated,
    # thrown away. A retry after a timeout, a 429 or a 5xx processed nothing and
    # is deliberately NOT counted, because it costs nothing.
    #
    # NULL on rows written before this existed -- not 0, which would claim we
    # measured one attempt rather than that we never looked.
    attempts: Mapped[int | None] = mapped_column(Integer)
    wasted_attempts: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    estimated_cost_usd: Mapped[float | None] = mapped_column(Numeric(12, 6))
    founder_id: Mapped[int | None] = mapped_column(Integer, index=True)
    session_id: Mapped[int | None] = mapped_column(Integer, index=True)
    # HOW LONG THE RECORDING WAS, for a transcription call.
    #
    # Speech-to-text is billed per MINUTE of audio, so this is the only thing
    # that makes such a call costable -- a transcription has no tokens, and a
    # row with 0 in and 0 out reads as a call that cost nothing. NULL on every
    # non-audio call, and on an audio call whose provider did not report a
    # duration. Never 0: see migration c5a92e71f408.
    audio_seconds: Mapped[float | None] = mapped_column(Numeric(10, 3))
    error: Mapped[str | None] = mapped_column(Text)
    # WHY A SUCCESSFUL CALL CAME TO NOTHING.
    #
    # `status` is about the CALL: did the vendor answer. This is about the
    # ANSWER: could we use it. A reply that arrives whole and then fails to
    # parse leaves status 'ok' with the full cost recorded, which is correct
    # -- we were billed -- but reads in the spend report as money well spent.
    # It is not: the caller fell back and the founder got the deterministic
    # path. This is how the Founder DNA cards came to read "Emotional
    # Intelligence: Farhan." with nobody noticing we had paid for a real
    # summary and dropped it.
    #
    # Set by telemetry.mark_unusable AFTER the row is written, because the
    # verdict arrives milliseconds later than the call it describes. NULL means
    # the reply was used, or nobody reported either way.
    unusable_reason: Mapped[str | None] = mapped_column(String(60), index=True)
    created_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(True), server_default=text("now()"), index=True
    )
