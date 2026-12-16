"""Tasks CRUD and status update endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import Customer, Report, Task, utcnow
from app.schemas.common import ApiMeta, ApiResponse
from app.schemas.tasks import TaskCreate, TaskOut, TaskStatusUpdate, TaskUpdate

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _is_overdue(task: Task) -> bool:
    if task.status in ("completed", "cancelled") or task.due_at is None:
        return False
    due = task.due_at if task.due_at.tzinfo else task.due_at.replace(tzinfo=timezone.utc)
    return due < datetime.now(timezone.utc)


def _to_task_out(task: Task) -> TaskOut:
    return TaskOut(
        id=task.id,
        customer_id=task.customer_id,
        customer_name=task.customer.name if task.customer else None,
        report_id=task.report_id,
        report_title=task.report.title if task.report else None,
        title=task.title,
        description=task.description,
        task_type=task.task_type,
        priority=task.priority,
        status=task.status,
        due_at=task.due_at,
        completed_at=task.completed_at,
        is_overdue=_is_overdue(task),
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def _validate_links(db: Session, customer_id: int | None, report_id: int | None) -> None:
    if customer_id is not None and db.get(Customer, customer_id) is None:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    if report_id is not None:
        rep = db.get(Report, report_id)
        if rep is None:
            raise HTTPException(status_code=404, detail=f"Report {report_id} not found")
        if customer_id is not None and rep.customer_id != customer_id:
            raise HTTPException(
                status_code=400,
                detail=f"Report {report_id} does not belong to customer {customer_id}",
            )


@router.get("", response_model=ApiResponse[list[TaskOut]])
def list_tasks(
    status_filter: str | None = Query(default=None, alias="status"),
    priority: str | None = Query(default=None),
    customer_id: int | None = Query(default=None),
    report_id: int | None = Query(default=None),
    overdue_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ApiResponse[list[TaskOut]]:
    stmt = select(Task).options(joinedload(Task.customer), joinedload(Task.report))
    if status_filter:
        stmt = stmt.where(Task.status == status_filter)
    if priority:
        stmt = stmt.where(Task.priority == priority)
    if customer_id is not None:
        stmt = stmt.where(Task.customer_id == customer_id)
    if report_id is not None:
        stmt = stmt.where(Task.report_id == report_id)

    rows = (
        db.execute(stmt.order_by(Task.due_at.asc().nullslast(), Task.id.desc()))
        .scalars()
        .all()
    )
    items = [_to_task_out(t) for t in rows]
    if overdue_only:
        items = [t for t in items if t.is_overdue]
    total = len(items)
    return ApiResponse(data=items[offset : offset + limit], meta=ApiMeta(total=total))


@router.post("", response_model=ApiResponse[TaskOut], status_code=status.HTTP_201_CREATED)
def create_task(payload: TaskCreate, db: Session = Depends(get_db)) -> ApiResponse[TaskOut]:
    _validate_links(db, payload.customer_id, payload.report_id)
    now = utcnow()
    task = Task(
        customer_id=payload.customer_id,
        report_id=payload.report_id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        task_type=payload.task_type,
        priority=payload.priority,
        status=payload.status,
        due_at=payload.due_at,
        completed_at=now if payload.status == "completed" else None,
    )
    db.add(task)
    db.commit()
    loaded = db.execute(
        select(Task).options(joinedload(Task.customer), joinedload(Task.report)).where(Task.id == task.id)
    ).scalar_one()
    return ApiResponse(data=_to_task_out(loaded))


@router.get("/{task_id}", response_model=ApiResponse[TaskOut])
def get_task(task_id: int, db: Session = Depends(get_db)) -> ApiResponse[TaskOut]:
    task = db.execute(
        select(Task).options(joinedload(Task.customer), joinedload(Task.report)).where(Task.id == task_id)
    ).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    return ApiResponse(data=_to_task_out(task))


@router.patch("/{task_id}", response_model=ApiResponse[TaskOut])
def update_task(
    task_id: int,
    payload: TaskUpdate,
    db: Session = Depends(get_db),
) -> ApiResponse[TaskOut]:
    task = db.execute(
        select(Task).options(joinedload(Task.customer), joinedload(Task.report)).where(Task.id == task_id)
    ).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")

    updates = payload.model_dump(exclude_unset=True)
    next_cid = updates.get("customer_id", task.customer_id)
    next_rid = updates.get("report_id", task.report_id)
    _validate_links(db, next_cid, next_rid)

    for field, value in updates.items():
        if isinstance(value, str):
            value = value.strip()
        setattr(task, field, value)

    if "status" in updates:
        task.completed_at = utcnow() if task.status == "completed" else None
    task.updated_at = utcnow()

    db.commit()
    loaded = db.execute(
        select(Task).options(joinedload(Task.customer), joinedload(Task.report)).where(Task.id == task_id)
    ).scalar_one()
    return ApiResponse(data=_to_task_out(loaded))


@router.patch("/{task_id}/status", response_model=ApiResponse[TaskOut])
def update_task_status(
    task_id: int,
    payload: TaskStatusUpdate,
    db: Session = Depends(get_db),
) -> ApiResponse[TaskOut]:
    task = db.execute(
        select(Task).options(joinedload(Task.customer), joinedload(Task.report)).where(Task.id == task_id)
    ).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")

    task.status = payload.status
    task.completed_at = utcnow() if payload.status == "completed" else None
    task.updated_at = utcnow()
    db.commit()
    db.refresh(task)
    return ApiResponse(data=_to_task_out(task))


@router.delete("/{task_id}", response_model=ApiResponse[dict])
def delete_task(task_id: int, db: Session = Depends(get_db)) -> ApiResponse[dict]:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    db.delete(task)
    db.commit()
    return ApiResponse(data={"deleted": True, "id": task_id})
