"""Pydantic schemas for Report and Interaction CRUD."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


ReportStatus = Literal["Open", "In Progress", "Resolved"]
ReportCategory = Literal[
    "Customer Report",
    "Pricing Discussion",
    "Opportunity Update",
    "Objection Log",
    "Visit Summary",
    "Competitor Intel",
    "Support Escalation",
]
InteractionChannel = Literal["Voice Note", "Call", "Meeting", "Email"]


class InteractionCreate(BaseModel):
    session_id: str | None = None
    channel: InteractionChannel = "Voice Note"
    summary: str = Field(default="", max_length=1000)
    original_transcript: str = Field(min_length=1, max_length=8000)
    structured_data: dict[str, Any] = Field(default_factory=dict)
    report_change: str = Field(default="", max_length=1000)
    occurred_at: datetime | None = None
    updated_report_summary: str | None = None
    merge_structured_data: bool = True


class InteractionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    report_id: int
    session_id: str | None
    channel: str
    summary: str
    original_transcript: str
    structured_data: dict[str, Any]
    report_change: str
    occurred_at: datetime
    created_at: datetime


class ReportCreate(BaseModel):
    customer_id: int = Field(gt=0)
    title: str = Field(min_length=1, max_length=240)
    category: ReportCategory = "Customer Report"
    status: ReportStatus = "Open"
    summary: str = Field(default="", max_length=5000)
    structured_data: dict[str, Any] = Field(default_factory=dict)


class ReportUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=240)
    category: ReportCategory | None = None
    status: ReportStatus | None = None
    summary: str | None = Field(default=None, max_length=5000)
    structured_data: dict[str, Any] | None = None


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_id: int
    customer_name: str
    contact_name: str | None = None
    contact_role: str | None = None
    title: str
    category: str
    status: str
    summary: str
    structured_data: dict[str, Any]
    last_interaction_at: datetime | None
    interactions_count: int = 0
    created_at: datetime
    updated_at: datetime


class ReportDetailOut(ReportOut):
    interactions: list[InteractionOut] = Field(default_factory=list)


class ConversationMessageOut(BaseModel):
    id: str
    role: str
    source: str
    text: str
    timestamp: str
    customer_id: int | None = None
    report_id: int | None = None
    interaction_id: int | None = None


class ReportConversationOut(BaseModel):
    session_id: str
    title: str
    started_at: datetime
    updated_at: datetime
    message_count: int
    messages: list[ConversationMessageOut] = Field(default_factory=list)
