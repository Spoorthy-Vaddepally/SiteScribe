"""Pydantic schemas for Task CRUD and status updates."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


TaskType = Literal["Follow-up", "Call", "Demo", "Appointment", "Deadline"]
TaskPriority = Literal["Urgent", "High", "Medium", "Low"]
TaskStatus = Literal["pending", "in_progress", "completed", "cancelled"]


class TaskCreate(BaseModel):
    customer_id: int | None = Field(default=None, gt=0)
    report_id: int | None = Field(default=None, gt=0)
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(default="", max_length=2000)
    task_type: TaskType = "Follow-up"
    priority: TaskPriority = "Medium"
    status: TaskStatus = "pending"
    due_at: datetime | None = None


class TaskUpdate(BaseModel):
    customer_id: int | None = Field(default=None, gt=0)
    report_id: int | None = Field(default=None, gt=0)
    title: str | None = Field(default=None, min_length=1, max_length=240)
    description: str | None = Field(default=None, max_length=2000)
    task_type: TaskType | None = None
    priority: TaskPriority | None = None
    status: TaskStatus | None = None
    due_at: datetime | None = None


class TaskStatusUpdate(BaseModel):
    status: TaskStatus


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_id: int | None
    customer_name: str | None = None
    report_id: int | None
    report_title: str | None = None
    title: str
    description: str
    task_type: str
    priority: str
    status: str
    due_at: datetime | None
    completed_at: datetime | None
    is_overdue: bool = False
    created_at: datetime
    updated_at: datetime
