"""Pydantic schemas for ConversationSession persistence and AI utterance intake."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.ai import ClarificationPrompt, ReportActionResult, UtteranceExtraction


class ConversationSessionCreate(BaseModel):
    title: str = Field(default="Sales Assistant Session", min_length=1, max_length=200)
    active_customer_id: int | None = Field(default=None, gt=0)
    active_report_id: int | None = Field(default=None, gt=0)
    transcript_history: list[dict[str, Any]] = Field(default_factory=list)


class ConversationSessionUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    active_customer_id: int | None = Field(default=None, gt=0)
    active_report_id: int | None = Field(default=None, gt=0)
    transcript_history: list[dict[str, Any]] | None = None
    status: Literal["active", "archived"] | None = None


class UtteranceCreate(BaseModel):
    transcript: str = Field(min_length=1, max_length=12000)
    source: Literal["voice", "text"] = "voice"
    occurred_at: datetime | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)
    selected_option_id: str | None = None


class ConversationSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    active_customer_id: int | None
    active_report_id: int | None
    transcript_history: list[dict[str, Any]]
    pending_clarification: dict[str, Any] | None = None
    status: str
    created_at: datetime
    updated_at: datetime


class UtteranceResponseOut(BaseModel):
    status: Literal["completed", "needs_clarification", "cancelled"]
    session: ConversationSessionOut
    user_message: dict[str, Any]
    assistant_message: dict[str, Any]
    extraction: UtteranceExtraction
    clarification: ClarificationPrompt | None = None
    action_result: ReportActionResult
