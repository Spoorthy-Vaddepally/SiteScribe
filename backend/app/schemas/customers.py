"""Pydantic schemas for Customer CRUD and search."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


CustomerStatus = Literal["Active", "Prospect", "Churned"]


class CustomerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    company: str | None = Field(default=None, max_length=200)
    contact_name: str | None = Field(default=None, max_length=150)
    contact_role: str | None = Field(default=None, max_length=150)
    email: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=50)
    segment: str | None = Field(default=None, max_length=100)
    status: CustomerStatus = "Active"


class CustomerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    company: str | None = Field(default=None, max_length=200)
    contact_name: str | None = Field(default=None, max_length=150)
    contact_role: str | None = Field(default=None, max_length=150)
    email: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=50)
    segment: str | None = Field(default=None, max_length=100)
    status: CustomerStatus | None = None


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    company: str | None
    contact_name: str | None
    contact_role: str | None
    email: str | None
    phone: str | None
    segment: str | None
    status: str
    reports_count: int = 0
    open_tasks_count: int = 0
    created_at: datetime
    updated_at: datetime
