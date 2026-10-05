"""Chat API request models (Pydantic v2). Boundary types only -- the router maps
these to the internal dataclass DTOs; internal DTOs never touch the wire."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class MessageRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000, description="The founder's message.")
    conversation_id: str | None = Field(default=None, max_length=128)
    session_id: int | None = None
    language: str = Field(default="en", max_length=16)
    response_category: str = Field(default="general_chat", max_length=64)
    request_id: str | None = Field(default=None, max_length=128)
    remember: bool = Field(
        default=True,
        description="False = don't remember this message: it stays in this "
                    "conversation but is never used to build founder memory.")


class StreamRequest(MessageRequest):
    max_chunk_size: int = Field(default=120, ge=1, le=2000)
    timeout_seconds: float | None = Field(default=None, gt=0)


class CreateConversationRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class RenameConversationRequest(BaseModel):
    """A new title, from the founder rather than from the first 60 characters
    they happened to type. Required and non-empty -- renaming to nothing would
    leave a row that is clickable but unidentifiable, which is the bug the
    "Untitled conversation" fallback already exists to paper over."""

    title: str = Field(min_length=1, max_length=200)


class ConversationMemoryRequest(BaseModel):
    """Conversation-level "don't remember this": False stops every current and
    future message in the conversation from being used to build founder memory."""

    remember: bool


class FeedbackRequest(BaseModel):
    feedback: Literal["accepted", "dismissed", "ignored"]
    note: str | None = Field(default=None, max_length=1000)


class AttachmentLinkRequest(BaseModel):
    """Which message an already-uploaded attachment was sent with. The upload
    precedes the message (file picked, then typed), so this association can
    only be made after the send returns."""
    message_id: str = Field(min_length=1, max_length=64)
