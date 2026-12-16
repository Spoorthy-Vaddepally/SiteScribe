"""Pydantic schemas for PlannedActivity CRUD."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


ActivityType = Literal["Meeting", "Call", "Demo", "Site Visit", "Prep", "Review"]


class PlannedActivityCreate(BaseModel):
    customer_id: int | None = Field(default=None, gt=0)
    report_id: int | None = Field(default=None, gt=0)
    title: str = Field(min_length=1, max_length=240)
    activity_type: ActivityType = "Meeting"
    activity_date: date
    activity_time: time | None = None
    notes: str = Field(default="", max_length=2000)
    is_completed: bool = False


class PlannedActivityUpdate(BaseModel):
    customer_id: int | None = Field(default=None, gt=0)
    report_id: int | None = Field(default=None, gt=0)
    title: str | None = Field(default=None, min_length=1, max_length=240)
    activity_type: ActivityType | None = None
    activity_date: date | None = None
    activity_time: time | None = None
    notes: str | None = Field(default=None, max_length=2000)
    is_completed: bool | None = None


class PlannedActivityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_id: int | None
    customer_name: str | None = None
    report_id: int | None
    report_title: str | None = None
    title: str
    activity_type: str
    activity_date: date
    activity_time: time | None
    notes: str
    is_completed: bool
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
