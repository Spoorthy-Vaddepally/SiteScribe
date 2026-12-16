"""ConversationSession CRUD and AI report management utterance endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import ConversationSession, Customer, Report, utcnow
from app.schemas.common import ApiResponse
from app.schemas.sessions import (
    ConversationSessionCreate,
    ConversationSessionOut,
    ConversationSessionUpdate,
    UtteranceCreate,
    UtteranceResponseOut,
)
from app.services.llm_extractor import LLMService
from app.services.report_management_engine import ReportManagementEngine

router = APIRouter(prefix="/sessions", tags=["sessions"])


def _validate_session_links(db: Session, customer_id: int | None, report_id: int | None) -> None:
    if customer_id is not None and db.get(Customer, customer_id) is None:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    if report_id is not None and db.get(Report, report_id) is None:
        raise HTTPException(status_code=404, detail=f"Report {report_id} not found")


@router.get("", response_model=ApiResponse[list[ConversationSessionOut]])
def list_sessions(db: Session = Depends(get_db)) -> ApiResponse[list[ConversationSessionOut]]:
    rows = db.execute(
        select(ConversationSession).order_by(ConversationSession.updated_at.desc()).limit(50)
    ).scalars().all()
    return ApiResponse(data=[ConversationSessionOut.model_validate(s) for s in rows])


@router.post("", response_model=ApiResponse[ConversationSessionOut], status_code=status.HTTP_201_CREATED)
def create_session(
    payload: ConversationSessionCreate,
    db: Session = Depends(get_db),
) -> ApiResponse[ConversationSessionOut]:
    _validate_session_links(db, payload.active_customer_id, payload.active_report_id)
    session = ConversationSession(
        title=payload.title.strip(),
        active_customer_id=payload.active_customer_id,
        active_report_id=payload.active_report_id,
        transcript_history=payload.transcript_history,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return ApiResponse(data=ConversationSessionOut.model_validate(session))


@router.get("/{session_id}", response_model=ApiResponse[ConversationSessionOut])
def get_session(session_id: str, db: Session = Depends(get_db)) -> ApiResponse[ConversationSessionOut]:
    session = db.get(ConversationSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")
    return ApiResponse(data=ConversationSessionOut.model_validate(session))


@router.patch("/{session_id}", response_model=ApiResponse[ConversationSessionOut])
def update_session(
    session_id: str,
    payload: ConversationSessionUpdate,
    db: Session = Depends(get_db),
) -> ApiResponse[ConversationSessionOut]:
    session = db.get(ConversationSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found")

    updates = payload.model_dump(exclude_unset=True)
    _validate_session_links(
        db,
        updates.get("active_customer_id", session.active_customer_id),
        updates.get("active_report_id", session.active_report_id),
    )
    for field, value in updates.items():
        setattr(session, field, value)
    session.updated_at = utcnow()
    db.commit()
    db.refresh(session)
    return ApiResponse(data=ConversationSessionOut.model_validate(session))


@router.post("/{session_id}/utterances", response_model=ApiResponse[UtteranceResponseOut])
def submit_utterance(
    session_id: str,
    payload: UtteranceCreate,
    db: Session = Depends(get_db),
) -> ApiResponse[UtteranceResponseOut]:
    """Process a complete salesperson utterance through the transactional AI report management engine."""
    session = db.get(ConversationSession, session_id)
    if session is None:
        # Auto-recreate if the browser holds a stale session ID after a DB reset or multi-tab clear
        session = ConversationSession(
            id=session_id[:36],
            title="Voice Assistant Session",
            transcript_history=[],
        )
        db.add(session)
        db.flush()

    engine = ReportManagementEngine(LLMService(get_settings()))
    result = engine.process_utterance(
        db=db,
        session=session,
        transcript=payload.transcript,
        source=payload.source,
        occurred_at=payload.occurred_at,
        idempotency_key=payload.idempotency_key,
        selected_option_id=payload.selected_option_id,
    )
    return ApiResponse(data=UtteranceResponseOut.model_validate(result))
