"""Reports CRUD, search, and chronological interaction endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import ConversationSession, Customer, Interaction, Report, utcnow
from app.schemas.common import ApiMeta, ApiResponse
from app.schemas.reports import (
    InteractionCreate,
    InteractionOut,
    ReportConversationOut,
    ReportCreate,
    ReportDetailOut,
    ReportOut,
    ReportUpdate,
)
from app.services.report_consolidation import extract_report_conversations, merge_structured_data

router = APIRouter(prefix="/reports", tags=["reports"])


def _to_report_out(db: Session, report: Report) -> ReportOut:
    interactions_count = db.execute(
        select(func.count(Interaction.id)).where(Interaction.report_id == report.id)
    ).scalar_one()
    return ReportOut(
        id=report.id,
        customer_id=report.customer_id,
        customer_name=report.customer.name,
        contact_name=report.customer.contact_name,
        contact_role=report.customer.contact_role,
        title=report.title,
        category=report.category,
        status=report.status,
        summary=report.summary,
        structured_data=report.structured_data or {},
        last_interaction_at=report.last_interaction_at,
        interactions_count=int(interactions_count),
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


def _to_report_detail(report: Report) -> ReportDetailOut:
    return ReportDetailOut(
        id=report.id,
        customer_id=report.customer_id,
        customer_name=report.customer.name,
        contact_name=report.customer.contact_name,
        contact_role=report.customer.contact_role,
        title=report.title,
        category=report.category,
        status=report.status,
        summary=report.summary,
        structured_data=report.structured_data or {},
        last_interaction_at=report.last_interaction_at,
        interactions_count=len(report.interactions),
        created_at=report.created_at,
        updated_at=report.updated_at,
        interactions=[InteractionOut.model_validate(i) for i in report.interactions],
    )


@router.get("", response_model=ApiResponse[list[ReportOut]])
def list_reports(
    q: str | None = Query(default=None, description="Search by customer name, title, category, or summary"),
    customer_id: int | None = Query(default=None),
    category: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ApiResponse[list[ReportOut]]:
    stmt = select(Report).join(Customer).options(joinedload(Report.customer))
    if customer_id is not None:
        stmt = stmt.where(Report.customer_id == customer_id)
    if category:
        stmt = stmt.where(Report.category == category)
    if status_filter:
        stmt = stmt.where(Report.status == status_filter)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Report.title.ilike(pattern),
                Report.summary.ilike(pattern),
                Report.category.ilike(pattern),
                Customer.name.ilike(pattern),
                Customer.contact_name.ilike(pattern),
            )
        )

    count_stmt = select(func.count(Report.id)).select_from(Report).join(Customer)
    if customer_id is not None:
        count_stmt = count_stmt.where(Report.customer_id == customer_id)
    if category:
        count_stmt = count_stmt.where(Report.category == category)
    if status_filter:
        count_stmt = count_stmt.where(Report.status == status_filter)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        count_stmt = count_stmt.where(
            or_(
                Report.title.ilike(pattern),
                Report.summary.ilike(pattern),
                Report.category.ilike(pattern),
                Customer.name.ilike(pattern),
                Customer.contact_name.ilike(pattern),
            )
        )

    total = db.execute(count_stmt).scalar_one()
    rows = (
        db.execute(stmt.order_by(Report.updated_at.desc(), Report.id.desc()).limit(limit).offset(offset))
        .scalars()
        .all()
    )
    return ApiResponse(
        data=[_to_report_out(db, r) for r in rows],
        meta=ApiMeta(total=int(total)),
    )


@router.post("", response_model=ApiResponse[ReportDetailOut], status_code=status.HTTP_201_CREATED)
def create_report(
    payload: ReportCreate,
    db: Session = Depends(get_db),
) -> ApiResponse[ReportDetailOut]:
    customer = db.get(Customer, payload.customer_id)
    if customer is None:
        raise HTTPException(status_code=404, detail=f"Customer {payload.customer_id} not found")

    existing = (
        db.execute(
            select(Report)
            .where(Report.customer_id == payload.customer_id)
            .order_by(Report.created_at.asc(), Report.id.asc())
        )
        .scalars()
        .first()
    )
    if existing is not None:
        if payload.summary.strip():
            existing.summary = (
                f"{existing.summary.rstrip()} {payload.summary.strip()}".strip()
                if existing.summary.strip()
                else payload.summary.strip()
            )
        if payload.structured_data:
            existing.structured_data = merge_structured_data(
                existing.structured_data, payload.structured_data, customer=customer
            )
        existing.updated_at = utcnow()
        report = existing
    else:
        report = Report(
            customer_id=payload.customer_id,
            title=payload.title.strip() or customer.name,
            category=payload.category,
            status=payload.status,
            summary=payload.summary.strip(),
            structured_data=payload.structured_data,
        )
        db.add(report)
    db.commit()
    db.refresh(report)
    loaded = db.execute(
        select(Report)
        .options(joinedload(Report.customer), joinedload(Report.interactions))
        .where(Report.id == report.id)
    ).unique().scalar_one()
    return ApiResponse(data=_to_report_detail(loaded))


@router.get("/{report_id}", response_model=ApiResponse[ReportDetailOut])
def get_report(report_id: int, db: Session = Depends(get_db)) -> ApiResponse[ReportDetailOut]:
    report = db.execute(
        select(Report)
        .options(joinedload(Report.customer), joinedload(Report.interactions))
        .where(Report.id == report_id)
    ).unique().scalar_one_or_none()
    if report is None:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")
    return ApiResponse(data=_to_report_detail(report))


@router.patch("/{report_id}", response_model=ApiResponse[ReportDetailOut])
def update_report(
    report_id: int,
    payload: ReportUpdate,
    db: Session = Depends(get_db),
) -> ApiResponse[ReportDetailOut]:
    report = db.execute(
        select(Report)
        .options(joinedload(Report.customer), joinedload(Report.interactions))
        .where(Report.id == report_id)
    ).unique().scalar_one_or_none()
    if report is None:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")

    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        if isinstance(value, str):
            value = value.strip()
        setattr(report, field, value)
    report.updated_at = utcnow()

    db.commit()
    db.refresh(report)
    return ApiResponse(data=_to_report_detail(report))


@router.delete("/{report_id}", response_model=ApiResponse[dict])
def delete_report(report_id: int, db: Session = Depends(get_db)) -> ApiResponse[dict]:
    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")
    db.delete(report)
    db.commit()
    return ApiResponse(data={"deleted": True, "id": report_id})


@router.get("/{report_id}/interactions", response_model=ApiResponse[list[InteractionOut]])
def list_report_interactions(
    report_id: int,
    db: Session = Depends(get_db),
) -> ApiResponse[list[InteractionOut]]:
    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")
    rows = (
        db.execute(
            select(Interaction)
            .where(Interaction.report_id == report_id)
            .order_by(Interaction.occurred_at.asc(), Interaction.id.asc())
        )
        .scalars()
        .all()
    )
    return ApiResponse(data=[InteractionOut.model_validate(i) for i in rows])


@router.get("/{report_id}/conversations", response_model=ApiResponse[list[ReportConversationOut]])
def list_report_conversations(
    report_id: int,
    db: Session = Depends(get_db),
) -> ApiResponse[list[ReportConversationOut]]:
    """Return chronological voice/chat conversations strictly belonging to this customer report."""
    report = db.execute(
        select(Report)
        .options(joinedload(Report.customer), joinedload(Report.interactions))
        .where(Report.id == report_id)
    ).unique().scalar_one_or_none()
    if report is None:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")
    conversations = extract_report_conversations(db, report)
    return ApiResponse(data=[ReportConversationOut.model_validate(c) for c in conversations])


@router.post(
    "/{report_id}/interactions",
    response_model=ApiResponse[InteractionOut],
    status_code=status.HTTP_201_CREATED,
)
def add_interaction_to_report(
    report_id: int,
    payload: InteractionCreate,
    db: Session = Depends(get_db),
) -> ApiResponse[InteractionOut]:
    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")

    if payload.session_id is not None:
        sess = db.get(ConversationSession, payload.session_id)
        if sess is None:
            raise HTTPException(status_code=404, detail=f"ConversationSession '{payload.session_id}' not found")

    occurred = payload.occurred_at or utcnow()
    summary_text = payload.summary.strip() or payload.original_transcript.strip()[:220]
    interaction = Interaction(
        report_id=report_id,
        session_id=payload.session_id,
        channel=payload.channel,
        summary=summary_text,
        original_transcript=payload.original_transcript.strip(),
        structured_data=payload.structured_data,
        report_change=payload.report_change.strip() or f"Logged {payload.channel} interaction",
        occurred_at=occurred,
    )
    db.add(interaction)

    # Update report living metadata while keeping original interaction record intact
    report.last_interaction_at = occurred
    report.updated_at = utcnow()
    if payload.updated_report_summary is not None:
        report.summary = payload.updated_report_summary.strip()
    if payload.merge_structured_data and payload.structured_data:
        report.structured_data = {**(report.structured_data or {}), **payload.structured_data}

    db.commit()
    db.refresh(interaction)
    return ApiResponse(data=InteractionOut.model_validate(interaction))
