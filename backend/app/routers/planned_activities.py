"""Planned activities CRUD endpoints."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import Customer, PlannedActivity, Report, utcnow
from app.schemas.common import ApiMeta, ApiResponse
from app.schemas.planned_activities import (
    PlannedActivityCreate,
    PlannedActivityOut,
    PlannedActivityUpdate,
)

router = APIRouter(prefix="/planned-activities", tags=["planned_activities"])


def _to_activity_out(item: PlannedActivity) -> PlannedActivityOut:
    return PlannedActivityOut(
        id=item.id,
        customer_id=item.customer_id,
        customer_name=item.customer.name if item.customer else None,
        report_id=item.report_id,
        report_title=item.report.title if item.report else None,
        title=item.title,
        activity_type=item.activity_type,
        activity_date=item.activity_date,
        activity_time=item.activity_time,
        notes=item.notes,
        is_completed=item.is_completed,
        completed_at=item.completed_at,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _validate_links(db: Session, customer_id: int | None, report_id: int | None) -> None:
    if customer_id is not None and db.get(Customer, customer_id) is None:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    if report_id is not None and db.get(Report, report_id) is None:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")


@router.get("", response_model=ApiResponse[list[PlannedActivityOut]])
def list_planned_activities(
    activity_date: date | None = Query(default=None),
    is_completed: bool | None = Query(default=None),
    customer_id: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ApiResponse[list[PlannedActivityOut]]:
    stmt = select(PlannedActivity).options(
        joinedload(PlannedActivity.customer), joinedload(PlannedActivity.report)
    )
    if activity_date is not None:
        stmt = stmt.where(PlannedActivity.activity_date == activity_date)
    if is_completed is not None:
        stmt = stmt.where(PlannedActivity.is_completed == is_completed)
    if customer_id is not None:
        stmt = stmt.where(PlannedActivity.customer_id == customer_id)

    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = (
        db.execute(
            stmt.order_by(
                PlannedActivity.activity_date.asc(),
                PlannedActivity.activity_time.asc().nullslast(),
                PlannedActivity.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return ApiResponse(data=[_to_activity_out(a) for a in rows], meta=ApiMeta(total=int(total)))


@router.post("", response_model=ApiResponse[PlannedActivityOut], status_code=status.HTTP_201_CREATED)
def create_planned_activity(
    payload: PlannedActivityCreate,
    db: Session = Depends(get_db),
) -> ApiResponse[PlannedActivityOut]:
    _validate_links(db, payload.customer_id, payload.report_id)
    now = utcnow()
    activity = PlannedActivity(
        customer_id=payload.customer_id,
        report_id=payload.report_id,
        title=payload.title.strip(),
        activity_type=payload.activity_type,
        activity_date=payload.activity_date,
        activity_time=payload.activity_time,
        notes=payload.notes.strip(),
        is_completed=payload.is_completed,
        completed_at=now if payload.is_completed else None,
    )
    db.add(activity)
    db.commit()
    loaded = db.execute(
        select(PlannedActivity)
        .options(joinedload(PlannedActivity.customer), joinedload(PlannedActivity.report))
        .where(PlannedActivity.id == activity.id)
    ).scalar_one()
    return ApiResponse(data=_to_activity_out(loaded))


@router.get("/{activity_id}", response_model=ApiResponse[PlannedActivityOut])
def get_planned_activity(
    activity_id: int,
    db: Session = Depends(get_db),
) -> ApiResponse[PlannedActivityOut]:
    activity = db.execute(
        select(PlannedActivity)
        .options(joinedload(PlannedActivity.customer), joinedload(PlannedActivity.report))
        .where(PlannedActivity.id == activity_id)
    ).scalar_one_or_none()
    if activity is None:
        raise HTTPException(status_code=404, detail=f"PlannedActivity {activity_id} not found")
    return ApiResponse(data=_to_activity_out(activity))


@router.patch("/{activity_id}", response_model=ApiResponse[PlannedActivityOut])
def update_planned_activity(
    activity_id: int,
    payload: PlannedActivityUpdate,
    db: Session = Depends(get_db),
) -> ApiResponse[PlannedActivityOut]:
    activity = db.get(PlannedActivity, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail=f"PlannedActivity {activity_id} not found")

    updates = payload.model_dump(exclude_unset=True)
    _validate_links(
        db,
        updates.get("customer_id", activity.customer_id),
        updates.get("report_id", activity.report_id),
    )

    for field, value in updates.items():
        if isinstance(value, str):
            value = value.strip()
        setattr(activity, field, value)

    if "is_completed" in updates:
        activity.completed_at = utcnow() if activity.is_completed else None
    activity.updated_at = utcnow()

    db.commit()
    loaded = db.execute(
        select(PlannedActivity)
        .options(joinedload(PlannedActivity.customer), joinedload(PlannedActivity.report))
        .where(PlannedActivity.id == activity_id)
    ).scalar_one()
    return ApiResponse(data=_to_activity_out(loaded))


@router.delete("/{activity_id}", response_model=ApiResponse[dict])
def delete_planned_activity(activity_id: int, db: Session = Depends(get_db)) -> ApiResponse[dict]:
    activity = db.get(PlannedActivity, activity_id)
    if activity is None:
        raise HTTPException(status_code=404, detail=f"PlannedActivity {activity_id} not found")
    db.delete(activity)
    db.commit()
    return ApiResponse(data={"deleted": True, "id": activity_id})
