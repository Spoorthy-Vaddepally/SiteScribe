"""Pydantic schemas for structured LLM extraction and AI report management responses."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


SupportedIntent = Literal[
    "customer_update",
    "create_report",
    "retrieve_information",
    "create_task",
    "complete_task",
    "schedule_activity",
    "reschedule_activity",
    "general_question",
    "end_of_day_summary",
    "delete_report",
    "clear_workspace",
]

ReportCategoryLiteral = Literal[
    "Customer Report",
    "Pricing Discussion",
    "Opportunity Update",
    "Objection Log",
    "Visit Summary",
    "Competitor Intel",
    "Support Escalation",
]


class UtteranceExtraction(BaseModel):
    intent: SupportedIntent
    customer_name: str | None = None
    company_name: str | None = None
    report_category: ReportCategoryLiteral | None = None
    interaction_summary: str = ""
    customer_requirements: list[str] = Field(default_factory=list)
    objections: list[str] = Field(default_factory=list)
    competitor_mentions: list[str] = Field(default_factory=list)
    buying_signals: list[str] = Field(default_factory=list)
    commitments: list[str] = Field(default_factory=list)
    follow_up_actions: list[str] = Field(default_factory=list)
    deadlines: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)


class ClarificationOption(BaseModel):
    option_id: str
    label: str
    subtitle: str = ""
    kind: Literal[
        "select_customer",
        "create_customer",
        "select_report",
        "create_report",
        "select_task",
        "select_activity",
        "provide_details",
    ]
    payload: dict[str, Any] = Field(default_factory=dict)


class ClarificationPrompt(BaseModel):
    clarification_id: str
    reason: Literal[
        "ambiguous_customer",
        "unknown_customer",
        "ambiguous_report",
        "ambiguous_task",
        "ambiguous_activity",
        "missing_information",
    ]
    question: str
    missing_fields: list[str] = Field(default_factory=list)
    options: list[ClarificationOption] = Field(default_factory=list)


class ReportActionResult(BaseModel):
    action: Literal[
        "created_report",
        "updated_report",
        "created_task",
        "completed_task",
        "updated_deadline",
        "scheduled_activity",
        "rescheduled_activity",
        "retrieved",
        "summary",
        "deleted_report",
        "cleared_workspace",
        "none",
    ]
    report_id: int | None = None
    report_title: str | None = None
    interaction_id: int | None = None
    customer_id: int | None = None
    customer_name: str | None = None
    task_id: int | None = None
    activity_id: int | None = None
    details: dict[str, Any] = Field(default_factory=dict)
