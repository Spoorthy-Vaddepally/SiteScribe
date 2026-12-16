"""Personal Work Assistant service grounded strictly in SQLAlchemy database queries."""

from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta, timezone
from difflib import SequenceMatcher
import re
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Customer, Interaction, PlannedActivity, Report, Task
from app.schemas.ai import (
    ClarificationOption,
    ClarificationPrompt,
    ReportActionResult,
    UtteranceExtraction,
)


PRIORITY_WEIGHT = {"Urgent": 45.0, "High": 28.0, "Medium": 14.0, "Low": 5.0}
TYPE_WEIGHT = {"Deadline": 12.0, "Appointment": 9.0, "Demo": 8.0, "Call": 7.0, "Follow-up": 6.0}
WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


def parse_deadline_or_schedule(
    text: str,
    ref_now: datetime | None = None,
) -> tuple[date | None, time | None, datetime | None]:
    """Parse explicit date/time phrases from text without inventing unstated dates."""
    if not text or not text.strip():
        return None, None, None

    now = ref_now or datetime.now(timezone.utc)
    lower = re.sub(r"\b([ap])\.m\.?", r"\1m", text.strip().lower(), flags=re.I)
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
    elif "next month" in lower:
        year = now.year + (1 if now.month == 12 else 0)
        month = 1 if now.month == 12 else now.month + 1
        max_day = calendar.monthrange(year, month)[1]
        target_date = date(year, month, min(now.day, max_day))
    else:
        for name, wd in WEEKDAYS.items():
            if re.search(rf"\b{name}\b", lower):
                delta = (wd - now.weekday()) % 7
                if delta == 0 or f"next {name}" in lower:
                    delta = delta or 7
                target_date = now.date() + timedelta(days=delta)
                break
        if target_date is None:
            m_date = re.search(
                r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
                r"jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+(\d{1,2})\b",
                lower,
            )
            if m_date:
                month_num = MONTHS[m_date.group(1)]
                day_num = int(m_date.group(2))
                try:
                    cand = date(now.year, month_num, day_num)
                    if cand < now.date():
                        cand = date(now.year + 1, month_num, day_num)
                    target_date = cand
                except ValueError:
                    target_date = None

    # If an explicit clock time is stated (e.g. "at 10:00 am" or "by 5:00 pm") with no day name, assume today
    tm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", lower)
    has_clock_time = bool(tm and ("at " in lower or "by " in lower or tm.group(3) or tm.group(2)))
    if target_date is None:
        if has_clock_time:
            target_date = now.date()
        else:
            return None, None, None

    parsed_time: time | None = None
    if has_clock_time and tm:
        h = int(tm.group(1))
        m = int(tm.group(2) or 0)
        ampm = tm.group(3)
        if ampm == "pm" and h < 12:
            h += 12
        elif ampm == "am" and h == 12:
            h = 0
        if 0 <= h <= 23 and 0 <= m <= 59:
            parsed_time = time(h, m)
    elif "evening" in lower:
        parsed_time = time(18, 0)
    elif "afternoon" in lower:
        parsed_time = time(14, 0)
    elif "morning" in lower:
        parsed_time = time(9, 0)

    combined = datetime.combine(target_date, parsed_time or time(17, 0), tzinfo=timezone.utc)
    return target_date, parsed_time, combined


def _fmt_time(t: time | None) -> str:
    if t is None:
        return "unscheduled time"
    return t.strftime("%I:%M %p").lstrip("0")


def _fmt_dt(dt: datetime | None) -> str:
    if dt is None:
        return "no deadline"
    return dt.strftime("%b %d at %I:%M %p").replace(" 0", " ")


def _match_customer_by_text(db: Session, text: str, name_hint: str | None) -> Customer | None:
    customers = db.execute(select(Customer).order_by(Customer.name.asc())).scalars().all()
    if name_hint:
        hint_low = name_hint.strip().lower()
        exact = [c for c in customers if c.name.lower() == hint_low]
        if len(exact) == 1:
            return exact[0]
        sub = [c for c in customers if hint_low in c.name.lower()]
        if len(sub) == 1:
            return sub[0]

    lower = text.lower()
    for c in sorted(customers, key=lambda item: len(item.name), reverse=True):
        if c.name.lower() in lower:
            return c
    return None


class WorkAssistantService:
    """Answers personal work queries and executes task/schedule updates strictly from SQLite."""

    def handle_query(
        self,
        db: Session,
        transcript: str,
        extraction: UtteranceExtraction,
        ref_now: datetime,
    ) -> tuple[str, ReportActionResult]:
        lower = transcript.strip().lower()
        today = ref_now.date()
        cust = _match_customer_by_text(db, transcript, extraction.customer_name)

        # Check explicit decline of follow-up task before searching reports
        if extraction.interaction_summary == "Declined creating a follow-up task.":
            scope = f" for {cust.name}" if cust else ""
            return (
                f"Got it — I won't add any follow-up task{scope}.",
                ReportActionResult(action="none", customer_id=cust.id if cust else None),
            )

        # 1. "What should I do next?" -> Next action recommendation with clear rationale
        if any(
            kw in lower
            for kw in (
                "what should i do next",
                "what do i do next",
                "what's next",
                "whats next",
                "next action",
                "recommend",
                "top priority",
            )
        ):
            return self._recommend_next_action(db, ref_now)

        # 2. "What do I have planned today?" / "What did I plan for today?" -> Today's schedule (PlannedActivity) distinguished from tasks
        if any(
            kw in lower
            for kw in (
                "planned today", "plans for today", "plan for today", "did i plan", "i did plan",
                "schedule today", "on my calendar today", "today's schedule", "appointments today",
            )
        ) or ("today" in lower and any(w in lower for w in ("plan", "plans", "planned", "schedule", "scheduled", "activities", "meetings", "calendar"))):
            return self._get_todays_schedule(db, today)

        # 3. Upcoming activity retrieval
        if any(
            kw in lower
            for kw in ("upcoming", "coming up", "planned tomorrow", "schedule this week", "next meetings", "future activities")
        ):
            return self._get_upcoming_activities(db, today)

        # 4. "Which customers need follow-up?" / Commitments retrieval
        if any(
            kw in lower
            for kw in ("need follow-up", "need follow up", "needs follow-up", "needs follow up", "commitments", "promised", "follow-ups", "follow ups")
        ):
            return self._get_followups_and_commitments(db, cust)

        # 5. "What is pending with ABC?" or general pending/overdue tasks
        if any(kw in lower for kw in ("pending", "overdue", "tasks", "to-do", "todo", "due")):
            return self._get_pending_and_overdue(db, cust, ref_now)

        # 6. Previous interaction / meeting retrieval ("What happened in my previous meeting with XYZ?")
        if cust is not None and any(
            kw in lower
            for kw in ("previous meeting", "last meeting", "last call", "happened", "previous interaction", "spoke with", "met with")
        ):
            return self._get_previous_interactions(db, cust, lower)

        # 7. Customer-specific report retrieval
        if cust is not None:
            return self._get_customer_reports(db, cust)

        # Fallback: keyword search across reports/interactions
        if extraction.customer_name:
            return (
                f"I could not find any customer named '{extraction.customer_name}' in SiteScribe.",
                ReportActionResult(action="retrieved", details={"found": False}),
            )

        return self._keyword_search_reports(db, transcript)

    def _get_todays_schedule(self, db: Session, today: date) -> tuple[str, ReportActionResult]:
        activities = (
            db.execute(
                select(PlannedActivity)
                .options(joinedload(PlannedActivity.customer))
                .where(PlannedActivity.activity_date == today)
                .order_by(PlannedActivity.activity_time.asc().nullslast(), PlannedActivity.id.asc())
            )
            .scalars()
            .all()
        )
        pending_tasks_count = len(
            db.execute(select(Task).where(Task.status.in_(["pending", "in_progress"]))).scalars().all()
        )

        if not activities:
            if pending_tasks_count == 0:
                msg = (
                    "You have no scheduled activities or pending tasks planned for today yet. "
                    "Would you like to add your schedule?"
                )
            else:
                msg = (
                    f"You have no scheduled activities on your calendar for today ({today.isoformat()}), "
                    f"though you do have {pending_tasks_count} pending task(s) in your queue."
                )
            return msg, ReportActionResult(action="retrieved", details={"activities_today": 0})

        parts = []
        for a in activities:
            cust_part = f" with {a.customer.name}" if a.customer else ""
            status_part = "completed" if a.is_completed else "scheduled"
            parts.append(f"{_fmt_time(a.activity_time)}: {a.title}{cust_part} ({status_part})")

        task_tail = f" Separately, you have {pending_tasks_count} pending task(s)." if pending_tasks_count > 0 else ""
        msg = f"Here are your scheduled activities for today ({len(activities)}): " + "; ".join(parts) + "." + task_tail
        return msg, ReportActionResult(
            action="retrieved",
            details={"scheduled_activities": [a.id for a in activities], "pending_tasks_count": pending_tasks_count},
        )

    def _get_upcoming_activities(self, db: Session, today: date) -> tuple[str, ReportActionResult]:
        activities = (
            db.execute(
                select(PlannedActivity)
                .options(joinedload(PlannedActivity.customer))
                .where(PlannedActivity.activity_date > today, PlannedActivity.is_completed.is_(False))
                .order_by(PlannedActivity.activity_date.asc(), PlannedActivity.activity_time.asc().nullslast())
                .limit(6)
            )
            .scalars()
            .all()
        )
        if not activities:
            return (
                "You have no upcoming scheduled activities after today.",
                ReportActionResult(action="retrieved", details={"upcoming_count": 0}),
            )

        summary = "; ".join(
            f"{a.activity_date.isoformat()} at {_fmt_time(a.activity_time)}: {a.title}"
            + (f" ({a.customer.name})" if a.customer else "")
            for a in activities[:4]
        )
        return (
            f"You have {len(activities)} upcoming scheduled activity(ies): {summary}.",
            ReportActionResult(action="retrieved", details={"upcoming_ids": [a.id for a in activities]}),
        )

    def _get_pending_and_overdue(
        self,
        db: Session,
        cust: Customer | None,
        ref_now: datetime,
    ) -> tuple[str, ReportActionResult]:
        stmt = (
            select(Task)
            .options(joinedload(Task.customer), joinedload(Task.report))
            .where(Task.status.in_(["pending", "in_progress"]))
        )
        if cust is not None:
            stmt = stmt.where(Task.customer_id == cust.id)
        tasks = db.execute(stmt.order_by(Task.due_at.asc().nullslast(), Task.id.asc())).scalars().all()

        overdue: list[Task] = []
        for t in tasks:
            if t.due_at:
                due = t.due_at if t.due_at.tzinfo else t.due_at.replace(tzinfo=timezone.utc)
                if due < ref_now:
                    overdue.append(t)

        # Also check scheduled activities for the customer so we clearly distinguish them
        scheduled_note = ""
        if cust is not None:
            acts = (
                db.execute(
                    select(PlannedActivity)
                    .where(PlannedActivity.customer_id == cust.id, PlannedActivity.is_completed.is_(False))
                    .order_by(PlannedActivity.activity_date.asc())
                )
                .scalars()
                .all()
            )
            if acts:
                scheduled_note = (
                    f" Scheduled activities with {cust.name} ({len(acts)}): "
                    + "; ".join(f"{a.title} on {a.activity_date.isoformat()}" for a in acts[:3])
                    + "."
                )

        if not tasks and not scheduled_note:
            scope = f" with {cust.name}" if cust else ""
            return (
                f"You have no pending tasks{scope}.",
                ReportActionResult(action="retrieved", customer_id=cust.id if cust else None),
            )

        scope_lbl = f" for {cust.name}" if cust else ""
        if not tasks:
            return (
                f"You have no pending tasks{scope_lbl}.{scheduled_note}".strip(),
                ReportActionResult(action="retrieved", customer_id=cust.id if cust else None),
            )

        items_text = "; ".join(
            f"{t.title} ({t.priority}"
            + (", overdue" if t in overdue else f", due {_fmt_dt(t.due_at)}")
            + (f", {t.customer.name}" if (t.customer and cust is None) else "")
            + ")"
            for t in tasks[:4]
        )
        msg = (
            f"You have {len(tasks)} pending task(s){scope_lbl} ({len(overdue)} overdue): {items_text}.{scheduled_note}"
        )
        return msg, ReportActionResult(
            action="retrieved",
            customer_id=cust.id if cust else None,
            customer_name=cust.name if cust else None,
            details={"pending_count": len(tasks), "overdue_count": len(overdue)},
        )

    def _recommend_next_action(self, db: Session, ref_now: datetime) -> tuple[str, ReportActionResult]:
        open_tasks = (
            db.execute(
                select(Task)
                .options(joinedload(Task.customer), joinedload(Task.report))
                .where(Task.status.in_(["pending", "in_progress"]))
            )
            .scalars()
            .all()
        )
        upcoming_appointments = (
            db.execute(
                select(PlannedActivity)
                .options(joinedload(PlannedActivity.customer))
                .where(
                    PlannedActivity.is_completed.is_(False),
                    PlannedActivity.activity_date >= ref_now.date(),
                    PlannedActivity.activity_date <= ref_now.date() + timedelta(days=1),
                )
            )
            .scalars()
            .all()
        )

        if not open_tasks and not upcoming_appointments:
            return (
                "You have no pending tasks or upcoming appointments scheduled.",
                ReportActionResult(action="retrieved"),
            )

        candidates: list[tuple[float, str, ReportActionResult]] = []

        for task in open_tasks:
            score = PRIORITY_WEIGHT.get(task.priority, 10.0) + TYPE_WEIGHT.get(task.task_type, 4.0)
            reasons = [f"it is {task.priority} priority ({task.task_type})"]

            if task.due_at:
                due = task.due_at if task.due_at.tzinfo else task.due_at.replace(tzinfo=timezone.utc)
                hours_left = (due - ref_now).total_seconds() / 3600.0
                if hours_left < 0:
                    score += 60.0 + min(abs(hours_left), 72.0) * 0.5
                    reasons.append("it is overdue")
                elif hours_left <= 4:
                    score += 35.0
                    reasons.append("it is due within 4 hours")
                elif hours_left <= 24:
                    score += 20.0
                    reasons.append("it is due within 24 hours")

            if task.customer:
                score += 8.0
                reasons.append(f"it impacts {task.customer.name}")
            if task.report:
                score += 6.0
                reasons.append(f"it is tied to '{task.report.title}'")

            cust_part = f" for {task.customer.name}" if task.customer else ""
            rationale = ", ".join(reasons)
            msg = f"Recommended next action: '{task.title}'{cust_part}. Why: {rationale}."
            candidates.append(
                (
                    score,
                    msg,
                    ReportActionResult(
                        action="retrieved",
                        task_id=task.id,
                        customer_id=task.customer_id,
                        customer_name=task.customer.name if task.customer else None,
                        details={"score": round(score, 2), "rationale": rationale, "kind": "task"},
                    ),
                )
            )

        for act in upcoming_appointments:
            act_dt = datetime.combine(
                act.activity_date, act.activity_time or time(17, 0), tzinfo=timezone.utc
            )
            hours_until = (act_dt - ref_now).total_seconds() / 3600.0
            score = 22.0
            reasons = [f"scheduled {act.activity_type.lower()}"]

            if -0.5 <= hours_until <= 2.0:
                score += 75.0
                reasons.append("starts within 2 hours" if hours_until >= 0 else "in progress now")
            elif 2.0 < hours_until <= 6.0:
                score += 36.0
                reasons.append("scheduled later today")
            elif act.activity_date == ref_now.date():
                score += 20.0
                reasons.append("on today's calendar")

            if act.customer:
                score += 8.0
                reasons.append(f"with {act.customer.name}")

            cust_part = f" with {act.customer.name}" if act.customer else ""
            rationale = ", ".join(reasons)
            msg = f"Recommended next action: '{act.title}'{cust_part} at {_fmt_time(act.activity_time)}. Why: {rationale}."
            candidates.append(
                (
                    score,
                    msg,
                    ReportActionResult(
                        action="retrieved",
                        activity_id=act.id,
                        customer_id=act.customer_id,
                        customer_name=act.customer.name if act.customer else None,
                        details={"score": round(score, 2), "rationale": rationale, "kind": "appointment"},
                    ),
                )
            )

        candidates.sort(key=lambda item: -item[0])
        _, best_msg, best_res = candidates[0]
        if best_res.task_id is not None and upcoming_appointments:
            next_act = next(
                (a for a in upcoming_appointments if a.activity_date > ref_now.date()),
                upcoming_appointments[0],
            )
            if next_act.id != best_res.activity_id:
                when_lbl = "tomorrow" if next_act.activity_date > ref_now.date() else "today"
                best_msg += f" You also have '{next_act.title}' scheduled for {when_lbl}."
        return best_msg, best_res

    def _get_previous_interactions(
        self,
        db: Session,
        cust: Customer,
        lower_query: str,
    ) -> tuple[str, ReportActionResult]:
        rows = (
            db.execute(
                select(Interaction)
                .join(Report)
                .options(joinedload(Interaction.report))
                .where(Report.customer_id == cust.id)
                .order_by(Interaction.occurred_at.desc(), Interaction.id.desc())
            )
            .scalars()
            .all()
        )
        if not rows:
            return (
                f"There are no recorded interactions with {cust.name} yet.",
                ReportActionResult(action="retrieved", customer_id=cust.id, customer_name=cust.name),
            )

        filtered = rows
        if "meeting" in lower_query:
            meeting_rows = [r for r in rows if r.channel.lower() == "meeting"]
            if meeting_rows:
                filtered = meeting_rows
        elif "call" in lower_query:
            call_rows = [r for r in rows if r.channel.lower() == "call"]
            if call_rows:
                filtered = call_rows

        latest = filtered[0]
        msg = (
            f"In your latest {latest.channel.lower()} with {cust.name} ({_fmt_dt(latest.occurred_at)}, "
            f"report '{latest.report.title}'): {latest.summary or latest.original_transcript}"
        )
        return msg, ReportActionResult(
            action="retrieved",
            customer_id=cust.id,
            customer_name=cust.name,
            report_id=latest.report_id,
            interaction_id=latest.id,
        )

    def _get_customer_reports(self, db: Session, cust: Customer) -> tuple[str, ReportActionResult]:
        reports = (
            db.execute(
                select(Report)
                .where(Report.customer_id == cust.id)
                .order_by(Report.updated_at.desc())
            )
            .scalars()
            .all()
        )
        open_tasks = (
            db.execute(
                select(Task)
                .where(Task.customer_id == cust.id, Task.status.in_(["pending", "in_progress"]))
                .order_by(Task.due_at.asc().nullslast())
            )
            .scalars()
            .all()
        )
        if not reports and not open_tasks:
            return (
                f"{cust.name} currently has no customer reports or tasks in SiteScribe.",
                ReportActionResult(action="retrieved", customer_id=cust.id, customer_name=cust.name),
            )

        parts = [f"{r.summary}" for r in reports[:2] if r.summary]
        if open_tasks:
            task_notes = "; ".join(
                f"{t.title}" + (f" (due {_fmt_dt(t.due_at)})" if t.due_at else "")
                for t in open_tasks[:3]
            )
            parts.append(f"Open follow-up task(s): {task_notes}.")

        return (
            " ".join(parts) or f"{cust.name} has {len(reports)} report(s).",
            ReportActionResult(
                action="retrieved",
                customer_id=cust.id,
                customer_name=cust.name,
                report_id=reports[0].id if reports else None,
            ),
        )

    def _get_followups_and_commitments(
        self,
        db: Session,
        cust: Customer | None,
    ) -> tuple[str, ReportActionResult]:
        stmt = (
            select(Task)
            .options(joinedload(Task.customer))
            .where(Task.status.in_(["pending", "in_progress"]))
        )
        if cust is not None:
            stmt = stmt.where(Task.customer_id == cust.id)
        pending_tasks = db.execute(stmt.order_by(Task.due_at.asc().nullslast())).scalars().all()

        rep_stmt = select(Report).options(joinedload(Report.customer)).where(Report.status != "Resolved")
        if cust is not None:
            rep_stmt = rep_stmt.where(Report.customer_id == cust.id)
        reports = db.execute(rep_stmt).scalars().all()

        customer_needs: dict[str, list[str]] = {}
        for t in pending_tasks:
            cname = t.customer.name if t.customer else "General"
            customer_needs.setdefault(cname, []).append(f"Task: {t.title}")

        for r in reports:
            data = r.structured_data or {}
            commitments = data.get("commitments") or []
            follow_ups = data.get("follow_up_actions") or []
            for item in [*commitments, *follow_ups]:
                customer_needs.setdefault(r.customer.name, []).append(f"Commitment: {item}")

        if not customer_needs:
            return (
                "No customers currently have open follow-ups or commitments recorded.",
                ReportActionResult(action="retrieved"),
            )

        summary = "; ".join(f"{cname} ({'; '.join(items[:2])})" for cname, items in list(customer_needs.items())[:5])
        return (
            f"Customers needing follow-up ({len(customer_needs)}): {summary}.",
            ReportActionResult(action="retrieved", details={"customer_count": len(customer_needs)}),
        )

    def _keyword_search_reports(self, db: Session, transcript: str) -> tuple[str, ReportActionResult]:
        tokens = [w for w in re.findall(r"[a-zA-Z0-9]{4,}", transcript.lower())]
        if tokens:
            rows = (
                db.execute(
                    select(Report)
                    .options(joinedload(Report.customer))
                    .where(Report.summary.ilike(f"%{tokens[0]}%") | Report.title.ilike(f"%{tokens[0]}%"))
                    .limit(3)
                )
                .scalars()
                .all()
            )
            if rows:
                text = "; ".join(f"{r.customer.name} — {r.title}: {r.summary[:120]}" for r in rows)
                return f"Matching records: {text}", ReportActionResult(action="retrieved", report_id=rows[0].id)

        return (
            "I could not find any matching customer, schedule, or task records in SiteScribe.",
            ReportActionResult(action="retrieved", details={"found": False}),
        )

    def find_tasks_for_completion(
        self,
        db: Session,
        transcript: str,
        extraction: UtteranceExtraction,
    ) -> tuple[str, Task | None, list[Task], ClarificationPrompt | None]:
        """Match pending tasks for completion; ask clarification when multiple tasks match."""
        open_tasks = (
            db.execute(
                select(Task)
                .options(joinedload(Task.customer))
                .where(Task.status.in_(["pending", "in_progress"]))
            )
            .scalars()
            .all()
        )
        if not open_tasks:
            return "none", None, [], None

        cust = _match_customer_by_text(db, transcript, extraction.customer_name)
        lower = transcript.lower()
        stop = {
            "mark", "complete", "completed", "finish", "finished", "task", "the", "this",
            "that", "done", "please", "with", "for", "and", "quote",
        }
        query_words = {w for w in re.findall(r"[a-z0-9]{3,}", lower) if w not in stop}
        # Include "quote" / "quotation" normalization so "quotation" matches "quote"
        if "quotation" in lower or "quote" in lower:
            query_words.add("quote")

        scored: list[tuple[float, Task]] = []
        for task in open_tasks:
            if cust and task.customer_id != cust.id:
                continue
            t_low = task.title.lower()
            t_words = set(re.findall(r"[a-z0-9]{3,}", t_low))
            if "quotation" in t_low:
                t_words.add("quote")
            overlap = len(query_words & t_words)
            sim = SequenceMatcher(None, t_low, lower).ratio()
            score = overlap * 0.4 + sim
            if overlap > 0 or sim >= 0.42 or (cust is not None and task.customer_id == cust.id):
                scored.append((score, task))

        if not scored and cust is not None:
            # Retry without customer filter if nothing matched inside customer
            return "none", None, [], None

        scored.sort(key=lambda item: (-item[0], item[1].id))
        if not scored:
            return "none", None, [], None

        if len(scored) == 1:
            return "matched", scored[0][1], [scored[0][1]], None

        # Check if top two are close / share the matched keyword -> ambiguous!
        top_score, top_task = scored[0]
        second_score, _ = scored[1]
        if top_score - second_score >= 0.35:
            return "matched", top_task, [t for _, t in scored], None

        candidates = [t for _, t in scored[:4]]
        options = [
            ClarificationOption(
                option_id=f"task:{t.id}",
                label=t.title,
                subtitle=(f"{t.customer.name} · " if t.customer else "") + f"{t.priority} · {_fmt_dt(t.due_at)}",
                kind="select_task",
                payload={"task_id": t.id},
            )
            for t in candidates
        ]
        clar = ClarificationPrompt(
            clarification_id=str(uuid.uuid4()),
            reason="ambiguous_task",
            question=f"Multiple pending tasks match that request. Which task should I mark completed?",
            options=options,
        )
        return "ambiguous", None, candidates, clar

    def update_task_deadline(
        self,
        db: Session,
        transcript: str,
        extraction: UtteranceExtraction,
        ref_now: datetime,
    ) -> tuple[str, ReportActionResult]:
        _, _, new_due = parse_deadline_or_schedule(transcript, ref_now=ref_now)
        if new_due is None:
            return (
                "Please specify the new date or time for that deadline so I don't guess.",
                ReportActionResult(action="none"),
            )

        open_tasks = (
            db.execute(
                select(Task)
                .options(joinedload(Task.customer))
                .where(Task.status.in_(["pending", "in_progress"]))
            )
            .scalars()
            .all()
        )
        cust = _match_customer_by_text(db, transcript, extraction.customer_name)
        lower = transcript.lower()
        best: Task | None = None
        best_score = 0.0
        for t in open_tasks:
            if cust and t.customer_id != cust.id:
                continue
            words = {w for w in re.findall(r"[a-z0-9]{4,}", t.title.lower())}
            hits = sum(1 for w in words if w in lower)
            sc = hits + (0.5 if cust and t.customer_id == cust.id else 0.0)
            if sc > best_score:
                best_score = sc
                best = t

        if best is None:
            return (
                "I could not find a matching pending task to update its deadline.",
                ReportActionResult(action="none"),
            )

        best.due_at = new_due
        best.updated_at = ref_now
        return (
            f"Updated deadline for '{best.title}' to {_fmt_dt(new_due)}.",
            ReportActionResult(action="updated_deadline", task_id=best.id, customer_id=best.customer_id),
        )
