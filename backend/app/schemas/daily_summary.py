"""Pydantic schemas for grounded End-of-Day Summary separating Confirmed Facts from Recommendations."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from pydantic import BaseModel, Field


class DailyInteractionItem(BaseModel):
    id: int
    report_id: int
    report_title: str
    customer_id: int
    customer_name: str
    channel: str
    summary: str
    original_transcript: str
    occurred_at: datetime


class DailyCustomerVisitedItem(BaseModel):
    customer_id: int
    customer_name: str
    touchpoint_channels: list[str] = Field(default_factory=list)
    interaction_count: int = 0


class DailyReportSummaryItem(BaseModel):
    id: int
    customer_id: int
    customer_name: str
    title: str
    category: str
    status: str
    change_type: str
    updated_at: datetime


class FactSignalItem(BaseModel):
    customer_name: str
    report_title: str
    text: str
    source: str


class DailyOpportunityItem(BaseModel):
    report_id: int
    customer_name: str
    title: str
    category: str
    status: str
    summary: str
    structured_data: dict[str, Any] = Field(default_factory=dict)


class DailyTaskItem(BaseModel):
    id: int
    title: str
    customer_id: int | None = None
    customer_name: str | None = None
    report_id: int | None = None
    priority: str
    task_type: str
    status: str
    due_at: datetime | None = None
    completed_at: datetime | None = None
    is_overdue: bool = False


class DailyPriorityItem(BaseModel):
    rank: int
    source_type: str
    source_id: int
    title: str
    customer_name: str | None = None
    priority: str
    due_label: str
    reason: str


class ConfirmedFactsOut(BaseModel):
    total_customer_interactions: int
    interactions: list[DailyInteractionItem] = Field(default_factory=list)
    customers_visited: list[DailyCustomerVisitedItem] = Field(default_factory=list)
    reports_created: list[DailyReportSummaryItem] = Field(default_factory=list)
    reports_updated: list[DailyReportSummaryItem] = Field(default_factory=list)
    customer_requirements: list[FactSignalItem] = Field(default_factory=list)
    objections: list[FactSignalItem] = Field(default_factory=list)
    competitor_mentions: list[FactSignalItem] = Field(default_factory=list)
    buying_signals: list[FactSignalItem] = Field(default_factory=list)
    opportunities_identified: list[DailyOpportunityItem] = Field(default_factory=list)
    commitments: list[FactSignalItem] = Field(default_factory=list)
    tasks_completed: list[DailyTaskItem] = Field(default_factory=list)
    tasks_pending: list[DailyTaskItem] = Field(default_factory=list)
    overdue_tasks: list[DailyTaskItem] = Field(default_factory=list)


class RecommendationsOut(BaseModel):
    tomorrows_priorities: list[DailyPriorityItem] = Field(default_factory=list)
    summary_text: str
    spoken_summary: str
    disclaimer: str = (
        "Recommendations are prioritized from open tasks and tomorrow's calendar, separate from confirmed database facts."
    )


class DailySummaryOut(BaseModel):
    date: date
    metrics: dict[str, int]
    planned_activities_today: list[dict[str, Any]] = Field(default_factory=list)
    confirmed_facts: ConfirmedFactsOut
    recommendations: RecommendationsOut
