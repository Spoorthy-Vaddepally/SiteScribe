"""Customers CRUD and search endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Customer, Report, Task
from app.schemas.common import ApiMeta, ApiResponse
from app.schemas.customers import CustomerCreate, CustomerOut, CustomerUpdate

router = APIRouter(prefix="/customers", tags=["customers"])


def _to_customer_out(db: Session, customer: Customer) -> CustomerOut:
    reports_count = db.execute(
        select(func.count(Report.id)).where(Report.customer_id == customer.id)
    ).scalar_one()
    open_tasks_count = db.execute(
        select(func.count(Task.id)).where(
            Task.customer_id == customer.id,
            Task.status.in_(["pending", "in_progress"]),
        )
    ).scalar_one()
    return CustomerOut(
        id=customer.id,
        name=customer.name,
        company=customer.company,
        contact_name=customer.contact_name,
        contact_role=customer.contact_role,
        email=customer.email,
        phone=customer.phone,
        segment=customer.segment,
        status=customer.status,
        reports_count=int(reports_count),
        open_tasks_count=int(open_tasks_count),
        created_at=customer.created_at,
        updated_at=customer.updated_at,
    )


@router.get("", response_model=ApiResponse[list[CustomerOut]])
def list_customers(
    q: str | None = Query(default=None, description="Search by name, company, or contact"),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ApiResponse[list[CustomerOut]]:
    stmt = select(Customer)
    if status_filter:
        stmt = stmt.where(Customer.status == status_filter)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Customer.name.ilike(pattern),
                Customer.company.ilike(pattern),
                Customer.contact_name.ilike(pattern),
                Customer.segment.ilike(pattern),
            )
        )

    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(Customer.updated_at.desc(), Customer.id.desc()).limit(limit).offset(offset)
    ).scalars().all()

    return ApiResponse(
        data=[_to_customer_out(db, c) for c in rows],
        meta=ApiMeta(total=int(total)),
    )


@router.post("", response_model=ApiResponse[CustomerOut], status_code=status.HTTP_201_CREATED)
def create_customer(
    payload: CustomerCreate,
    db: Session = Depends(get_db),
) -> ApiResponse[CustomerOut]:
    customer = Customer(
        name=payload.name.strip(),
        company=payload.company.strip() if payload.company else None,
        contact_name=payload.contact_name.strip() if payload.contact_name else None,
        contact_role=payload.contact_role.strip() if payload.contact_role else None,
        email=payload.email.strip() if payload.email else None,
        phone=payload.phone.strip() if payload.phone else None,
        segment=payload.segment.strip() if payload.segment else None,
        status=payload.status,
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return ApiResponse(data=_to_customer_out(db, customer))


@router.get("/{customer_id}", response_model=ApiResponse[CustomerOut])
def get_customer(customer_id: int, db: Session = Depends(get_db)) -> ApiResponse[CustomerOut]:
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    return ApiResponse(data=_to_customer_out(db, customer))


@router.patch("/{customer_id}", response_model=ApiResponse[CustomerOut])
def update_customer(
    customer_id: int,
    payload: CustomerUpdate,
    db: Session = Depends(get_db),
) -> ApiResponse[CustomerOut]:
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")

    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        if isinstance(value, str):
            value = value.strip()
        setattr(customer, field, value)

    db.commit()
    db.refresh(customer)
    return ApiResponse(data=_to_customer_out(db, customer))


@router.delete("/{customer_id}", response_model=ApiResponse[dict])
def delete_customer(customer_id: int, db: Session = Depends(get_db)) -> ApiResponse[dict]:
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    db.delete(customer)
    db.commit()
    return ApiResponse(data={"deleted": True, "id": customer_id})
