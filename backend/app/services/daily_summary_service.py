"""Grounded End-of-Day Summary builder separating database facts from recommendations."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Interaction, PlannedActivity, Report, Task
from app.schemas.daily_summary import (
    ConfirmedFactsOut,
    DailyCustomerVisitedItem,
    DailyInteractionItem,
    DailyOpportunityItem,
    DailyPriorityItem,
    DailyReportSummaryItem,
    DailySummaryOut,
    DailyTaskItem,
    FactSignalItem,
    RecommendationsOut,
)

PRIORITY_RANK_WEIGHT = {"Urgent": 45, "High": 28, "Medium": 14, "Low": 5}


def _collect_signal_list(
    interactions: list[Interaction],
    touched_reports: list[Report],
    inter_key: str,
    report_key: str,
) -> list[FactSignalItem]:
    items: list[FactSignalItem] = []
    seen: set[tuple[str, str]] = set()

    for inter in interactions:
        data = inter.structured_data or {}
        vals = data.get(inter_key) or []
        if isinstance(vals, str):
            vals = [vals]
        for val in vals:
            clean = str(val).strip()
            if clean:
                key = (inter.report.customer.name, clean.lower())
                if key not in seen:
                    seen.add(key)
                    items.append(
                        FactSignalItem(
                            customer_name=inter.report.customer.name,
                            report_title=inter.report.title,
                            text=clean,
                            source=f"Interaction ({inter.channel})",
                        )
                    )

    for rep in touched_reports:
        data = rep.structured_data or {}
        vals = data.get(report_key) or []
        if isinstance(vals, str):
            vals = [vals]
        for val in vals:
            clean = str(val).strip()
            if clean:
                key = (rep.customer.name, clean.lower())
                if key not in seen:
                    seen.add(key)
                    items.append(
                        FactSignalItem(
                            customer_name=rep.customer.name,
                            report_title=rep.title,
                            text=clean,
                            source=f"Report ({rep.category})",
                        )
                    )
    return items


def build_daily_summary(
    db: Session,
    target_date: date | None = None,
    ref_now: datetime | None = None,
) -> DailySummaryOut:
    """Build a strictly grounded 12-part summary for target_date."""
    now_utc = ref_now or datetime.now(timezone.utc)
    ref_date = target_date or now_utc.date()
    day_start = datetime.combine(ref_date, time.min, tzinfo=timezone.utc)
    day_end = day_start + timedelta(days=1)
    tomorrow = ref_date + timedelta(days=1)
    # For overdue checks: compare against current UTC time if today, or end of selected date if historical
    overdue_cutoff = now_utc if ref_date >= now_utc.date() else day_end

    # 1. Actual recorded interactions on target_date (Report updates without Interaction rows are NEVER counted here)
    inter_rows = (
        db.execute(
            select(Interaction)
            .options(joinedload(Interaction.report).joinedload(Report.customer))
            .where(Interaction.occurred_at >= day_start, Interaction.occurred_at < day_end)
            .order_by(Interaction.occurred_at.desc(), Interaction.id.desc())
        )
        .scalars()
        .all()
    )
    interactions_today = [
        DailyInteractionItem(
            id=i.id,
            report_id=i.report_id,
            report_title=i.report.title,
            customer_id=i.report.customer_id,
            customer_name=i.report.customer.name,
            channel=i.channel,
            summary=i.summary,
            original_transcript=i.original_transcript,
            occurred_at=i.occurred_at,
        )
        for i in inter_rows
    ]

    # 2. Customers visited / interacted with on target_date
    today_activities_rows = (
        db.execute(
            select(PlannedActivity)
            .options(joinedload(PlannedActivity.customer))
            .where(PlannedActivity.activity_date == ref_date)
            .order_by(PlannedActivity.activity_time.asc().nullslast(), PlannedActivity.id.asc())
        )
        .scalars()
        .all()
    )
    customer_map: dict[int, DailyCustomerVisitedItem] = {}
    for inter in inter_rows:
        cid = inter.report.customer_id
        entry = customer_map.setdefault(
            cid,
            DailyCustomerVisitedItem(
                customer_id=cid,
                customer_name=inter.report.customer.name,
                touchpoint_channels=[],
                interaction_count=0,
            ),
        )
        entry.interaction_count += 1
        if inter.channel not in entry.touchpoint_channels:
            entry.touchpoint_channels.append(inter.channel)

    for act in today_activities_rows:
        if act.customer_id and act.customer and (act.is_completed or act.activity_type in ("Site Visit", "Meeting")):
            entry = customer_map.setdefault(
                act.customer_id,
                DailyCustomerVisitedItem(
                    customer_id=act.customer_id,
                    customer_name=act.customer.name,
                    touchpoint_channels=[],
                    interaction_count=0,
                ),
            )
            if act.activity_type not in entry.touchpoint_channels:
                entry.touchpoint_channels.append(act.activity_type)

    customers_visited = sorted(customer_map.values(), key=lambda c: (-c.interaction_count, c.customer_name))

    # 3 & 4. Reports newly created vs existing reports updated on target_date
    created_rows = (
        db.execute(
            select(Report)
            .options(joinedload(Report.customer))
            .where(Report.created_at >= day_start, Report.created_at < day_end)
            .order_by(Report.created_at.desc())
        )
        .scalars()
        .all()
    )
    created_ids = {r.id for r in created_rows}

    updated_rows = (
        db.execute(
            select(Report)
            .options(joinedload(Report.customer))
            .where(Report.updated_at >= day_start, Report.updated_at < day_end)
            .order_by(Report.updated_at.desc())
        )
        .scalars()
        .all()
    )
    updated_only = [r for r in updated_rows if r.id not in created_ids]

    reports_created = [
        DailyReportSummaryItem(
            id=r.id,
            customer_id=r.customer_id,
            customer_name=r.customer.name,
            title=r.title,
            category=r.category,
            status=r.status,
            change_type="Created",
            updated_at=r.updated_at,
        )
        for r in created_rows
    ]
    reports_updated = [
        DailyReportSummaryItem(
            id=r.id,
            customer_id=r.customer_id,
            customer_name=r.customer.name,
            title=r.title,
            category=r.category,
            status=r.status,
            change_type="Updated",
            updated_at=r.updated_at,
        )
        for r in updated_only
    ]

    touched_reports = list({r.id: r for r in [*created_rows, *updated_only, *(i.report for i in inter_rows)]}.values())

    # 5, 6, 7, 8. Requirements, objections, competitors, buying signals, commitments from verified DB records
    customer_requirements = _collect_signal_list(inter_rows, touched_reports, "customer_requirements", "requirements")
    objections = _collect_signal_list(inter_rows, touched_reports, "objections", "objections")
    competitor_mentions = _collect_signal_list(inter_rows, touched_reports, "competitor_mentions", "competitors")
    buying_signals = _collect_signal_list(inter_rows, touched_reports, "buying_signals", "buying_signals")
    commitments = _collect_signal_list(inter_rows, touched_reports, "commitments", "commitments")

    opp_rows = (
        db.execute(
            select(Report)
            .options(joinedload(Report.customer))
            .where(
                Report.status.in_(["Open", "In Progress"]),
                Report.category.in_(["Opportunity Update", "Pricing Discussion", "Competitor Intel"]),
            )
            .order_by(Report.updated_at.desc())
            .limit(8)
        )
        .scalars()
        .all()
    )
    opportunities = [
        DailyOpportunityItem(
            report_id=r.id,
            customer_name=r.customer.name,
            title=r.title,
            category=r.category,
            status=r.status,
            summary=r.summary,
            structured_data=r.structured_data or {},
        )
        for r in opp_rows
    ]

    # 9, 10, 11. Tasks completed on target_date, tasks still pending, and overdue tasks
    completed_rows = (
        db.execute(
            select(Task)
            .options(joinedload(Task.customer))
            .where(
                Task.status == "completed",
                Task.completed_at.is_not(None),
                Task.completed_at >= day_start,
                Task.completed_at < day_end,
            )
            .order_by(Task.completed_at.desc())
        )
        .scalars()
        .all()
    )
    tasks_completed = [
        DailyTaskItem(
            id=t.id,
            title=t.title,
            customer_id=t.customer_id,
            customer_name=t.customer.name if t.customer else None,
            report_id=t.report_id,
            priority=t.priority,
            task_type=t.task_type,
            status=t.status,
            due_at=t.due_at,
            completed_at=t.completed_at,
            is_overdue=False,
        )
        for t in completed_rows
    ]

    open_task_rows = (
        db.execute(
            select(Task)
            .options(joinedload(Task.customer))
            .where(Task.status.in_(["pending", "in_progress"]))
            .order_by(Task.due_at.asc().nullslast(), Task.id.desc())
        )
        .scalars()
        .all()
    )
    tasks_pending: list[DailyTaskItem] = []
    overdue_tasks: list[DailyTaskItem] = []
    scored_tasks: list[tuple[int, Task, bool]] = []

    for t in open_task_rows:
        due = t.due_at.replace(tzinfo=timezone.utc) if (t.due_at and t.due_at.tzinfo is None) else t.due_at
        is_overdue = bool(due and due < overdue_cutoff)
        item = DailyTaskItem(
            id=t.id,
            title=t.title,
            customer_id=t.customer_id,
            customer_name=t.customer.name if t.customer else None,
            report_id=t.report_id,
            priority=t.priority,
            task_type=t.task_type,
            status=t.status,
            due_at=t.due_at,
            completed_at=t.completed_at,
            is_overdue=is_overdue,
        )
        tasks_pending.append(item)
        if is_overdue:
            overdue_tasks.append(item)
        score = PRIORITY_RANK_WEIGHT.get(t.priority, 10) + (55 if is_overdue else 0) + (8 if t.customer_id else 0)
        scored_tasks.append((score, t, is_overdue))

    scored_tasks.sort(key=lambda pair: (-pair[0], pair[1].id))

    planned_today = [
        {
            "id": a.id,
            "title": a.title,
            "activity_type": a.activity_type,
            "customer_name": a.customer.name if a.customer else None,
            "activity_date": a.activity_date.isoformat(),
            "activity_time": a.activity_time.strftime("%H:%M") if a.activity_time else None,
            "is_completed": a.is_completed,
        }
        for a in today_activities_rows
    ]

    # 12. Recommended priorities for tomorrow (strictly separated from confirmed facts)
    tomorrow_activities = (
        db.execute(
            select(PlannedActivity)
            .options(joinedload(PlannedActivity.customer))
            .where(PlannedActivity.activity_date == tomorrow, PlannedActivity.is_completed.is_(False))
            .order_by(PlannedActivity.activity_time.asc().nullslast(), PlannedActivity.id.asc())
        )
        .scalars()
        .all()
    )

    priorities: list[DailyPriorityItem] = []
    for idx, (_score, task, is_overdue) in enumerate(scored_tasks[:3], start=1):
        due_lbl = (
            f"Overdue ({task.due_at.strftime('%b %d, %I:%M %p')})"
            if is_overdue and task.due_at
            else (task.due_at.strftime("%b %d, %I:%M %p") if task.due_at else "Pending")
        )
        reason = (
            f"Overdue {task.priority.lower()}-priority {task.task_type.lower()} requiring immediate follow-up."
            if is_overdue
            else f"{task.priority} priority {task.task_type.lower()}"
            + (f" for {task.customer.name}." if task.customer else ".")
        )
        priorities.append(
            DailyPriorityItem(
                rank=idx,
                source_type="task",
                source_id=task.id,
                title=task.title,
                customer_name=task.customer.name if task.customer else None,
                priority=task.priority,
                due_label=due_lbl,
                reason=reason,
            )
        )

    for act in tomorrow_activities[:2]:
        priorities.append(
            DailyPriorityItem(
                rank=len(priorities) + 1,
                source_type="planned_activity",
                source_id=act.id,
                title=act.title,
                customer_name=act.customer.name if act.customer else None,
                priority="High",
                due_label=f"Tomorrow {act.activity_time.strftime('%I:%M %p') if act.activity_time else ''}".strip(),
                reason=f"Scheduled {act.activity_type.lower()} on tomorrow's calendar.",
            )
        )

    top_prio = priorities[0].title if priorities else "Review open accounts"
    cust_highlights = "; ".join(
        f"{c.customer_name} ({c.interaction_count} interaction)" for c in customers_visited[:4]
    )
    spoken = (
        f"Daily summary for {ref_date.isoformat()}. "
        f"Confirmed facts: {len(interactions_today)} customer interactions"
        + (f" across {len(customers_visited)} customers ({cust_highlights})" if customers_visited else "")
        + f", {len(reports_created)} reports created, {len(reports_updated)} updated, "
        f"{len(tasks_completed)} tasks completed, {len(tasks_pending)} pending, and {len(overdue_tasks)} overdue. "
        f"Recommended top priority for tomorrow: {top_prio}."
    )
    narrative = (
        f"On {ref_date.isoformat()}, SiteScribe recorded {len(interactions_today)} verified customer interaction(s) "
        f"involving {len(customers_visited)} customer(s), with {len(reports_created)} new report(s) created and "
        f"{len(reports_updated)} existing report(s) updated."
    )

    confirmed = ConfirmedFactsOut(
        total_customer_interactions=len(interactions_today),
        interactions=interactions_today,
        customers_visited=customers_visited,
        reports_created=reports_created,
        reports_updated=reports_updated,
        customer_requirements=customer_requirements,
        objections=objections,
        competitor_mentions=competitor_mentions,
        buying_signals=buying_signals,
        opportunities_identified=opportunities,
        commitments=commitments,
        tasks_completed=tasks_completed,
        tasks_pending=tasks_pending,
        overdue_tasks=overdue_tasks,
    )
    recs = RecommendationsOut(
        tomorrows_priorities=priorities,
        summary_text=narrative,
        spoken_summary=spoken,
    )

    return DailySummaryOut(
        date=ref_date,
        metrics={
            "interactions_today": len(interactions_today),
            "customers_visited": len(customers_visited),
            "reports_created": len(reports_created),
            "reports_updated": len(reports_updated),
            "tasks_completed": len(tasks_completed),
            "pending_followups": len(tasks_pending),
            "overdue_tasks": len(overdue_tasks),
            "planned_activities_today": len(planned_today),
        },
        planned_activities_today=planned_today,
        confirmed_facts=confirmed,
        recommendations=recs,
    )
