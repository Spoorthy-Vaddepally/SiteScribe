"""Transactional AI report management engine for SiteScribe."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from difflib import SequenceMatcher
import re
from typing import Any
import uuid

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session, joinedload, object_session

from app.models import (
    ConversationSession,
    Customer,
    Interaction,
    PlannedActivity,
    ProcessedRequest,
    Report,
    Task,
    utcnow,
)
from app.schemas.ai import (
    ClarificationOption,
    ClarificationPrompt,
    ReportActionResult,
    UtteranceExtraction,
)
from app.services.daily_summary_service import build_daily_summary
from app.services.llm_extractor import LLMService
from app.services.work_assistant import WorkAssistantService, parse_deadline_or_schedule


WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}

_AFFIRMATION_TOKENS = {
    "yes",
    "yeah",
    "yep",
    "yup",
    "sure",
    "ok",
    "okay",
    "confirm",
    "confirmed",
    "definitely",
    "absolutely",
    "please",
    "go",
    "ahead",
    "do",
    "it",
    "sounds",
    "good",
    "set",
    "create",
    "add",
    "that",
    "fine",
}

_DECLINE_TOKENS = {
    "no",
    "nope",
    "nah",
    "not",
    "now",
    "thanks",
    "thank",
    "you",
    "skip",
    "never",
    "mind",
    "nevermind",
    "cancel",
}

_TRIVIAL_TITLES = _AFFIRMATION_TOKENS | _DECLINE_TOKENS | {"this", "for that", "for it"}


def _is_pure_affirmation(text: str) -> bool:
    cleaned = re.sub(r"[^\w\s]", " ", text.lower()).strip()
    tokens = cleaned.split()
    if not tokens or len(tokens) > 5:
        return False
    has_yes_anchor = any(
        t in {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "confirmed", "definitely", "absolutely", "go", "sounds"}
        for t in tokens
    )
    return has_yes_anchor and all(t in _AFFIRMATION_TOKENS for t in tokens)


def _is_pure_decline(text: str) -> bool:
    cleaned = re.sub(r"[^\w\s]", " ", text.lower()).strip()
    tokens = cleaned.split()
    if not tokens or len(tokens) > 5:
        return False
    has_no_anchor = any(t in {"no", "nope", "nah", "skip", "nevermind"} for t in tokens)
    return has_no_anchor and all(t in _DECLINE_TOKENS for t in tokens)


def _is_trivial_title(title: str | None) -> bool:
    if not title or not title.strip():
        return True
    cleaned = re.sub(r"[^\w\s]", " ", title.lower()).strip()
    if cleaned in _TRIVIAL_TITLES:
        return True
    tokens = cleaned.split()
    return bool(tokens) and all(t in _TRIVIAL_TITLES for t in tokens)


def _parse_deadline_phrase(phrase: str | None, ref_now: datetime | None = None) -> tuple[date | None, time | None, datetime | None]:
    """Parse an explicitly stated deadline/date phrase without inventing unstated dates."""
    if not phrase or not phrase.strip():
        return None, None, None

    now = ref_now or datetime.now(timezone.utc)
    lower = phrase.strip().lower()
    target_date: date | None = None

    if "today" in lower or "end of day" in lower:
        target_date = now.date()
    elif "tomorrow" in lower:
        target_date = now.date() + timedelta(days=1)
    elif "end of week" in lower:
        days_to_fri = (4 - now.weekday()) % 7
        target_date = now.date() + timedelta(days=days_to_fri)
    elif "next week" in lower:
        target_date = now.date() + timedelta(days=7)
    else:
        for name, wd in WEEKDAYS.items():
            if name in lower:
                delta = (wd - now.weekday()) % 7
                if delta == 0 or f"next {name}" in lower:
                    delta = delta or 7
                target_date = now.date() + timedelta(days=delta)
                break

    if target_date is None:
        return None, None, None

    parsed_time: time | None = None
    tm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", lower)
    if tm and ("at " in lower or tm.group(3) or tm.group(2)):
        h = int(tm.group(1))
        m = int(tm.group(2) or 0)
        ampm = tm.group(3)
        if ampm == "pm" and h < 12:
            h += 12
        elif ampm == "am" and h == 12:
            h = 0
        if 0 <= h <= 23 and 0 <= m <= 59:
            parsed_time = time(h, m)

    combined = datetime.combine(target_date, parsed_time or time(17, 0), tzinfo=timezone.utc)
    return target_date, parsed_time, combined


def _search_customers(
    db: Session,
    customer_name: str | None,
    company_name: str | None,
) -> tuple[str, Customer | None, list[Customer]]:
    """Search SQLite customers using exact, ILIKE substring, and SequenceMatcher similarity."""
    query = (customer_name or company_name or "").strip()
    if not query:
        return "not_found", None, []

    all_customers = db.execute(select(Customer).order_by(Customer.name.asc())).scalars().all()
    q_low = query.lower()

    # 1. Exact name or company match
    exact = [
        c
        for c in all_customers
        if c.name.lower() == q_low or (c.company and c.company.lower() == q_low)
    ]
    if len(exact) == 1:
        return "matched", exact[0], exact
    if len(exact) > 1:
        return "ambiguous", None, exact

    # 2. Substring / ILIKE match (e.g. "Acme" matches "Acme Logistics" and "Acme Health")
    substr = [
        c
        for c in all_customers
        if q_low in c.name.lower()
        or (c.company and q_low in c.company.lower())
        or (c.contact_name and q_low in c.contact_name.lower())
    ]
    if len(substr) == 1:
        # High-confidence unique substring match if query covers a meaningful token
        ratio = SequenceMatcher(None, q_low, substr[0].name.lower()).ratio()
        if ratio >= 0.65 or any(tok == q_low for tok in substr[0].name.lower().split()):
            return "matched", substr[0], substr
        return "ambiguous", None, substr
    if len(substr) > 1:
        return "ambiguous", None, substr[:5]

    # 3. Fuzzy similarity fallback
    fuzzy: list[tuple[float, Customer]] = []
    for c in all_customers:
        score = max(
            SequenceMatcher(None, q_low, c.name.lower()).ratio(),
            SequenceMatcher(None, q_low, (c.company or "").lower()).ratio() if c.company else 0.0,
        )
        if score >= 0.68:
            fuzzy.append((score, c))
    fuzzy.sort(key=lambda pair: (-pair[0], pair[1].id))
    if fuzzy:
        return "ambiguous", None, [c for _, c in fuzzy[:4]]

    return "not_found", None, []


def _find_matching_reports(
    db: Session,
    customer_id: int,
    category: str | None,
    transcript: str,
    active_report_id: int | None = None,
) -> tuple[str, Report | None, list[Report]]:
    """Find the customer's single primary consolidated report (consolidating duplicates if present)."""
    from app.services.report_consolidation import consolidate_duplicate_reports

    reports = (
        db.execute(
            select(Report)
            .where(Report.customer_id == customer_id)
            .order_by(Report.created_at.asc(), Report.id.asc())
        )
        .scalars()
        .all()
    )
    if not reports:
        return "create_new", None, []
    if len(reports) > 1:
        consolidate_duplicate_reports(db)
        reports = (
            db.execute(
                select(Report)
                .where(Report.customer_id == customer_id)
                .order_by(Report.created_at.asc(), Report.id.asc())
            )
            .scalars()
            .all()
        )
    return "matched", reports[0], [reports[0]]


class ReportManagementEngine:
    """Executes structured NLU, customer/report matching, ambiguity gating, and atomic SQLite writes."""

    def __init__(self, llm: LLMService) -> None:
        self.llm = llm
        self.work_assistant = WorkAssistantService()

    def process_utterance(
        self,
        db: Session,
        session: ConversationSession,
        transcript: str,
        source: str = "voice",
        occurred_at: datetime | None = None,
        idempotency_key: str | None = None,
        selected_option_id: str | None = None,
    ) -> dict[str, Any]:
        """Process a complete salesperson utterance transactionally with idempotency protection."""
        clean_transcript = transcript.strip()
        event_ts = occurred_at or utcnow()

        # 1. Duplicate retry guard inside transaction
        if idempotency_key:
            cached = db.get(ProcessedRequest, idempotency_key)
            if cached is not None:
                return cached.response_payload

        # Append user message to conversation history
        user_message = {
            "id": str(uuid.uuid4()),
            "role": "user",
            "source": "Voice" if source == "voice" else "Text",
            "text": clean_transcript,
            "timestamp": event_ts.isoformat(),
        }
        history = list(session.transcript_history or [])
        history.append(user_message)

        try:
            # 2. Allow full workspace reset even if a pending clarification was active
            if self.llm.is_clear_workspace_request(clean_transcript):
                result = self._execute_clear_workspace(
                    db=db,
                    session=session,
                    user_message=user_message,
                    extraction=UtteranceExtraction(
                        intent="clear_workspace",
                        interaction_summary="Requested to clear all records and start a fresh day.",
                        confidence=0.96,
                    ),
                    source=source,
                    event_ts=event_ts,
                )
            elif session.pending_clarification:
                result = self._handle_pending_clarification(
                    db=db,
                    session=session,
                    history=history,
                    user_message=user_message,
                    reply_text=clean_transcript,
                    source=source,
                    event_ts=event_ts,
                    idempotency_key=idempotency_key,
                    selected_option_id=selected_option_id,
                )
            else:
                result = self._process_fresh_utterance(
                    db=db,
                    session=session,
                    history=history,
                    user_message=user_message,
                    transcript=clean_transcript,
                    source=source,
                    event_ts=event_ts,
                    idempotency_key=idempotency_key,
                )

            if idempotency_key:
                db.add(
                    ProcessedRequest(
                        idempotency_key=idempotency_key,
                        session_id=session.id,
                        response_payload=result,
                    )
                )
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise

    def _process_fresh_utterance(
        self,
        db: Session,
        session: ConversationSession,
        history: list[dict[str, Any]],
        user_message: dict[str, Any],
        transcript: str,
        source: str,
        event_ts: datetime,
        idempotency_key: str | None,
    ) -> dict[str, Any]:
        # Handle short yes/no confirmations against the assistant's immediately preceding offer
        prior_turns = history[:-1]
        last_assistant = next(
            (m for m in reversed(prior_turns) if m.get("role") == "assistant"),
            None,
        )
        if _is_pure_decline(transcript):
            cust_id = session.active_customer_id or (last_assistant.get("customer_id") if last_assistant else None)
            return self._finalize_completed(
                session=session,
                history=history,
                user_message=user_message,
                reply_text="Got it — I won't add anything extra. Let me know what you'd like to do next.",
                extraction=UtteranceExtraction(
                    intent="general_question",
                    interaction_summary="Declined creating a follow-up task or activity.",
                    confidence=0.92,
                ),
                action_result=ReportActionResult(
                    action="none",
                    customer_id=cust_id,
                    report_id=session.active_report_id,
                ),
                source=source,
                event_ts=event_ts,
            )

        if _is_pure_affirmation(transcript):
            return self._handle_affirmative_followup(
                db=db,
                session=session,
                history=history,
                prior_turns=prior_turns,
                last_assistant=last_assistant,
                user_message=user_message,
                transcript=transcript,
                source=source,
                event_ts=event_ts,
            )

        customers = db.execute(select(Customer).order_by(Customer.name.asc())).scalars().all()
        known_names = [c.name for c in customers]
        active_name = None
        if session.active_customer_id:
            active_name = next((c.name for c in customers if c.id == session.active_customer_id), None)

        extraction = self.llm.extract_utterance(
            transcript=transcript,
            known_customers=known_names,
            active_customer_name=active_name,
        )

        # Route non-report intents cleanly
        if extraction.intent in ("retrieve_information", "general_question"):
            return self._execute_retrieval(
                db=db,
                session=session,
                history=history,
                user_message=user_message,
                extraction=extraction,
                transcript=transcript,
                source=source,
                event_ts=event_ts,
            )

        if extraction.intent == "clear_workspace":
            return self._execute_clear_workspace(
                db=db,
                session=session,
                user_message=user_message,
                extraction=extraction,
                source=source,
                event_ts=event_ts,
            )

        if extraction.intent == "delete_report":
            return self._execute_delete_report(
                db=db,
                session=session,
                history=history,
                user_message=user_message,
                extraction=extraction,
                transcript=transcript,
                source=source,
                event_ts=event_ts,
            )

        if extraction.intent == "end_of_day_summary":
            return self._execute_eod_summary(
                db=db,
                session=session,
                history=history,
                user_message=user_message,
                extraction=extraction,
                source=source,
                event_ts=event_ts,
            )

        if extraction.intent == "create_task":
            return self._execute_create_task(
                db=db,
                session=session,
                history=history,
                user_message=user_message,
                extraction=extraction,
                transcript=transcript,
                source=source,
                event_ts=event_ts,
            )

        if extraction.intent == "complete_task":
            return self._execute_complete_task(
                db=db,
                session=session,
                history=history,
                user_message=user_message,
                extraction=extraction,
                transcript=transcript,
                source=source,
                event_ts=event_ts,
            )

        if extraction.intent in ("schedule_activity", "reschedule_activity"):
            return self._execute_activity_intent(
                db=db,
                session=session,
                history=history,
                user_message=user_message,
                extraction=extraction,
                transcript=transcript,
                source=source,
                event_ts=event_ts,
            )

        # Report management path: customer_update | create_report
        return self._execute_report_flow(
            db=db,
            session=session,
            history=history,
            user_message=user_message,
            extraction=extraction,
            transcript=transcript,
            source=source,
            event_ts=event_ts,
            idempotency_key=idempotency_key,
        )

    def _handle_affirmative_followup(
        self,
        db: Session,
        session: ConversationSession,
        history: list[dict[str, Any]],
        prior_turns: list[dict[str, Any]],
        last_assistant: dict[str, Any] | None,
        user_message: dict[str, Any],
        transcript: str,
        source: str,
        event_ts: datetime,
    ) -> dict[str, Any]:
        """Resolve short affirmative replies ('yes', 'yes yes', 'sure') using the prior assistant offer."""
        last_asst_text = str((last_assistant or {}).get("text") or "")
        last_asst_low = last_asst_text.lower()
        last_user = next((m for m in reversed(prior_turns) if m.get("role") == "user"), None)
        last_user_text = str((last_user or {}).get("text") or "")

        is_task_offer = any(
            w in last_asst_low
            for w in ("task", "remind", "reminder", "follow-up", "follow up")
        )
        is_schedule_offer = any(
            w in last_asst_low
            for w in ("schedule", "book", "set up", "calendar", "technical sync", "technical discussion", "meeting")
        )
        has_question_offer = "?" in last_asst_low or any(
            q in last_asst_low for q in ("should i", "would you like", "want me to", "shall i", "do you want")
        )

        # Resolve customer and active report from session or prior turn context
        cust: Customer | None = None
        cust_id = session.active_customer_id or (last_assistant.get("customer_id") if last_assistant else None)
        if cust_id is not None:
            cust = db.get(Customer, cust_id)
        if cust is None:
            all_customers = db.execute(select(Customer)).scalars().all()
            combined_ctx_low = f"{last_asst_text} {last_user_text}".lower()
            cust = next((c for c in all_customers if c.name.lower() in combined_ctx_low), None)

        active_report: Report | None = None
        if session.active_report_id:
            active_report = db.get(Report, session.active_report_id)
        if active_report is None and cust is not None:
            active_report = (
                db.execute(select(Report).where(Report.customer_id == cust.id).order_by(Report.updated_at.desc()).limit(1))
                .scalar_one_or_none()
            )

        if not (has_question_offer and (is_task_offer or is_schedule_offer)):
            return self._finalize_completed(
                session=session,
                history=history,
                user_message=user_message,
                reply_text="Sure — what update, task, or customer question would you like me to handle?",
                extraction=UtteranceExtraction(
                    intent="general_question",
                    customer_name=cust.name if cust else None,
                    company_name=cust.name if cust else None,
                    interaction_summary="Awaiting specific action or update.",
                    confidence=0.85,
                ),
                action_result=ReportActionResult(
                    action="none",
                    customer_id=cust.id if cust else None,
                    customer_name=cust.name if cust else None,
                    report_id=active_report.id if active_report else None,
                ),
                source=source,
                event_ts=event_ts,
            )

        # Extract meaningful title & date from the assistant's offer, user's prior turn, or customer report
        resolved_title: str | None = None
        quoted_match = re.search(r"['\"]([^'\"]{4,140})['\"]", last_asst_text)
        if quoted_match and not _is_trivial_title(quoted_match.group(1)):
            resolved_title = quoted_match.group(1).strip()

        if not resolved_title:
            for src_text in (last_asst_text, last_user_text):
                m_act = re.search(
                    r"\b(?:reminding you to|remind (?:me|you) to|create a? task to|set a task to|set up (?:a |an )?)\s+([^.?!,]+)",
                    src_text,
                    flags=re.I,
                )
                if m_act:
                    cand = re.sub(r"^(?:for\s+)?(?:that|this|it)\b", "", m_act.group(1), flags=re.I).strip(" .,:;-")
                    if cand and not _is_trivial_title(cand):
                        resolved_title = cand[:1].upper() + cand[1:]
                        break

        if not resolved_title and active_report and (active_report.structured_data or {}).get("follow_up_actions"):
            cand = str(active_report.structured_data["follow_up_actions"][0]).strip()
            if not _is_trivial_title(cand):
                resolved_title = cand

        if not resolved_title:
            resolved_title = f"Follow up with {cust.name}" if cust is not None else "Customer follow-up"
        elif cust is not None and cust.name.lower() not in resolved_title.lower() and resolved_title.lower().startswith("follow up"):
            resolved_title = f"{resolved_title} — {cust.name}"

        # Parse deadline / schedule date from prior turn & assistant context without inventing dates
        act_date, act_time, due_dt = parse_deadline_or_schedule(
            f"{last_asst_text} {last_user_text}",
            ref_now=event_ts,
        )
        if act_date is None and active_report and (active_report.structured_data or {}).get("deadlines"):
            for dl in active_report.structured_data["deadlines"]:
                act_date, act_time, due_dt = parse_deadline_or_schedule(str(dl), ref_now=event_ts)
                if act_date is not None:
                    break

        extraction = UtteranceExtraction(
            intent="create_task" if is_task_offer else "schedule_activity",
            customer_name=cust.name if cust else None,
            company_name=cust.name if cust else None,
            interaction_summary=resolved_title,
            follow_up_actions=[resolved_title],
            deadlines=[act_date.isoformat()] if act_date else [],
            confidence=0.93,
        )

        # If assistant explicitly asked to set/create a follow-up task, create the Task directly
        if is_task_offer:
            task = Task(
                customer_id=cust.id if cust else None,
                report_id=active_report.id if active_report else None,
                title=resolved_title[:240],
                task_type="Call" if "call" in resolved_title.lower() else "Follow-up",
                priority="High" if due_dt else "Medium",
                status="pending",
                due_at=due_dt,
            )
            db.add(task)
            db.flush()
            due_phrase = f" for {act_date.isoformat()}" if act_date else ""
            reply = f"Created task: '{task.title}'" + (f" for {cust.name}" if cust else "") + f"{due_phrase}."
            return self._finalize_completed(
                session=session,
                history=history,
                user_message=user_message,
                reply_text=reply,
                extraction=extraction,
                action_result=ReportActionResult(
                    action="created_task",
                    task_id=task.id,
                    customer_id=cust.id if cust else None,
                    customer_name=cust.name if cust else None,
                    report_id=active_report.id if active_report else None,
                ),
                source=source,
                event_ts=event_ts,
            )

        # Pure calendar scheduling confirmation
        if act_date is None:
            clarification = ClarificationPrompt(
                clarification_id=str(uuid.uuid4()),
                reason="missing_information",
                question=f"When would you like me to schedule '{resolved_title}'?",
                missing_fields=["date and time"],
                options=[],
            )
            return self._pause_for_clarification(
                session=session,
                history=history,
                user_message=user_message,
                extraction=extraction,
                clarification=clarification,
                context={
                    "intent_action": "schedule_activity",
                    "pending_activity_title": resolved_title,
                    "customer_id": cust.id if cust else None,
                    "report_id": active_report.id if active_report else None,
                    "original_transcript": resolved_title,
                    "extraction": extraction.model_dump(),
                    "occurred_at": event_ts.isoformat(),
                    "source": source,
                },
                source=source,
                event_ts=event_ts,
            )

        act = PlannedActivity(
            customer_id=cust.id if cust else None,
            report_id=active_report.id if active_report else None,
            title=resolved_title[:240],
            activity_type="Meeting",
            activity_date=act_date,
            activity_time=act_time,
        )
        db.add(act)
        db.flush()
        return self._finalize_completed(
            session=session,
            history=history,
            user_message=user_message,
            reply_text=f"Scheduled '{act.title}' for {act_date.isoformat()}.",
            extraction=extraction,
            action_result=ReportActionResult(
                action="scheduled_activity",
                activity_id=act.id,
                customer_id=cust.id if cust else None,
                customer_name=cust.name if cust else None,
                report_id=active_report.id if active_report else None,
            ),
            source=source,
            event_ts=event_ts,
        )

    def _execute_report_flow(
        self,
        db: Session,
        session: ConversationSession,
        history: list[dict[str, Any]],
        user_message: dict[str, Any],
        extraction: UtteranceExtraction,
        transcript: str,
        source: str,
        event_ts: datetime,
        idempotency_key: str | None,
        forced_customer_id: int | None = None,
        forced_report_id: int | None = None,
        force_create_new_report: bool = False,
    ) -> dict[str, Any]:
        # Rule 8 & 9: Do not commit DB changes if critical info is missing
        if extraction.missing_information and forced_customer_id is None:
            missing_list = ", ".join(extraction.missing_information)
            question = f"Before I save this report, could you clarify the missing information: {missing_list}?"
            clarification = ClarificationPrompt(
                clarification_id=str(uuid.uuid4()),
                reason="missing_information",
                question=question,
                missing_fields=extraction.missing_information,
                options=[],
            )
            return self._pause_for_clarification(
                session=session,
                history=history,
                user_message=user_message,
                extraction=extraction,
                clarification=clarification,
                context={
                    "original_transcript": transcript,
                    "extraction": extraction.model_dump(),
                    "occurred_at": event_ts.isoformat(),
                    "source": source,
                },
                source=source,
                event_ts=event_ts,
            )

        # Rule 1 & 2: Resolve customer via database search
        customer: Customer | None = None
        created_new_customer = False
        if forced_customer_id is not None:
            customer = db.get(Customer, forced_customer_id)
        else:
            status_cust, matched_cust, candidates = _search_customers(
                db, extraction.customer_name, extraction.company_name
            )
            if status_cust == "matched" and matched_cust is not None:
                customer = matched_cust
            elif status_cust == "not_found" and (extraction.customer_name or extraction.company_name):
                # Brand-new explicitly named customer with zero conflicts -> create customer profile + initial report
                new_name = (extraction.customer_name or extraction.company_name or "").strip()
                customer = Customer(name=new_name, status="Active")
                db.add(customer)
                db.flush()
                created_new_customer = True
            else:
                spoken = extraction.customer_name or extraction.company_name or "that customer"
                options = [
                    ClarificationOption(
                        option_id=f"cust:{c.id}",
                        label=c.name,
                        subtitle=f"{c.company or c.segment or 'Account'} ({c.status})",
                        kind="select_customer",
                        payload={"customer_id": c.id},
                    )
                    for c in candidates
                ]
                if extraction.customer_name or extraction.company_name:
                    new_label = extraction.customer_name or extraction.company_name or "New Customer"
                    options.append(
                        ClarificationOption(
                            option_id="cust:new",
                            label=f"Create new customer '{new_label}'",
                            subtitle="Create customer record and log report",
                            kind="create_customer",
                            payload={"customer_name": new_label},
                        )
                    )
                reason = "ambiguous_customer" if status_cust == "ambiguous" else "unknown_customer"
                question = (
                    f"Multiple customers match '{spoken}'. Which customer should this update go under?"
                    if status_cust == "ambiguous"
                    else f"I couldn't find '{spoken}' in SiteScribe. Should I create a new customer or link to an existing one?"
                )
                clarification = ClarificationPrompt(
                    clarification_id=str(uuid.uuid4()),
                    reason=reason,
                    question=question,
                    options=options,
                )
                return self._pause_for_clarification(
                    session=session,
                    history=history,
                    user_message=user_message,
                    extraction=extraction,
                    clarification=clarification,
                    context={
                        "original_transcript": transcript,
                        "extraction": extraction.model_dump(),
                        "occurred_at": event_ts.isoformat(),
                        "source": source,
                    },
                    source=source,
                    event_ts=event_ts,
                )

        if customer is None:
            raise ValueError("Resolved customer could not be loaded")

        # Rule 3: Always resolve to the customer's single consolidated report (one report per customer)
        target_report: Report | None = None
        if forced_report_id is not None:
            target_report = db.get(Report, forced_report_id)
        if target_report is None:
            rep_status, matched_rep, _ = _find_matching_reports(
                db,
                customer.id,
                extraction.report_category,
                transcript,
                active_report_id=session.active_report_id,
            )
            if rep_status == "matched" and matched_rep is not None:
                target_report = matched_rep

        category = "Customer Report"

        # Rule 5, 6, 7: Commit synthesized consolidated report + immutable interaction transactionally
        synth = self.llm.synthesize_report_summary(
            customer_name=customer.name,
            category=category,
            existing_summary=target_report.summary if target_report else None,
            existing_structured_data=(target_report.structured_data or {}) if target_report else {},
            extraction=extraction,
            original_transcript=transcript,
        )

        if target_report is None:
            target_report = Report(
                customer_id=customer.id,
                title=customer.name,
                category=category,
                status="Open",
                summary=synth["summary"],
                structured_data=synth["structured_data"],
                last_interaction_at=event_ts,
                created_at=event_ts,
                updated_at=event_ts,
            )
            db.add(target_report)
            db.flush()
            action_name = "created_report"
        else:
            target_report.title = customer.name
            target_report.category = category
            target_report.summary = synth["summary"]
            target_report.structured_data = synth["structured_data"]
            target_report.last_interaction_at = event_ts
            target_report.updated_at = event_ts
            if target_report.status in ("Open", "Resolved"):
                target_report.status = "In Progress"
            action_name = "updated_report"

        interaction = Interaction(
            report_id=target_report.id,
            session_id=session.id,
            idempotency_key=idempotency_key,
            channel="Voice Note" if source == "voice" else "Call",
            summary=extraction.interaction_summary or transcript[:220],
            original_transcript=transcript,
            structured_data=extraction.model_dump(),
            report_change=synth["report_change"],
            occurred_at=event_ts,
            created_at=event_ts,
        )
        db.add(interaction)
        db.flush()

        # Proactive conversational follow-up prompt without fabricating unrequested tasks
        if created_new_customer:
            prefix = f"I've created a customer profile for {customer.name} and started their consolidated report."
        elif action_name == "created_report":
            prefix = f"I've started a consolidated report for {customer.name}."
        else:
            prefix = f"Updated the report for {customer.name}."

        if extraction.follow_up_actions and not extraction.deadlines:
            followup_q = f" Should I schedule '{extraction.follow_up_actions[0]}' or create a follow-up task?"
        elif not extraction.deadlines and action_name == "created_report" and category == "Pricing Discussion":
            followup_q = " Did they mention when they expect to make a decision?"
        else:
            followup_q = " Would you like me to create a follow-up task?"

        reply_text = prefix + followup_q

        session.pending_clarification = None
        session.active_customer_id = customer.id
        session.active_report_id = target_report.id

        return self._finalize_completed(
            session=session,
            history=history,
            user_message=user_message,
            reply_text=reply_text,
            extraction=extraction,
            action_result=ReportActionResult(
                action=action_name,
                report_id=target_report.id,
                report_title=target_report.title,
                interaction_id=interaction.id,
                customer_id=customer.id,
                customer_name=customer.name,
                details={"created_new_customer": created_new_customer},
            ),
            source=source,
            event_ts=event_ts,
        )

    def _pause_for_clarification(
        self,
        session: ConversationSession,
        history: list[dict[str, Any]],
        user_message: dict[str, Any],
        extraction: UtteranceExtraction,
        clarification: ClarificationPrompt,
        context: dict[str, Any],
        source: str,
        event_ts: datetime,
    ) -> dict[str, Any]:
        clar_cid = context.get("customer_id")
        clar_rid = context.get("report_id")
        if clar_cid is not None:
            user_message["customer_id"] = clar_cid
        if clar_rid is not None:
            user_message["report_id"] = clar_rid
        assistant_message = {
            "id": str(uuid.uuid4()),
            "role": "assistant",
            "source": "Voice" if source == "voice" else "Text",
            "text": clarification.question,
            "timestamp": event_ts.isoformat(),
            **({"customer_id": clar_cid} if clar_cid is not None else {}),
            **({"report_id": clar_rid} if clar_rid is not None else {}),
        }
        history.append(assistant_message)
        session.transcript_history = history
        session.pending_clarification = {
            "clarification": clarification.model_dump(),
            "context": context,
        }
        session.updated_at = event_ts

        return {
            "status": "needs_clarification",
            "session": self._serialize_session(session),
            "user_message": user_message,
            "assistant_message": assistant_message,
            "extraction": extraction.model_dump(),
            "clarification": clarification.model_dump(),
            "action_result": ReportActionResult(action="none").model_dump(),
        }

    def _handle_pending_clarification(
        self,
        db: Session,
        session: ConversationSession,
        history: list[dict[str, Any]],
        user_message: dict[str, Any],
        reply_text: str,
        source: str,
        event_ts: datetime,
        idempotency_key: str | None,
        selected_option_id: str | None,
    ) -> dict[str, Any]:
        pending = session.pending_clarification or {}
        clar = ClarificationPrompt.model_validate(pending["clarification"])
        ctx = dict(pending.get("context", {}))
        lower = reply_text.lower()

        if any(w in lower for w in ("cancel", "never mind", "nevermind", "abort", "skip")):
            session.pending_clarification = None
            return self._finalize_completed(
                session=session,
                history=history,
                user_message=user_message,
                reply_text="Cancelled that pending update without modifying any records.",
                extraction=UtteranceExtraction.model_validate(ctx["extraction"]),
                action_result=ReportActionResult(action="none"),
                source=source,
                event_ts=event_ts,
                status_override="cancelled",
            )

        orig_transcript = str(ctx["original_transcript"])
        orig_extraction = UtteranceExtraction.model_validate(ctx["extraction"])
        orig_ts = datetime.fromisoformat(ctx["occurred_at"]) if ctx.get("occurred_at") else event_ts

        # Pick selected option by ID or verbal match
        chosen: ClarificationOption | None = None
        if selected_option_id:
            chosen = next((o for o in clar.options if o.option_id == selected_option_id), None)
        if chosen is None and clar.options:
            if any(w in lower for w in ("create new", "new customer", "new report", "create it", "create them")):
                chosen = next((o for o in clar.options if o.kind in ("create_customer", "create_report")), None)
            elif lower in ("yes", "yeah", "yep", "sure", "ok", "okay", "confirm", "go ahead"):
                chosen = clar.options[0]
            else:
                for opt in clar.options:
                    if opt.label.lower() in lower:
                        chosen = opt
                        break

        if clar.reason == "missing_information":
            if ctx.get("intent_action") == "schedule_activity":
                session.pending_clarification = None
                return self._execute_activity_intent(
                    db=db,
                    session=session,
                    history=history,
                    user_message=user_message,
                    extraction=orig_extraction,
                    transcript=reply_text,
                    source=source,
                    event_ts=event_ts,
                    forced_customer_id=ctx.get("customer_id"),
                    forced_report_id=ctx.get("report_id"),
                    forced_activity_title=ctx.get("pending_activity_title"),
                )

            customers = db.execute(select(Customer)).scalars().all()
            cleaned_reply = re.sub(
                r"^(?:it was|that was|the customer is|customer is|it's|its|for)\s+",
                "",
                reply_text.strip(),
                flags=re.I,
            ).strip()
            if "customer name" in clar.missing_fields and len(cleaned_reply.split()) <= 5 and not any(
                w in lower for w in ("create a new", "cancel")
            ):
                # User answered directly with the customer's name (e.g. "ABC Enterprises" or "It was Northstar Health")
                re_extracted = orig_extraction.model_copy(
                    update={
                        "customer_name": cleaned_reply,
                        "company_name": cleaned_reply,
                        "missing_information": [],
                    }
                )
                combined = orig_transcript
            else:
                combined = f"{orig_transcript.rstrip('.')} — {reply_text}"
                re_extracted = self.llm.extract_utterance(combined, [c.name for c in customers], None)
                if not re_extracted.customer_name and "customer name" in clar.missing_fields:
                    re_extracted.customer_name = cleaned_reply
                    re_extracted.company_name = cleaned_reply
                re_extracted.missing_information = []

            session.pending_clarification = None
            if orig_extraction.intent == "delete_report" or ctx.get("intent_action") == "delete_report":
                return self._execute_delete_report(
                    db=db,
                    session=session,
                    history=history,
                    user_message=user_message,
                    extraction=re_extracted,
                    transcript=combined,
                    source=source,
                    event_ts=orig_ts,
                )
            return self._execute_report_flow(
                db=db,
                session=session,
                history=history,
                user_message=user_message,
                extraction=re_extracted,
                transcript=combined,
                source=source,
                event_ts=orig_ts,
                idempotency_key=idempotency_key,
            )

        if clar.reason in ("ambiguous_customer", "unknown_customer"):
            if chosen is not None and chosen.kind == "create_customer":
                cname = str(chosen.payload.get("customer_name") or orig_extraction.customer_name or "").strip()
                if not cname or cname.lower() in ("create a new customer", "new customer", "that customer"):
                    next_clar = ClarificationPrompt(
                        clarification_id=str(uuid.uuid4()),
                        reason="missing_information",
                        question="What is the name of the new customer you want me to create?",
                        missing_fields=["customer name"],
                        options=[],
                    )
                    return self._pause_for_clarification(
                        session=session,
                        history=history,
                        user_message=user_message,
                        extraction=orig_extraction,
                        clarification=next_clar,
                        context=ctx,
                        source=source,
                        event_ts=event_ts,
                    )
                new_cust = Customer(name=cname, status="Active")
                db.add(new_cust)
                db.flush()
                forced_cid = new_cust.id
            elif chosen is not None and chosen.kind == "select_customer":
                forced_cid = int(chosen.payload["customer_id"])
            elif any(w in lower for w in ("create a new customer", "create new customer", "new customer")):
                cname = (orig_extraction.customer_name or orig_extraction.company_name or "").strip()
                if cname:
                    new_cust = Customer(name=cname, status="Active")
                    db.add(new_cust)
                    db.flush()
                    forced_cid = new_cust.id
                else:
                    next_clar = ClarificationPrompt(
                        clarification_id=str(uuid.uuid4()),
                        reason="missing_information",
                        question="What is the name of the new customer you want me to create?",
                        missing_fields=["customer name"],
                        options=[],
                    )
                    return self._pause_for_clarification(
                        session=session,
                        history=history,
                        user_message=user_message,
                        extraction=orig_extraction,
                        clarification=next_clar,
                        context=ctx,
                        source=source,
                        event_ts=event_ts,
                    )
            else:
                # Re-try customer resolution with the user's clarification text
                status_c, matched_c, _ = _search_customers(db, reply_text, reply_text)
                if status_c == "matched" and matched_c is not None:
                    forced_cid = matched_c.id
                else:
                    return self._pause_for_clarification(
                        session=session,
                        history=history,
                        user_message=user_message,
                        extraction=orig_extraction,
                        clarification=clar,
                        context=ctx,
                        source=source,
                        event_ts=event_ts,
                    )

            session.pending_clarification = None
            if orig_extraction.intent == "delete_report" or ctx.get("intent_action") == "delete_report":
                return self._execute_delete_report(
                    db=db,
                    session=session,
                    history=history,
                    user_message=user_message,
                    extraction=orig_extraction,
                    transcript=orig_transcript,
                    source=source,
                    event_ts=orig_ts,
                    forced_customer_id=forced_cid,
                )
            return self._execute_report_flow(
                db=db,
                session=session,
                history=history,
                user_message=user_message,
                extraction=orig_extraction,
                transcript=orig_transcript,
                source=source,
                event_ts=orig_ts,
                idempotency_key=idempotency_key,
                forced_customer_id=forced_cid,
            )

        if clar.reason == "ambiguous_report":
            forced_cid = int(ctx["customer_id"])
            if chosen is not None and chosen.kind == "select_report":
                session.pending_clarification = None
                if ctx.get("intent_action") == "delete_report":
                    return self._execute_delete_report(
                        db=db,
                        session=session,
                        history=history,
                        user_message=user_message,
                        extraction=orig_extraction,
                        transcript=orig_transcript,
                        source=source,
                        event_ts=orig_ts,
                        forced_customer_id=forced_cid,
                        forced_report_id=int(chosen.payload["report_id"]),
                    )
                return self._execute_report_flow(
                    db=db,
                    session=session,
                    history=history,
                    user_message=user_message,
                    extraction=orig_extraction,
                    transcript=orig_transcript,
                    source=source,
                    event_ts=orig_ts,
                    idempotency_key=idempotency_key,
                    forced_customer_id=forced_cid,
                    forced_report_id=int(chosen.payload["report_id"]),
                )
            if chosen is not None and chosen.kind == "create_report":
                session.pending_clarification = None
                return self._execute_report_flow(
                    db=db,
                    session=session,
                    history=history,
                    user_message=user_message,
                    extraction=orig_extraction,
                    transcript=orig_transcript,
                    source=source,
                    event_ts=orig_ts,
                    idempotency_key=idempotency_key,
                    forced_customer_id=forced_cid,
                    force_create_new_report=True,
                )

        if clar.reason == "ambiguous_task":
            task_id: int | None = None
            if chosen is not None and chosen.kind == "select_task":
                task_id = int(chosen.payload["task_id"])
            else:
                # Try matching user's verbal reply against candidate option labels
                for opt in clar.options:
                    if any(w in lower for w in opt.label.lower().split() if len(w) >= 4):
                        task_id = int(opt.payload["task_id"])
                        break
            if task_id is not None:
                task_obj = db.get(Task, task_id)
                if task_obj is not None:
                    task_obj.status = "completed"
                    task_obj.completed_at = event_ts
                    task_obj.updated_at = event_ts
                    session.pending_clarification = None
                    return self._finalize_completed(
                        session=session,
                        history=history,
                        user_message=user_message,
                        reply_text=f"Marked task complete: '{task_obj.title}'.",
                        extraction=orig_extraction,
                        action_result=ReportActionResult(
                            action="completed_task",
                            task_id=task_obj.id,
                            customer_id=task_obj.customer_id,
                        ),
                        source=source,
                        event_ts=event_ts,
                    )

        return self._pause_for_clarification(
            session=session,
            history=history,
            user_message=user_message,
            extraction=orig_extraction,
            clarification=clar,
            context=ctx,
            source=source,
            event_ts=event_ts,
        )

    def _execute_retrieval(
        self,
        db: Session,
        session: ConversationSession,
        history: list[dict[str, Any]],
        user_message: dict[str, Any],
        extraction: UtteranceExtraction,
        transcript: str,
        source: str,
        event_ts: datetime,
    ) -> dict[str, Any]:
        answer, action_res = self.work_assistant.handle_query(
            db=db,
            transcript=transcript,
            extraction=extraction,
            ref_now=event_ts,
        )
        return self._finalize_completed(
            session=session,
            history=history,
            user_message=user_message,
            reply_text=answer,
            extraction=extraction,
            action_result=action_res,
            source=source,
            event_ts=event_ts,
        )

    def _execute_create_task(
        self,
        db: Session,
        session: ConversationSession,
        history: list[dict[str, Any]],
        user_message: dict[str, Any],
        extraction: UtteranceExtraction,
        transcript: str,
        source: str,
        event_ts: datetime,
    ) -> dict[str, Any]:
        actions = list(extraction.follow_up_actions or [])
        lower_transcript = transcript.lower()
        # Ensure compound "schedule X ... also create a task Y" utterances always split cleanly into both items
        if len(actions) < 2 and re.search(
            r"\b(?:also|and)\s*,?\s*(?:please\s+)?(?:create|add|make|set)\s+(?:a\s+|an\s+|the\s+)?(?:new\s+)?task\b",
            lower_transcript,
        ):
            split_clauses = self.llm._split_planned_clauses(transcript)
            if len(split_clauses) >= 2:
                actions = [item for item, _ in split_clauses]

        if not actions:
            actions = [transcript]

        _, default_cust, _ = _search_customers(db, extraction.customer_name, extraction.company_name)
        if default_cust is None and session.active_customer_id:
            default_cust = db.get(Customer, session.active_customer_id)

        def _report_id_for_customer(c: Customer | None) -> int | None:
            if c is None:
                return None
            if session.active_report_id and session.active_customer_id == c.id:
                return session.active_report_id
            rep = (
                db.execute(select(Report).where(Report.customer_id == c.id).order_by(Report.updated_at.desc()).limit(1))
                .scalar_one_or_none()
            )
            return rep.id if rep else None

        if len(actions) >= 2:
            # Multi-item plan: split into scheduled PlannedActivities (visits/meetings/calls/demos) and Tasks
            known_customers = db.execute(select(Customer)).scalars().all()
            created_activities: list[PlannedActivity] = []
            created_tasks: list[Task] = []
            last_act_date: date | None = None
            last_due_dt: datetime | None = None
            last_cust: Customer | None = default_cust

            for idx, raw_item in enumerate(actions):
                cleaned_item = re.sub(
                    r"^(?:yes|yeah|yep|sure|ok|okay|alright)\s*,?\s*", "", raw_item.strip(), flags=re.I
                ).strip()
                cleaned_item = re.sub(
                    r"^(?:also\s*,?\s*)?(?:please\s+)?(?:create|add|set)\s+(?:a\s+|an\s+|the\s+)?(?:new\s+)?task\s+(?:for\s+me\s+)?(?:to\s+)?",
                    "",
                    cleaned_item,
                    flags=re.I,
                ).strip()
                is_explicit_schedule = bool(re.match(r"^(?:please\s+)?(?:schedule|book|plan|set\s+up)\b", cleaned_item, flags=re.I))
                cleaned_title = re.sub(
                    r"^(?:please\s+)?(?:schedule|book|plan|set\s+up)\s+(?:a\s+|an\s+|the\s+)?",
                    "",
                    cleaned_item,
                    flags=re.I,
                ).strip(" .")
                if not cleaned_title or _is_trivial_title(cleaned_title):
                    continue

                item_low = cleaned_title.lower()
                matched_cust = next(
                    (c for c in sorted(known_customers, key=lambda x: len(x.name), reverse=True) if c.name.lower() in item_low),
                    None,
                )
                if matched_cust is None:
                    matched_cust = last_cust or default_cust
                else:
                    last_cust = matched_cust

                if matched_cust is not None:
                    cleaned_title = re.sub(r"\b(?:them|they)\b", matched_cust.name, cleaned_title, flags=re.I)

                act_date, act_time, due_dt = parse_deadline_or_schedule(cleaned_item, ref_now=event_ts)
                if act_date is None and idx < len(extraction.deadlines):
                    act_date, act_time, due_dt = parse_deadline_or_schedule(
                        f"{cleaned_item} {extraction.deadlines[idx]}", ref_now=event_ts
                    )

                is_scheduled_appt = (
                    is_explicit_schedule
                    or (
                        act_date is not None
                        and not re.match(r"^(?:prepare|draft|send|email|create|review|follow up|follow-up)\b", item_low)
                        and any(v in item_low for v in ("visit ", "meet ", "meeting", "call ", "demo "))
                    )
                ) and act_date is not None

                linked_rid = _report_id_for_customer(matched_cust)

                if is_scheduled_appt and act_date is not None:
                    atype = "Site Visit" if "visit" in item_low else ("Call" if "call" in item_low else ("Demo" if "demo" in item_low else "Meeting"))
                    act = PlannedActivity(
                        customer_id=matched_cust.id if matched_cust else None,
                        report_id=linked_rid,
                        title=cleaned_title[:1].upper() + cleaned_title[1:240],
                        activity_type=atype,
                        activity_date=act_date,
                        activity_time=act_time,
                    )
                    db.add(act)
                    db.flush()
                    created_activities.append(act)
                    last_act_date = act_date
                    last_due_dt = due_dt
                else:
                    # If companion prep task says "before the meeting" without restating day, inherit companion date
                    if due_dt is None and last_act_date is not None and any(
                        w in item_low for w in ("before the meeting", "beforehand", "before the demo", "before demo", "prior to")
                    ):
                        due_dt = last_due_dt or datetime.combine(last_act_date, time(12, 0), tzinfo=timezone.utc)
                    task_title = cleaned_title[:1].upper() + cleaned_title[1:]
                    if matched_cust and matched_cust.name.lower() not in task_title.lower():
                        task_title = f"{task_title} — {matched_cust.name}"
                    t = Task(
                        customer_id=matched_cust.id if matched_cust else None,
                        report_id=linked_rid,
                        title=task_title[:240],
                        task_type="Call" if "call" in item_low else "Follow-up",
                        priority="High" if due_dt else "Medium",
                        status="pending",
                        due_at=due_dt,
                    )
                    db.add(t)
                    db.flush()
                    created_tasks.append(t)

            if created_activities or created_tasks:
                parts = []
                if created_activities:
                    parts.append(
                        f"scheduled {created_activities[0].title} for {created_activities[0].activity_date.isoformat()}"
                        if len(created_activities) == 1
                        else f"scheduled {len(created_activities)} planned activities"
                    )
                if created_tasks:
                    parts.append(
                        f"created the task '{created_tasks[0].title}'"
                        if len(created_tasks) == 1
                        else f"added {len(created_tasks)} tasks"
                    )
                reply = "Done — I've " + " and ".join(parts) + "."
                primary_cust = last_cust or default_cust
                return self._finalize_completed(
                    session=session,
                    history=history,
                    user_message=user_message,
                    reply_text=reply,
                    extraction=extraction,
                    action_result=ReportActionResult(
                        action="scheduled_activity" if created_activities else "created_task",
                        activity_id=created_activities[0].id if created_activities else None,
                        task_id=created_tasks[0].id if created_tasks else None,
                        customer_id=primary_cust.id if primary_cust else None,
                        customer_name=primary_cust.name if primary_cust else None,
                        report_id=_report_id_for_customer(primary_cust),
                        details={
                            "activity_ids": [a.id for a in created_activities],
                            "task_ids": [t.id for t in created_tasks],
                        },
                    ),
                    source=source,
                    event_ts=event_ts,
                )

        cust = default_cust
        linked_report_id = _report_id_for_customer(cust)

        deadline_blob = " ".join(extraction.deadlines) if extraction.deadlines else transcript
        _, _, due_dt = parse_deadline_or_schedule(deadline_blob, ref_now=event_ts)
        if due_dt is None and deadline_blob != transcript:
            _, _, due_dt = parse_deadline_or_schedule(transcript, ref_now=event_ts)

        title = actions[0]
        if _is_trivial_title(title):
            title = f"Follow up with {cust.name}" if cust is not None else "Customer follow-up"
        if cust is not None:
            title = re.sub(r"\b(?:them|they)\b", cust.name, title, flags=re.I)

        task = Task(
            customer_id=cust.id if cust else None,
            report_id=linked_report_id,
            title=title[:240],
            task_type="Call" if "call" in title.lower() else "Follow-up",
            priority="High" if due_dt else "Medium",
            status="pending",
            due_at=due_dt,
        )
        db.add(task)
        db.flush()
        reply = f"Created task: '{task.title}'" + (f" for {cust.name}." if cust else ".")
        return self._finalize_completed(
            session=session,
            history=history,
            user_message=user_message,
            reply_text=reply,
            extraction=extraction,
            action_result=ReportActionResult(
                action="created_task",
                task_id=task.id,
                customer_id=cust.id if cust else None,
                customer_name=cust.name if cust else None,
                report_id=linked_report_id,
            ),
            source=source,
            event_ts=event_ts,
        )

    def _execute_complete_task(
        self,
        db: Session,
        session: ConversationSession,
        history: list[dict[str, Any]],
        user_message: dict[str, Any],
        extraction: UtteranceExtraction,
        transcript: str,
        source: str,
        event_ts: datetime,
    ) -> dict[str, Any]:
        match_status, matched_task, _cands, clar = self.work_assistant.find_tasks_for_completion(
            db=db,
            transcript=transcript,
            extraction=extraction,
        )
        if match_status == "ambiguous" and clar is not None:
            return self._pause_for_clarification(
                session=session,
                history=history,
                user_message=user_message,
                extraction=extraction,
                clarification=clar,
                context={
                    "original_transcript": transcript,
                    "extraction": extraction.model_dump(),
                    "occurred_at": event_ts.isoformat(),
                    "source": source,
                },
                source=source,
                event_ts=event_ts,
            )

        if match_status != "matched" or matched_task is None:
            return self._finalize_completed(
                session=session,
                history=history,
                user_message=user_message,
                reply_text="I could not find a matching pending task to complete. Please name the task explicitly.",
                extraction=extraction,
                action_result=ReportActionResult(action="none"),
                source=source,
                event_ts=event_ts,
            )

        matched_task.status = "completed"
        matched_task.completed_at = event_ts
        matched_task.updated_at = event_ts
        return self._finalize_completed(
            session=session,
            history=history,
            user_message=user_message,
            reply_text=f"Marked task complete: '{matched_task.title}'.",
            extraction=extraction,
            action_result=ReportActionResult(
                action="completed_task",
                task_id=matched_task.id,
                customer_id=matched_task.customer_id,
            ),
            source=source,
            event_ts=event_ts,
        )

    def _execute_activity_intent(
        self,
        db: Session,
        session: ConversationSession,
        history: list[dict[str, Any]],
        user_message: dict[str, Any],
        extraction: UtteranceExtraction,
        transcript: str,
        source: str,
        event_ts: datetime,
        forced_customer_id: int | None = None,
        forced_report_id: int | None = None,
        forced_activity_title: str | None = None,
    ) -> dict[str, Any]:
        lower = transcript.lower()
        # Handle compound "Schedule X ... Also create a task Y" within a single turn
        if forced_activity_title is None and re.search(
            r"\b(?:also|and)\s*,?\s*(?:please\s+)?(?:create|add|make|set)\s+(?:a\s+|an\s+|the\s+)?(?:new\s+)?task\b",
            lower,
        ):
            return self._execute_create_task(
                db=db,
                session=session,
                history=history,
                user_message=user_message,
                extraction=extraction,
                transcript=transcript,
                source=source,
                event_ts=event_ts,
            )

        is_deadline_reschedule = (
            extraction.intent == "reschedule_activity" and ("deadline" in lower or "task" in lower)
        ) or any(
            phrase in lower
            for phrase in ("update deadline", "update the deadline", "move deadline", "move the deadline", "extend deadline", "change deadline", "push back the deadline")
        )
        if is_deadline_reschedule and forced_activity_title is None:
            reply, action_res = self.work_assistant.update_task_deadline(
                db=db,
                transcript=transcript,
                extraction=extraction,
                ref_now=event_ts,
            )
            return self._finalize_completed(
                session=session,
                history=history,
                user_message=user_message,
                reply_text=reply,
                extraction=extraction,
                action_result=action_res,
                source=source,
                event_ts=event_ts,
            )

        if forced_customer_id is not None:
            cust = db.get(Customer, forced_customer_id)
        else:
            _, cust, _ = _search_customers(db, extraction.customer_name, extraction.company_name)
            if cust is None and session.active_customer_id:
                cust = db.get(Customer, session.active_customer_id)

        active_report = (
            db.get(Report, forced_report_id)
            if forced_report_id is not None
            else (db.get(Report, session.active_report_id) if session.active_report_id else None)
        )

        # Resolve meaningful activity title before checking date/time so follow-up clarification preserves it
        resolved_title = forced_activity_title
        if not resolved_title:
            topic_match = re.search(r"\b(?:topic is(?: about)?|about)\s+(.+)$", transcript.strip(), flags=re.I)
            if topic_match and re.search(r"\bschedule\s+(?:it|that|this)\b", lower):
                topic_clean = topic_match.group(1).strip(" .")
                resolved_title = (
                    f"{topic_clean} ({cust.name})" if cust and cust.name.lower() not in topic_clean.lower() else topic_clean
                )
            elif re.search(r"\bschedule\s+(?:it|that|this)\b", lower):
                if active_report and (active_report.structured_data or {}).get("follow_up_actions"):
                    resolved_title = str(active_report.structured_data["follow_up_actions"][0])
                elif active_report and (active_report.structured_data or {}).get("requirements"):
                    req_txt = str(active_report.structured_data["requirements"][0])
                    resolved_title = f"{req_txt} ({cust.name})" if cust and cust.name.lower() not in req_txt.lower() else req_txt
                elif cust is not None:
                    resolved_title = f"Follow-up with {cust.name}"
            elif extraction.follow_up_actions:
                cand = extraction.follow_up_actions[0].strip()
                if parse_deadline_or_schedule(cand, ref_now=event_ts)[0] is None or len(cand.split()) > 3:
                    resolved_title = cand

        if not resolved_title:
            cleaned_act = re.sub(
                r"^(?:yes|yeah|sure|ok|okay)\s*,?\s*", "", transcript.strip(), flags=re.I
            ).strip()
            cleaned_act = re.sub(
                r"^(?:please\s+)?(?:schedule|book|plan|set up)\s+(?:a\s+|an\s+|the\s+)?",
                "",
                cleaned_act,
                flags=re.I,
            ).strip()
            cleaned_act = re.sub(
                r"\b(?:for|on|at)\s+(?:today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d{1,2}(?::\d{2})?\s*(?:am|pm)).*$",
                "",
                cleaned_act,
                flags=re.I,
            ).strip(" .,")
            if cleaned_act and not _is_trivial_title(cleaned_act) and parse_deadline_or_schedule(cleaned_act, ref_now=event_ts)[0] is None:
                resolved_title = cleaned_act[:1].upper() + cleaned_act[1:]
            elif active_report and (active_report.structured_data or {}).get("follow_up_actions"):
                resolved_title = str(active_report.structured_data["follow_up_actions"][0])
            elif active_report and (active_report.structured_data or {}).get("requirements"):
                req_txt = str(active_report.structured_data["requirements"][0])
                resolved_title = f"{req_txt} ({cust.name})" if cust and cust.name.lower() not in req_txt.lower() else req_txt
            elif cust is not None:
                resolved_title = f"Follow-up with {cust.name}"
            else:
                resolved_title = "Customer follow-up"

        # Parse date & time from explicit reply first when resolving clarification, else extraction.deadlines / transcript
        act_date, act_time, _ = parse_deadline_or_schedule(transcript, ref_now=event_ts)
        if act_date is None and extraction.deadlines and forced_activity_title is None:
            act_date, act_time, _ = parse_deadline_or_schedule(extraction.deadlines[0], ref_now=event_ts)

        if act_date is None:
            clarification = ClarificationPrompt(
                clarification_id=str(uuid.uuid4()),
                reason="missing_information",
                question=f"When would you like me to schedule '{resolved_title}'?",
                missing_fields=["date and time"],
                options=[],
            )
            return self._pause_for_clarification(
                session=session,
                history=history,
                user_message=user_message,
                extraction=extraction,
                clarification=clarification,
                context={
                    "intent_action": "schedule_activity",
                    "pending_activity_title": resolved_title,
                    "customer_id": cust.id if cust else None,
                    "report_id": active_report.id if active_report else None,
                    "original_transcript": transcript,
                    "extraction": extraction.model_dump(),
                    "occurred_at": event_ts.isoformat(),
                    "source": source,
                },
                source=source,
                event_ts=event_ts,
            )

        if extraction.intent == "reschedule_activity" and forced_activity_title is None:
            stmt = select(PlannedActivity).where(PlannedActivity.is_completed.is_(False))
            if cust:
                stmt = stmt.where(PlannedActivity.customer_id == cust.id)
            target = db.execute(stmt.order_by(PlannedActivity.activity_date.asc()).limit(1)).scalar_one_or_none()
            if target is not None:
                target.activity_date = act_date
                if act_time is not None:
                    target.activity_time = act_time
                target.updated_at = event_ts
                return self._finalize_completed(
                    session=session,
                    history=history,
                    user_message=user_message,
                    reply_text=f"Rescheduled '{target.title}' to {act_date.isoformat()}.",
                    extraction=extraction,
                    action_result=ReportActionResult(action="rescheduled_activity", activity_id=target.id),
                    source=source,
                    event_ts=event_ts,
                )

        act = PlannedActivity(
            customer_id=cust.id if cust else None,
            report_id=active_report.id if active_report else None,
            title=resolved_title[:240],
            activity_type="Meeting",
            activity_date=act_date,
            activity_time=act_time,
        )
        db.add(act)
        db.flush()
        when_str = (
            f"{act_date.strftime('%b %d')} at {act_time.strftime('%I:%M %p').lstrip('0')}"
            if act_time
            else act_date.strftime("%b %d")
        )
        return self._finalize_completed(
            session=session,
            history=history,
            user_message=user_message,
            reply_text=f"Scheduled '{act.title}' for {when_str}.",
            extraction=extraction,
            action_result=ReportActionResult(
                action="scheduled_activity",
                activity_id=act.id,
                customer_id=cust.id if cust else None,
                report_id=active_report.id if active_report else None,
            ),
            source=source,
            event_ts=event_ts,
        )

    def _execute_delete_report(
        self,
        db: Session,
        session: ConversationSession,
        history: list[dict[str, Any]],
        user_message: dict[str, Any],
        extraction: UtteranceExtraction,
        transcript: str,
        source: str,
        event_ts: datetime,
        forced_customer_id: int | None = None,
        forced_report_id: int | None = None,
    ) -> dict[str, Any]:
        """Delete a single report for an individual company, asking clarification if ambiguous."""
        customer: Customer | None = None
        if forced_customer_id is not None:
            customer = db.get(Customer, forced_customer_id)
        else:
            if not extraction.customer_name and not extraction.company_name:
                clarification = ClarificationPrompt(
                    clarification_id=str(uuid.uuid4()),
                    reason="missing_information",
                    question="Which company's report would you like to delete?",
                    missing_fields=["customer name"],
                    options=[],
                )
                return self._pause_for_clarification(
                    session=session,
                    history=history,
                    user_message=user_message,
                    extraction=extraction,
                    clarification=clarification,
                    context={
                        "intent_action": "delete_report",
                        "original_transcript": transcript,
                        "extraction": extraction.model_dump(),
                        "occurred_at": event_ts.isoformat(),
                        "source": source,
                    },
                    source=source,
                    event_ts=event_ts,
                )

            status_cust, matched_cust, candidates = _search_customers(
                db, extraction.customer_name, extraction.company_name
            )
            if status_cust == "matched" and matched_cust is not None:
                customer = matched_cust
            elif status_cust == "ambiguous":
                options = [
                    ClarificationOption(
                        option_id=f"cust:{c.id}",
                        label=c.name,
                        subtitle=c.company or c.segment or "Existing customer",
                        kind="select_customer",
                        payload={"customer_id": c.id},
                    )
                    for c in candidates
                ]
                spoken = extraction.customer_name or extraction.company_name or "that company"
                clarification = ClarificationPrompt(
                    clarification_id=str(uuid.uuid4()),
                    reason="ambiguous_customer",
                    question=f"Multiple companies match '{spoken}'. Which company's report should I delete?",
                    options=options,
                )
                return self._pause_for_clarification(
                    session=session,
                    history=history,
                    user_message=user_message,
                    extraction=extraction,
                    clarification=clarification,
                    context={
                        "intent_action": "delete_report",
                        "original_transcript": transcript,
                        "extraction": extraction.model_dump(),
                        "occurred_at": event_ts.isoformat(),
                        "source": source,
                    },
                    source=source,
                    event_ts=event_ts,
                )
            else:
                spoken = extraction.customer_name or extraction.company_name or "that company"
                return self._finalize_completed(
                    session=session,
                    history=history,
                    user_message=user_message,
                    reply_text=f"I couldn't find any company named '{spoken}' in SiteScribe.",
                    extraction=extraction,
                    action_result=ReportActionResult(action="none"),
                    source=source,
                    event_ts=event_ts,
                )

        if customer is None:
            return self._finalize_completed(
                session=session,
                history=history,
                user_message=user_message,
                reply_text="I couldn't locate that company in SiteScribe.",
                extraction=extraction,
                action_result=ReportActionResult(action="none"),
                source=source,
                event_ts=event_ts,
            )

        target_report: Report | None = None
        if forced_report_id is not None:
            target_report = db.get(Report, forced_report_id)
        else:
            reports = (
                db.execute(
                    select(Report)
                    .where(Report.customer_id == customer.id)
                    .order_by(Report.updated_at.desc(), Report.id.desc())
                )
                .scalars()
                .all()
            )
            if not reports:
                return self._finalize_completed(
                    session=session,
                    history=history,
                    user_message=user_message,
                    reply_text=f"There are no reports saved for {customer.name}.",
                    extraction=extraction,
                    action_result=ReportActionResult(
                        action="none",
                        customer_id=customer.id,
                        customer_name=customer.name,
                    ),
                    source=source,
                    event_ts=event_ts,
                )

            if extraction.report_category:
                cat_matches = [r for r in reports if r.category == extraction.report_category]
                if len(cat_matches) == 1:
                    target_report = cat_matches[0]
                elif len(cat_matches) > 1:
                    reports = cat_matches

            if target_report is None:
                if len(reports) == 1:
                    target_report = reports[0]
                else:
                    options = [
                        ClarificationOption(
                            option_id=f"rep:{r.id}",
                            label=r.title,
                            subtitle=f"{r.category} · {r.status}",
                            kind="select_report",
                            payload={"report_id": r.id},
                        )
                        for r in reports[:5]
                    ]
                    clarification = ClarificationPrompt(
                        clarification_id=str(uuid.uuid4()),
                        reason="ambiguous_report",
                        question=f"{customer.name} has {len(reports)} reports. Which report would you like to delete?",
                        options=options,
                    )
                    return self._pause_for_clarification(
                        session=session,
                        history=history,
                        user_message=user_message,
                        extraction=extraction,
                        clarification=clarification,
                        context={
                            "intent_action": "delete_report",
                            "original_transcript": transcript,
                            "extraction": extraction.model_dump(),
                            "customer_id": customer.id,
                            "occurred_at": event_ts.isoformat(),
                            "source": source,
                        },
                        source=source,
                        event_ts=event_ts,
                    )

        if target_report is None:
            return self._finalize_completed(
                session=session,
                history=history,
                user_message=user_message,
                reply_text="That report no longer exists.",
                extraction=extraction,
                action_result=ReportActionResult(action="none"),
                source=source,
                event_ts=event_ts,
            )

        deleted_id = target_report.id
        deleted_title = target_report.title
        if session.active_report_id == deleted_id:
            session.active_report_id = None
        db.delete(target_report)
        db.flush()

        return self._finalize_completed(
            session=session,
            history=history,
            user_message=user_message,
            reply_text=f"Deleted the report '{deleted_title}' for {customer.name}.",
            extraction=extraction,
            action_result=ReportActionResult(
                action="deleted_report",
                report_id=deleted_id,
                report_title=deleted_title,
                customer_id=customer.id,
                customer_name=customer.name,
            ),
            source=source,
            event_ts=event_ts,
        )

    def _execute_clear_workspace(
        self,
        db: Session,
        session: ConversationSession,
        user_message: dict[str, Any],
        extraction: UtteranceExtraction,
        source: str,
        event_ts: datetime,
    ) -> dict[str, Any]:
        """Clear all customers, reports, interactions, tasks, planned activities, and prior chat history."""
        db.execute(delete(Interaction))
        db.execute(delete(Task))
        db.execute(delete(PlannedActivity))
        db.execute(delete(Report))
        db.execute(delete(Customer))
        db.execute(delete(ProcessedRequest))
        db.execute(delete(ConversationSession).where(ConversationSession.id != session.id))

        session.active_customer_id = None
        session.active_report_id = None
        session.pending_clarification = None

        reply_text = (
            "Everything has been cleared — all customers, reports, interactions, tasks, "
            "and planned activities are wiped. You're ready for a fresh day."
        )
        return self._finalize_completed(
            session=session,
            history=[user_message],
            user_message=user_message,
            reply_text=reply_text,
            extraction=extraction,
            action_result=ReportActionResult(
                action="cleared_workspace",
                details={"cleared": True},
            ),
            source=source,
            event_ts=event_ts,
        )

    def _execute_eod_summary(
        self,
        db: Session,
        session: ConversationSession,
        history: list[dict[str, Any]],
        user_message: dict[str, Any],
        extraction: UtteranceExtraction,
        source: str,
        event_ts: datetime,
    ) -> dict[str, Any]:
        target_date = event_ts.date()
        text_low = str(user_message.get("text", "")).lower()
        iso_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text_low)
        if iso_match:
            try:
                target_date = date.fromisoformat(iso_match.group(1))
            except ValueError:
                pass
        elif "yesterday" in text_low:
            target_date = event_ts.date() - timedelta(days=1)

        summary_out = build_daily_summary(db=db, target_date=target_date, ref_now=event_ts)
        return self._finalize_completed(
            session=session,
            history=history,
            user_message=user_message,
            reply_text=summary_out.recommendations.spoken_summary,
            extraction=extraction,
            action_result=ReportActionResult(
                action="summary",
                details={"daily_summary": summary_out.model_dump(mode="json")},
            ),
            source=source,
            event_ts=event_ts,
        )

    def _build_reply_grounding_context(
        self,
        db: Session | None,
        session: ConversationSession,
        action_result: ReportActionResult,
        fallback_reply: str,
        event_ts: datetime,
    ) -> dict[str, Any]:
        """Collect verified report, task, and schedule context from SQLite so the AI composes intelligent replies without hallucinating."""
        ctx: dict[str, Any] = {
            "today_date": event_ts.date().isoformat(),
            "fallback_facts": fallback_reply,
            "action_details": action_result.details,
        }
        if db is None:
            return ctx

        cust_id = action_result.customer_id or session.active_customer_id
        if cust_id is not None:
            cust_obj = db.get(Customer, cust_id)
            if cust_obj is not None:
                ctx["customer"] = {"id": cust_obj.id, "name": cust_obj.name, "status": cust_obj.status}

            reports = (
                db.execute(
                    select(Report)
                    .options(joinedload(Report.interactions))
                    .where(Report.customer_id == cust_id)
                    .order_by(Report.updated_at.desc())
                )
                .unique()
                .scalars()
                .all()
            )
            ctx["customer_reports"] = [
                {
                    "id": r.id,
                    "title": r.title,
                    "category": r.category,
                    "status": r.status,
                    "summary": r.summary,
                    "structured_data": r.structured_data or {},
                    "interaction_count": len(r.interactions),
                    "recent_interactions": [
                        {"channel": i.channel, "summary": i.summary, "occurred_at": i.occurred_at.isoformat()}
                        for i in r.interactions[-3:]
                    ],
                }
                for r in reports
            ]

            open_tasks = (
                db.execute(
                    select(Task)
                    .where(Task.customer_id == cust_id, Task.status.in_(["pending", "in_progress"]))
                    .order_by(Task.due_at.asc().nullslast())
                )
                .scalars()
                .all()
            )
            ctx["customer_open_tasks"] = [
                {
                    "title": t.title,
                    "priority": t.priority,
                    "due_at": t.due_at.isoformat() if t.due_at else None,
                }
                for t in open_tasks
            ]

            cust_acts = (
                db.execute(
                    select(PlannedActivity)
                    .where(PlannedActivity.customer_id == cust_id, PlannedActivity.is_completed.is_(False))
                    .order_by(PlannedActivity.activity_date.asc(), PlannedActivity.activity_time.asc().nullslast())
                )
                .scalars()
                .all()
            )
            ctx["customer_scheduled_activities"] = [
                {
                    "title": a.title,
                    "activity_type": a.activity_type,
                    "date": a.activity_date.isoformat(),
                    "time": a.activity_time.strftime("%H:%M") if a.activity_time else None,
                }
                for a in cust_acts
            ]

        if action_result.action in ("retrieved", "created_task", "scheduled_activity", "completed_task", "none"):
            all_open_tasks = (
                db.execute(
                    select(Task)
                    .options(joinedload(Task.customer))
                    .where(Task.status.in_(["pending", "in_progress"]))
                    .order_by(Task.due_at.asc().nullslast())
                )
                .scalars()
                .all()
            )
            upcoming_acts = (
                db.execute(
                    select(PlannedActivity)
                    .options(joinedload(PlannedActivity.customer))
                    .where(
                        PlannedActivity.is_completed.is_(False),
                        PlannedActivity.activity_date >= event_ts.date(),
                    )
                    .order_by(PlannedActivity.activity_date.asc(), PlannedActivity.activity_time.asc().nullslast())
                )
                .scalars()
                .all()
            )
            today_acts = [a for a in upcoming_acts if a.activity_date == event_ts.date()]
            ctx["verified_database_state"] = {
                "open_tasks_count": len(all_open_tasks),
                "open_tasks": [
                    {
                        "title": t.title,
                        "customer": t.customer.name if t.customer else None,
                        "priority": t.priority,
                        "due_at": t.due_at.isoformat() if t.due_at else None,
                    }
                    for t in all_open_tasks[:10]
                ],
                "upcoming_activities_count": len(upcoming_acts),
                "upcoming_activities": [
                    {
                        "title": a.title,
                        "customer": a.customer.name if a.customer else None,
                        "date": a.activity_date.isoformat(),
                        "time": a.activity_time.strftime("%H:%M") if a.activity_time else None,
                    }
                    for a in upcoming_acts[:10]
                ],
            }
            ctx["todays_schedule"] = [
                {
                    "title": a.title,
                    "customer": a.customer.name if a.customer else None,
                    "time": a.activity_time.strftime("%H:%M") if a.activity_time else None,
                    "completed": a.is_completed,
                }
                for a in today_acts
            ]

        return ctx

    def _finalize_completed(
        self,
        session: ConversationSession,
        history: list[dict[str, Any]],
        user_message: dict[str, Any],
        reply_text: str,
        extraction: UtteranceExtraction,
        action_result: ReportActionResult,
        source: str,
        event_ts: datetime,
        status_override: str = "completed",
    ) -> dict[str, Any]:
        final_reply = reply_text
        if status_override != "cancelled" and self.llm.live_enabled:
            db = object_session(session)
            recent_history = [
                {"role": str(m.get("role", "")), "text": str(m.get("text", ""))}
                for m in history[:-1][-6:]
            ]
            grounding_ctx = self._build_reply_grounding_context(
                db=db,
                session=session,
                action_result=action_result,
                fallback_reply=reply_text,
                event_ts=event_ts,
            )
            final_reply = self.llm.compose_conversational_reply(
                user_utterance=str(user_message.get("text", "")),
                action_result=action_result.model_dump(),
                recent_history=recent_history,
                grounding_context=grounding_ctx,
                fallback_reply=reply_text,
            )

        # Link conversation messages strictly to the corresponding customer & report when applicable
        if action_result.customer_id is not None:
            user_message["customer_id"] = action_result.customer_id
        if action_result.report_id is not None:
            user_message["report_id"] = action_result.report_id
        if action_result.interaction_id is not None:
            user_message["interaction_id"] = action_result.interaction_id

        assistant_message = {
            "id": str(uuid.uuid4()),
            "role": "assistant",
            "source": "Voice" if source == "voice" else "Text",
            "text": final_reply,
            "timestamp": event_ts.isoformat(),
            **({"customer_id": action_result.customer_id} if action_result.customer_id is not None else {}),
            **({"report_id": action_result.report_id} if action_result.report_id is not None else {}),
            **({"interaction_id": action_result.interaction_id} if action_result.interaction_id is not None else {}),
        }
        history.append(assistant_message)
        session.transcript_history = history
        session.updated_at = event_ts

        return {
            "status": status_override,
            "session": self._serialize_session(session),
            "user_message": user_message,
            "assistant_message": assistant_message,
            "extraction": extraction.model_dump(),
            "clarification": None,
            "action_result": action_result.model_dump(),
        }

    def _serialize_session(self, session: ConversationSession) -> dict[str, Any]:
        return {
            "id": session.id,
            "title": session.title,
            "active_customer_id": session.active_customer_id,
            "active_report_id": session.active_report_id,
            "transcript_history": session.transcript_history or [],
            "pending_clarification": session.pending_clarification,
            "status": session.status,
            "created_at": session.created_at.isoformat(),
            "updated_at": session.updated_at.isoformat(),
        }
