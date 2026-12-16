"""Shared API response and error envelopes."""

from __future__ import annotations

from typing import Any, Generic, TypeVar
from pydantic import BaseModel, Field

T = TypeVar("T")


class ApiMeta(BaseModel):
    total: int | None = None


class ApiResponse(BaseModel, Generic[T]):
    data: T
    meta: ApiMeta | None = None


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ApiErrorResponse(BaseModel):
    error: ErrorDetail
