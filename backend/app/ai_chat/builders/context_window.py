"""ContextWindowBuilder (Phase 6, Milestone 2, Part 1).

Assembles the ConversationContextWindow for one chat turn -- purely by COMPOSING
existing systems, with no business-logic duplication:

  * conversation history + deterministic trimming + important-message preservation
    is delegated to the frozen M1 ConversationService.build_context (reused, not
    reimplemented);
  * founder memory (M6), retrieval (M3) and graph expansion (M4) are read through
    their public interfaces and injected fail-closed (a failing source is skipped
    and flagged, never fabricated);
  * recent history is folded into the founder-message text so the grounded prompt
    (which has no dedicated history slot) still sees the conversation -- pure
    composition, no change to the frozen prompt layer.

Deterministic: no token counting, no summarization LLM, stable formatting/ordering.
"""

from __future__ import annotations

from app.ai_chat.attachments.extraction import extract_docx_text, extract_pdf_text
from app.ai_chat.attachments.media import build_media, is_viewable
from app.ai_chat.attachments.schemas import AttachmentType, SupportedMimeType
from app.ai_chat.schemas.chat import ConversationContextWindow, GroundingRequest
from app.ai_chat.schemas.conversation import Conversation, ConversationContext, MessageRole
from app.ai_chat.memory_gate import is_ai_context_memory
from app.api.v1.ally.memory.schemas import MemorySearchRequest
from app.api.v1.ally.prompts.grounding.flatteners import attachments_block, tasks_block
from app.core.logger import logger
from app.planning.models import PlanStatus, ProgressStatus

_SPEAKER = {MessageRole.USER: "Founder", MessageRole.ASSISTANT: "Ally", MessageRole.SYSTEM: "System"}

# Attachment types whose bytes are decoded as plain UTF-8 text and read into the
# prompt as-is. PDF/DOCX go through dedicated extraction (extraction.py) instead --
# see _extract_text. Images are the only type nothing decodes yet (named-only).
_TEXT_READABLE = frozenset({AttachmentType.TEXT, AttachmentType.SPREADSHEET})
_EXTRACTABLE_MIME = {
    SupportedMimeType.PDF: extract_pdf_text,
    SupportedMimeType.DOCX: extract_docx_text,
}


_DEFAULT_ATTACHMENT_BYTE_BUDGET = 5_000_000  # total bytes READ+extracted per turn

# How many files per turn may be sent as pictures for the model to look at.
#
# ZERO, because nothing downstream can carry an image. LLMMessage.content is a
# plain `str` (services/llm/base.py) -- the provider interface has no multimodal
# content block at all -- so a media block built here is assembled, described,
# and then dropped on the floor.
#
# That was worse than doing nothing. With a media block present, the attachment
# flattener takes its second branch and tells the model the file is "attached to
# this message for you to look at ... Read it yourself and answer from what you
# actually see". The model believed it, and founders got replies that claimed to
# have read an image and then could not quote a word of it. Reproduced on
# 2026-09-05 with a PNG containing two plain numbers: uploaded 201, and Ally
# answered "I can read the image you attached, but in this chat I don't have
# access to the actual text inside it". That is the question bank's "I uploaded
# a file and Ally says it can't see it".
#
# At zero the flattener falls to its third branch instead -- "uploaded, but its
# contents cannot be read yet; you only know it exists" -- which is true, and
# lets Ally say so plainly rather than pretending.
#
# The media builder itself is deliberately left in place: it is correct, it is
# tested, and it becomes useful the moment LLMMessage can carry content blocks.
# Raise this to 2 in the same change that makes the transport multimodal, not
# before. The old value and its reasoning: two images per turn, ~1,500 tokens
# each against a dozen for a named-only file, which is a fifth of a founder's
# daily chat allowance -- enough for "here is the error and here is my config"
# without a single turn quietly costing a whole day.
_DEFAULT_MEDIA_LIMIT = 0


class ContextWindowConfig:
    def __init__(self, *, max_history_messages: int = 20, memory_limit: int = 5,
                 attachment_limit: int = 5,
                 attachment_byte_budget: int = _DEFAULT_ATTACHMENT_BYTE_BUDGET,
                 media_limit: int = _DEFAULT_MEDIA_LIMIT,
                 task_limit: int = 10):
        self.max_history_messages = max_history_messages
        self.memory_limit = memory_limit
        # attachment_limit bounds how many files are even considered; byte_budget
        # additionally bounds how many of THOSE get their content read/extracted --
        # 5 files under the count cap could still be 5x25 MiB (the per-file upload
        # cap) of extraction work, so the count cap alone doesn't bound cost. Once
        # the running total exceeds the budget, remaining files fall back to
        # name-only (same as an unreadable format), never fail the turn.
        self.attachment_limit = attachment_limit
        self.attachment_byte_budget = attachment_byte_budget
        # 0 disables vision entirely, returning the naming-only behaviour that
        # predates it -- the switch to reach for if image cost ever needs to be
        # turned off in a hurry, without a deploy that removes the feature.
        self.media_limit = media_limit
        # Not-done tasks only (see _safe_tasks) -- a founder with months of
        # completed history shouldn't push their live plan out of the prompt.
        self.task_limit = task_limit


class ContextWindowBuilder:
    def __init__(
        self,
        *,
        conversation_service,
        memory,
        retrieval,
        knowledge_graph,
        attachments=None,
        planning=None,
        founder_profile=None,
        config: ContextWindowConfig | None = None,
    ):
        self.conversation_service = conversation_service
        self.memory = memory
        self.retrieval = retrieval
        self.knowledge_graph = knowledge_graph
        self.attachments = attachments
        self.planning = planning
        # Callable(founder_id) -> str. A callable rather than a service object
        # because there is nothing to configure: the caller already has the db
        # session and decides how to load the founder.
        self.founder_profile = founder_profile
        self.config = config or ContextWindowConfig()

    def build(
        self,
        *,
        ally_context,
        conversation: Conversation,
        current_message: str,
        language: str = "en",
        response_category: str = "general_chat",
        knowledge_enabled: bool = True,
    ) -> ConversationContextWindow:
        """`knowledge_enabled` False means this founder's plan does not include
        discussing the knowledge base with Ally (Feature.KNOWLEDGE_CHAT, Rs 999).
        The turn still runs -- their own memory, attachments and plan all stay --
        it is only the retrieved reference material and the graph expansion that
        are withheld. Defaults True so a caller that has not been taught about
        plans behaves exactly as before rather than silently degrading Ally.
        """
        # 1-4. History + trimming + important preservation (reuse frozen M1).
        conv_ctx = self.conversation_service.build_context(
            conversation.conversation_id, max_messages=self.config.max_history_messages
        )

        # 5. Inject founder memory (M6) -- fail closed.
        memory_items, memory_ok = self._safe_memory(conversation.founder_id)

        # 6. Inject retrieval (M3), queried by the current message -- fail closed.
        # 7. Inject graph expansion (M4) -- fail closed.
        # Both are the knowledge base, so both answer to the same entitlement:
        # withholding the retrieved passages while still expanding the graph over
        # them would leak the same material by a different route.
        if knowledge_enabled:
            retrieval, retrieval_ok = self._safe_retrieval(ally_context, current_message)
            graph, graph_ok = self._safe_graph(ally_context)
        else:
            # Not an injection failure -- there was nothing to inject. The *_ok
            # flags feed telemetry, and reporting these as failures would make a
            # plan boundary look like a broken retrieval pipeline.
            retrieval, retrieval_ok = None, False
            graph, graph_ok = None, False

        # 7b. Inject uploaded-file context (Milestone 4) -- fail closed. Text-
        # readable files are decoded and inlined; images and scanned PDFs, which
        # have no text to decode, come back as media for the model to look at;
        # anything neither readable nor viewable is still named only.
        attachments_text, attachments_ok, media = self._safe_attachments(
            conversation.conversation_id, founder_id=conversation.founder_id)

        # 7c. Inject the founder's active plan/tasks (Plan Your Day) -- fail
        # closed. Not-done tasks only, so Ally can reference them mid-conversation
        # ("you had 'finish the pitch deck' on your plan") without the prompt
        # accumulating months of completed history.
        tasks_text, tasks_ok = self._safe_tasks(conversation.founder_id)

        # 7d. Inject what onboarding established about this founder -- fail
        # closed. Without it Ally has the diagnosis but not the person: it told
        # a founder mid-conversation that it had no problem statement, target
        # customer or product details, all of which onboarding had captured.
        profile_text, profile_ok = self._safe_profile(conversation.founder_id)

        # 8. Include the current message, folding recent history into the text.
        founder_message = self._compose_message(conv_ctx, current_message)

        return ConversationContextWindow(
            request=GroundingRequest(
                message=founder_message, language=language, response_category=response_category
            ),
            ally_context=ally_context,
            memory_items=memory_items,
            retrieval=retrieval,
            graph=graph,
            conversation_context=conv_ctx,
            current_message=current_message,
            memory_injected=memory_ok,
            retrieval_injected=retrieval_ok,
            graph_injected=graph_ok,
            attachments_injected=attachments_ok,
            attachments_text=attachments_text,
            tasks_injected=tasks_ok,
            tasks_text=tasks_text,
            profile_injected=profile_ok,
            profile_text=profile_text,
            media=media,
        )

    # --- fail-closed source injection ------------------------------------

    def _safe_profile(self, founder_id: int) -> tuple[str, bool]:
        """Who this founder is, from onboarding. Never raises.

        Degrades to "" like every other source here: a missing profile costs
        Ally context, and must never cost the founder their turn.
        """
        if self.founder_profile is None:
            return "", False
        try:
            return (self.founder_profile(founder_id) or ""), True
        except Exception as exc:  # noqa: BLE001 -- degrade, never fail the turn
            logger.warning("ai_chat: founder profile injection failed; continuing",
                           extra={"stage": "inject_profile", "error_type": type(exc).__name__})
            return "", False

    def _safe_memory(self, founder_id: int):
        # Only memory the AI may see (memory_gate.is_ai_context_memory): never
        # the raw WORKING/SESSION rows the old chat path wrote. Those carried the
        # founder's words from OTHER conversations, which is exactly what RC-8
        # forbids. The limit applies after the filter.
        try:
            result = self.memory.search(MemorySearchRequest(founder_id=founder_id))
            items = tuple(i for i in result.items if is_ai_context_memory(i))
            return items[: self.config.memory_limit], True
        except Exception as exc:  # noqa: BLE001 -- degrade, never fail the turn
            # Class name only: str(exc) of a database error can carry query
            # parameters, which here would be founder memory content.
            logger.warning("ai_chat: memory injection failed; continuing",
                           extra={"stage": "inject_memory", "error_type": type(exc).__name__})
            return (), False

    def _safe_retrieval(self, ally_context, query: str):
        try:
            return self.retrieval.retrieve(ally_context, query), True
        except Exception as exc:  # noqa: BLE001
            logger.warning("ai_chat: retrieval injection failed; continuing",
                           extra={"stage": "inject_retrieval", "error_type": type(exc).__name__})
            return None, False

    def _safe_graph(self, ally_context):
        try:
            return self.knowledge_graph.expand_for_context(ally_context), True
        except Exception as exc:  # noqa: BLE001
            logger.warning("ai_chat: graph injection failed; continuing",
                           extra={"stage": "inject_graph", "error_type": type(exc).__name__})
            return None, False

    def _safe_attachments(self, conversation_id: str, *,
                          founder_id: int | None = None) -> tuple[str, bool, tuple]:
        if self.attachments is None:
            return "", False, ()
        # Per-turn memo. Deciding whether a PDF needs vision means asking
        # whether text extraction finds anything, and the text block then wants
        # that same text -- without this, a 200-page PDF is parsed twice and its
        # bytes fetched three times on every single turn it stays attached.
        # Scoped to one call, so nothing is cached across turns and a replaced
        # file is never read from a stale entry.
        self._text_memo: dict = {}
        self._content_memo: dict = {}
        # Whose bytes may be read (and decrypted) this turn: the conversation's
        # owner, already verified by ChatExecutionService._resolve_conversation.
        self._content_owner = founder_id
        try:
            items = self.attachments.list_attachments(conversation_id)
            recent = items[-self.config.attachment_limit:]
            entries = []
            media: list = []
            spent = 0
            # Newest first for the media pass: when more files qualify than
            # there are slots, the one the founder just uploaded is the one they
            # are asking about. The text block keeps upload order, which is the
            # order the conversation refers to them in.
            viewable = self._pick_media(reversed(recent))
            for a in recent:
                within_budget = spent < self.config.attachment_byte_budget
                block = viewable.get(a.attachment_id)
                if block is not None:
                    media.append(block)
                entries.append(self._read_entry(a, extract=within_budget, media=block))
                spent += a.metadata.size_bytes
            return attachments_block(tuple(entries)), True, tuple(media)
        except Exception as exc:  # noqa: BLE001 -- degrade, never fail the turn
            logger.warning("ai_chat: attachment injection failed; continuing",
                           extra={"stage": "inject_attachments", "error_type": type(exc).__name__})
            return "", False, ()

    def _pick_media(self, attachments) -> dict:
        """Build media for the files text cannot reach, newest first, up to the
        per-turn limit.

        Text wins wherever it exists. A PDF with a real text layer costs a few
        hundred tokens read as text and several thousand looked at as pictures
        of itself, for the same words -- so vision is the fallback for a scan,
        not the default for a document. Whether text exists is settled by
        actually trying to extract it, because nothing in a file's name or mime
        type distinguishes a born-digital PDF from a scan.
        """
        picked: dict = {}
        if self.config.media_limit <= 0:
            return picked
        for a in attachments:
            if len(picked) >= self.config.media_limit:
                break
            meta = a.metadata
            if not is_viewable(meta.mime_type):
                continue
            if self._extract_text(a):
                continue                      # readable as text; far cheaper
            content = self._safe_content(a)
            if content is None:
                continue
            block = build_media(content, meta.mime_type, meta.filename)
            if block is not None:
                picked[a.attachment_id] = block
        return picked

    def _safe_content(self, attachment) -> bytes | None:
        memo = getattr(self, "_content_memo", None)
        if memo is not None and attachment.attachment_id in memo:
            return memo[attachment.attachment_id]
        try:
            owner = getattr(self, "_content_owner", None)
            content = (self.attachments.get_content(attachment.attachment_id, founder_id=owner)
                       if owner is not None
                       else self.attachments.get_content(attachment.attachment_id))
            if memo is not None:
                memo[attachment.attachment_id] = content
            return content
        except Exception as exc:  # noqa: BLE001 -- one bad file must not sink the turn
            logger.warning("ai_chat: attachment content read failed",
                           extra={"stage": "read_attachment_content",
                                  "attachment_id": attachment.attachment_id, "error_type": type(exc).__name__})
            return None

    def _safe_tasks(self, founder_id: int) -> tuple[str, bool]:
        if self.planning is None:
            return "", False
        try:
            entries = []
            for plan in self.planning.list_plans(founder_id):
                if plan.status != PlanStatus.ACTIVE:
                    continue
                detail = self.planning.get_plan_detail(founder_id, plan.plan_id)
                for gwt in detail.goals:
                    for task in gwt.tasks:
                        if task.status == ProgressStatus.DONE:
                            continue
                        entries.append((task.title, task.status.value, task.priority.value, task.due_date))
                        if len(entries) >= self.config.task_limit:
                            break
                    if len(entries) >= self.config.task_limit:
                        break
                if len(entries) >= self.config.task_limit:
                    break
            return tasks_block(tuple(entries)), True
        except Exception as exc:  # noqa: BLE001 -- degrade, never fail the turn
            logger.warning("ai_chat: planning task injection failed; continuing",
                           extra={"stage": "inject_tasks", "error_type": type(exc).__name__})
            return "", False

    def _read_entry(self, attachment, *, extract: bool, media=None):
        meta = attachment.metadata
        text = self._extract_text(attachment) if extract else None
        return meta.filename, meta.attachment_type.value, meta.size_bytes, text, media

    def _extract_text(self, attachment) -> str | None:
        """Best-effort text for one attachment. Isolated per-attachment: a failure
        here (bad decode, corrupted PDF) returns None -- the caller lists the file
        by name only -- rather than dropping the whole attachments block."""
        meta = attachment.metadata
        extractor = _EXTRACTABLE_MIME.get(getattr(meta, "mime_type", None))
        is_text_readable = meta.attachment_type in _TEXT_READABLE
        if extractor is None and not is_text_readable:
            return None
        memo = getattr(self, "_text_memo", None)
        if memo is not None and attachment.attachment_id in memo:
            return memo[attachment.attachment_id]
        try:
            content = self._safe_content(attachment)
            if content is None:
                return None
            text = extractor(content) if extractor is not None \
                else content.decode("utf-8", errors="replace")
            if memo is not None:
                memo[attachment.attachment_id] = text
            return text
        except Exception as exc:  # noqa: BLE001 -- one bad file must not sink the turn
            logger.warning("ai_chat: attachment text extraction failed; naming only",
                            extra={"stage": "extract_attachment_text",
                                   "attachment_id": attachment.attachment_id, "error_type": type(exc).__name__})
            return None

    # --- message composition ---------------------------------------------

    @staticmethod
    def _compose_message(conv_ctx: ConversationContext, current_message: str) -> str:
        """Fold the trimmed earlier turns into a transcript, then the current
        message. The current turn is the highest-sequence message (just appended),
        so everything before it is 'earlier'. First message -> just the message."""
        messages = conv_ctx.recent_messages
        earlier = messages[:-1] if messages else ()
        if not earlier:
            return current_message
        transcript = "\n".join(f"{_SPEAKER.get(m.role, 'User')}: {m.content}" for m in earlier)
        return (
            f"Earlier in this conversation:\n{transcript}\n\n"
            f"Founder's current message:\n{current_message}"
        )
