"""SQLAlchemy models -- all 56 logical tables of the existing schema.

- `schema.py`      -- 53 non-partitioned tables, generated from the live database
                      (sqlacodegen) then curated: rewired onto the app Base,
                      pgvector columns typed, the auth.users FK dropped (Supabase
                      owns that schema).
- `partitioned.py` -- messages / analytics_events / audit_logs, hand-modelled
                      because the generator skips partitioned parents.

Importing this package registers every table on `Base.metadata`, which is what
Alembic reads. The database is the source of truth: a model here must match its
table, or `alembic revision --autogenerate` will report drift. Regenerate rather
than hand-edit when the schema changes.

Class names follow sqlacodegen's convention (pluralised: `Founders`,
`Conversations`). `Founder` is aliased to `Founders` for existing call sites.
"""

from app.models import auth, llm, memory, partitioned, schema, suggestions, waitlist
from app.models.auth import RevokedTokenRow
from app.models.waitlist import WaitlistRegistration
from app.models.llm import LLMCallLog, ModelTaskRouting
from app.models.memory import FounderMemory, FounderMemoryEvent
from app.models.partitioned import AnalyticsEvent, AuditLog, Message
from app.models.schema import Founders
from app.models.suggestions import SuggestionFeedbackRow, SuggestionRow

# Not a founder-scoped table and not generated from the live schema: the
# launch gate's single row. Imported here for the same reason as everything
# above -- Alembic reads Base.metadata, and a table nothing imports is a
# table Alembic proposes to DROP.
from app.launch.service import LaunchStateRow  # noqa: F401

# Wrapped per-founder data keys for app/core/crypto (Day 2 crypto foundation).
# Registered here for the same reason: a table Alembic cannot see is a table it
# proposes to drop.
from app.core.crypto.models import FounderDataKeyRow  # noqa: F401

# Day 4 lifecycle: the stored-object deletion retry queue.
from app.lifecycle.models import ErasedIdentityRow, PendingObjectDeletionRow  # noqa: F401

# Existing code (api/deps.py, profile routes) refers to `Founder`.
Founder = Founders

# --- Tier-1 reasoning compatibility aliases + enums ---
# Singular names the diagnosis/reasoning engine imports, re-exported from the
# canonical schema.py tables (see models/diagnosis.py, reasoning.py, scoring.py).
from app.models.diagnosis import Answer, DiagnosisSession, FounderStage, Question
from app.models.enums import (
    ConfirmationStatus,
    QuestionPriority,
    QuestionType,
    ReportType,
    RoutingState,
    ScoreLabel,
    SessionState,
    SessionStatus,
    StageGroup,
)
from app.models.reasoning import (
    AgentInterpretation,
    DetectedRootCause,
    FounderReport,
    Industry,
    InternalIntelligenceReport,
    Intervention,
    Problem,
    ProblemStageMapping,
    RootCause,
    RootCauseWeight,
    StageAssessment,
    StageDiagnosisLogic,
)
from app.models.scoring import ScoringRule

__all__ = [
    "schema",
    "partitioned",
    "Founder",
    "Founders",
    "Message",
    "AnalyticsEvent",
    "AuditLog",
    "FounderMemory",
    "FounderMemoryEvent",
    "WaitlistRegistration",
    # reasoning compat
    "Answer",
    "DiagnosisSession",
    "FounderStage",
    "Question",
    "AgentInterpretation",
    "DetectedRootCause",
    "FounderReport",
    "Industry",
    "InternalIntelligenceReport",
    "Intervention",
    "Problem",
    "ProblemStageMapping",
    "RootCause",
    "RootCauseWeight",
    "StageAssessment",
    "StageDiagnosisLogic",
    "ScoringRule",
    # enums
    "ConfirmationStatus",
    "QuestionPriority",
    "QuestionType",
    "ReportType",
    "RoutingState",
    "ScoreLabel",
    "SessionState",
    "SessionStatus",
    "StageGroup",
]
