"""Health endpoint verifying SQLAlchemy + SQLite connectivity."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.schemas.common import ApiResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=ApiResponse[dict])
def health_check(db: Session = Depends(get_db)) -> ApiResponse[dict]:
    settings = get_settings()
    db.execute(text("SELECT 1")).scalar_one()
    return ApiResponse(
        data={
            "status": "ok",
            "app_name": settings.app_name,
            "database": "sqlite",
        }
    )
