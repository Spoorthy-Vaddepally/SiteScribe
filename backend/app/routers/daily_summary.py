"""Daily summary data retrieval endpoint grounded in database records."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.common import ApiResponse
from app.schemas.daily_summary import DailySummaryOut
from app.services.daily_summary_service import build_daily_summary

router = APIRouter(prefix="/daily-summary", tags=["daily_summary"])


@router.get("", response_model=ApiResponse[DailySummaryOut])
def get_daily_summary(
    target_date: date | None = Query(default=None, description="YYYY-MM-DD (defaults to UTC today)"),
    db: Session = Depends(get_db),
) -> ApiResponse[DailySummaryOut]:
    return ApiResponse(data=build_daily_summary(db=db, target_date=target_date))
