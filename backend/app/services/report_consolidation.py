"""Consolidated single-report-per-customer service, DB migration, and conversation linking."""

from __future__ import annotations

import copy
from datetime import datetime
import re
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.orm.attributes import flag_modified

from app.models import (
    ConversationSession,
    Customer,
    Interaction,
    PlannedActivity,
    Report,
    Task,
    utcnow,
)

DETAIL_SECTION_KEYS = (
    "company_information",
    "business_requirements",
    "current_problems",
    "product_interests",
    "integration_requirements",
    "budget_pricing",
    "competitors",
    "objections",
    "buying_signals_timeline",
    "commitments_next_steps",
)


def _as_list(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, list):
        return [str(v).strip() for v in val if str(v).strip()]
    txt = str(val).strip()
    return [txt] if txt else []


def _dedupe_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        clean = raw.strip()
        if not clean:
            continue
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def normalize_structured_data(
    raw_data: dict[str, Any] | None,
    customer: Customer | None = None,
) -> dict[str, Any]:
    """Normalize arbitrary/legacy structured_data into clean consolidated Customer Details sections."""
    data = dict(raw_data or {})

    company_info = _as_list(data.get("company_information"))
    if customer:
        if customer.company and customer.company.lower() != customer.name.lower():
            company_info.append(f"Company: {customer.company}")
        if customer.segment:
            company_info.append(f"Segment: {customer.segment}")
        if customer.contact_name:
            role = f" ({customer.contact_role})" if customer.contact_role else ""
            company_info.append(f"Contact: {customer.contact_name}{role}")
    if data.get("store_count"):
        company_info.append(f"Operates ~{data['store_count']} stores")
    if data.get("current_system"):
        company_info.append(f"Current system: {data['current_system']}")
    if data.get("seats"):
        company_info.append(f"Seats: {data['seats']}")

    business_reqs: list[str] = []
    product_interests = _as_list(data.get("product_interests"))
    integration_reqs = _as_list(data.get("integration_requirements"))
    budget_pricing = _as_list(data.get("budget_pricing"))
    current_problems = _as_list(data.get("current_problems")) + _as_list(data.get("pain_points"))
    competitors = _as_list(data.get("competitors")) + _as_list(data.get("competitor_mentions"))
    objections = _as_list(data.get("objections"))
    buying_timeline = _as_list(data.get("buying_signals_timeline"))
    commitments_steps = _as_list(data.get("commitments_next_steps"))

    if data.get("deal_value"):
        budget_pricing.append(f"Deal value: {data['deal_value']}")
    if data.get("discount"):
        budget_pricing.append(f"Discount: {data['discount']}")
    if data.get("billing"):
        budget_pricing.append(f"Billing: {data['billing']}")
    if data.get("blocker"):
        objections.append(f"Blocker: {data['blocker']}")

    # Classify general requirement phrases cleanly without inventing details
    raw_reqs = (
        _as_list(data.get("business_requirements"))
        + _as_list(data.get("requirements"))
        + _as_list(data.get("customer_requirements"))
    )
    for req in raw_reqs:
        rl = req.lower()
        if any(k in rl for k in ("integrat", "billing system", "sap", "erp", "api", "crm")):
            integration_reqs.append(req)
        elif any(k in rl for k in ("discount", "budget", "price", "pricing", "cost", "seat", "billing")):
            budget_pricing.append(req)
        elif any(k in rl for k in ("alert", "low-stock", "low stock", "enterprise", "basic package", "analytics", "inventory tracking")):
            product_interests.append(req)
            business_reqs.append(req)
        else:
            business_reqs.append(req)

    # Buying signals + deadlines
    for sig in _as_list(data.get("buying_signals")):
        sl = sig.lower()
        if any(k in sl for k in ("interested in", "enterprise", "basic package", "pilot", "demonstration", "alerts")):
            product_interests.append(sig)
        buying_timeline.append(sig)
    for dl in _as_list(data.get("deadlines")):
        buying_timeline.append(f"Timeline: {dl}" if not dl.lower().startswith("timeline:") else dl)

    # Commitments + follow-up actions
    commitments_steps.extend(_as_list(data.get("commitments")))
    commitments_steps.extend(_as_list(data.get("follow_up_actions")))

    normalized: dict[str, Any] = {}
    section_values = {
        "company_information": _dedupe_preserve(company_info),
        "business_requirements": _dedupe_preserve(business_reqs),
        "current_problems": _dedupe_preserve(current_problems),
        "product_interests": _dedupe_preserve(product_interests),
        "integration_requirements": _dedupe_preserve(integration_reqs),
        "budget_pricing": _dedupe_preserve(budget_pricing),
        "competitors": _dedupe_preserve(competitors),
        "objections": _dedupe_preserve(objections),
        "buying_signals_timeline": _dedupe_preserve(buying_timeline),
        "commitments_next_steps": _dedupe_preserve(commitments_steps),
    }
    for k, vals in section_values.items():
        if vals:
            normalized[k] = vals

    # Keep canonical flat keys for daily_summary_service & existing tests
    for legacy_key in ("requirements", "objections", "competitors", "buying_signals", "commitments", "follow_up_actions", "deadlines"):
        vals = _dedupe_preserve(_as_list(data.get(legacy_key)) + _as_list(data.get("customer_requirements") if legacy_key == "requirements" else None))
        if vals:
            normalized[legacy_key] = vals

    # Preserve simple numeric/scalar attributes if already present (e.g., seats, hub)
    for scalar_key in ("seats", "hub", "store_count", "current_system"):
        if data.get(scalar_key) is not None:
            normalized[scalar_key] = data[scalar_key]

    return normalized


def merge_structured_data(
    existing: dict[str, Any] | None,
    incoming: dict[str, Any] | None,
    customer: Customer | None = None,
) -> dict[str, Any]:
    """Merge existing and incoming structured_data cleanly without losing any prior facts."""
    base = dict(existing or {})
    inc = dict(incoming or {})
    merged: dict[str, Any] = {}

    all_keys = set(base.keys()) | set(inc.keys())
    for k in all_keys:
        if k in ("intent", "customer_name", "company_name", "report_category", "interaction_summary", "missing_information", "confidence", "category"):
            continue
        bv = base.get(k)
        iv = inc.get(k)
        if isinstance(bv, list) or isinstance(iv, list):
            merged[k] = _dedupe_preserve(_as_list(bv) + _as_list(iv))
        elif iv is not None:
            merged[k] = iv
        elif bv is not None:
            merged[k] = bv

    return normalize_structured_data(merged, customer=customer)


def build_consolidated_fallback_summary(
    customer_name: str,
    existing_summaries: list[str],
    interactions: list[Interaction],
    merged_structured: dict[str, Any],
) -> str:
    """Build a crisp, comprehensive summary preserving all historical facts without duplication."""
    clauses: list[str] = []
    # Preserve distinct prior summary sentences first if helpful, or synthesize cleanly from structured sections + interactions
    for raw_sum in existing_summaries:
        for sent in re.split(r"(?<=[.!?])\s+", raw_sum.strip()):
            s = sent.strip()
            if s and s.lower() not in {c.lower() for c in clauses}:
                clauses.append(s)

    for inter in interactions:
        summ = (inter.summary or "").strip()
        if not summ:
            continue
        # Only append interaction summary if its key facts aren't already reflected in existing clauses
        tokens = {w for w in re.findall(r"[a-z0-9]{4,}", summ.lower())}
        existing_tokens = {w for c in clauses for w in re.findall(r"[a-z0-9]{4,}", c.lower())}
        novel_tokens = tokens - existing_tokens
        if not clauses or len(novel_tokens) >= 2:
            if not summ.endswith((".", "!", "?")):
                summ += "."
            clauses.append(summ)

    if clauses:
        return " ".join(clauses)

    # Structured fallback if no prose existed
    parts: list[str] = [f"{customer_name} consolidated customer report."]
    if merged_structured.get("product_interests"):
        parts.append("Product interests: " + "; ".join(merged_structured["product_interests"]) + ".")
    if merged_structured.get("business_requirements"):
        parts.append("Requirements: " + "; ".join(merged_structured["business_requirements"]) + ".")
    if merged_structured.get("integration_requirements"):
        parts.append("Integrations: " + "; ".join(merged_structured["integration_requirements"]) + ".")
    if merged_structured.get("objections"):
        parts.append("Concerns: " + "; ".join(merged_structured["objections"]) + ".")
    if merged_structured.get("buying_signals_timeline"):
        parts.append("Signals & timeline: " + "; ".join(merged_structured["buying_signals_timeline"]) + ".")
    return " ".join(parts)


def consolidate_duplicate_reports(db: Session) -> int:
    """Consolidate any customer with multiple reports into one primary report, preserving all data."""
    customers = db.execute(select(Customer).order_by(Customer.id.asc())).scalars().all()
    merged_count = 0

    for cust in customers:
        reports = (
            db.execute(
                select(Report)
                .options(joinedload(Report.interactions))
                .where(Report.customer_id == cust.id)
                .order_by(Report.created_at.asc(), Report.id.asc())
            )
            .unique()
            .scalars()
            .all()
        )
        if len(reports) <= 1:
            if len(reports) == 1:
                rep = reports[0]
                norm_data = normalize_structured_data(rep.structured_data, customer=cust)
                if norm_data != (rep.structured_data or {}):
                    rep.structured_data = norm_data
            continue

        primary = reports[0]
        duplicates = reports[1:]
        dup_ids = {d.id for d in duplicates}

        merged_data = normalize_structured_data(primary.structured_data, customer=cust)
        existing_summaries = [primary.summary] if primary.summary else []
        all_interactions: list[Interaction] = list(primary.interactions)
        latest_inter_at = primary.last_interaction_at

        for dup in duplicates:
            if dup.summary and dup.summary.strip():
                existing_summaries.append(dup.summary.strip())
            merged_data = merge_structured_data(merged_data, dup.structured_data, customer=cust)
            for inter in list(dup.interactions):
                merged_data = merge_structured_data(merged_data, inter.structured_data, customer=cust)
                all_interactions.append(inter)
            if dup.last_interaction_at and (latest_inter_at is None or dup.last_interaction_at > latest_inter_at):
                latest_inter_at = dup.last_interaction_at

        all_interactions.sort(key=lambda i: (i.occurred_at, i.id))

        # Reassign all child records via SQL UPDATE before removing duplicate reports (avoids ORM cascade-delete)
        db.execute(
            update(Interaction).where(Interaction.report_id.in_(dup_ids)).values(report_id=primary.id)
        )
        db.execute(update(Task).where(Task.report_id.in_(dup_ids)).values(report_id=primary.id))
        db.execute(
            update(PlannedActivity).where(PlannedActivity.report_id.in_(dup_ids)).values(report_id=primary.id)
        )
        for s in db.execute(select(ConversationSession)).scalars().all():
            changed = False
            if s.active_report_id in dup_ids:
                s.active_report_id = primary.id
                changed = True
            history = copy.deepcopy(s.transcript_history or [])
            for msg in history:
                if msg.get("report_id") in dup_ids:
                    msg["report_id"] = primary.id
                    changed = True
            if changed:
                s.transcript_history = history
                flag_modified(s, "transcript_history")

        # Backfill legacy untagged messages in sessions linked to these interactions
        _backfill_session_message_links(db, primary.id, cust.id, cust.name, all_interactions)

        # Regenerate consolidated summary preserving every stored detail
        primary.title = cust.name
        primary.category = "Customer Report"
        if any(r.status == "In Progress" for r in reports):
            primary.status = "In Progress"
        elif all(r.status == "Resolved" for r in reports):
            primary.status = "Resolved"
        primary.structured_data = merged_data
        primary.summary = build_consolidated_fallback_summary(
            customer_name=cust.name,
            existing_summaries=existing_summaries,
            interactions=all_interactions,
            merged_structured=merged_data,
        )
        primary.last_interaction_at = latest_inter_at or (all_interactions[-1].occurred_at if all_interactions else None)
        primary.updated_at = utcnow()

        db.flush()
        db.expire_all()
        db.execute(delete(Report).where(Report.id.in_(dup_ids)))
        merged_count += len(dup_ids)
        db.flush()

    return merged_count


def _backfill_session_message_links(
    db: Session,
    report_id: int,
    customer_id: int,
    customer_name: str,
    interactions: list[Interaction],
) -> None:
    session_ids = {i.session_id for i in interactions if i.session_id}
    if not session_ids:
        return
    transcripts_set = {i.original_transcript.strip().lower(): i.id for i in interactions if i.original_transcript}
    sessions = db.execute(select(ConversationSession).where(ConversationSession.id.in_(session_ids))).scalars().all()
    for sess in sessions:
        history = copy.deepcopy(sess.transcript_history or [])
        changed = False
        i = 0
        while i < len(history):
            msg = history[i]
            if msg.get("role") == "user" and msg.get("customer_id") is None:
                txt_low = str(msg.get("text", "")).strip().lower()
                matched_iid = transcripts_set.get(txt_low)
                if matched_iid is not None or customer_name.lower() in txt_low:
                    msg["customer_id"] = customer_id
                    msg["report_id"] = report_id
                    if matched_iid is not None:
                        msg["interaction_id"] = matched_iid
                    changed = True
                    if i + 1 < len(history) and history[i + 1].get("role") == "assistant" and history[i + 1].get("customer_id") is None:
                        history[i + 1]["customer_id"] = customer_id
                        history[i + 1]["report_id"] = report_id
                        if matched_iid is not None:
                            history[i + 1]["interaction_id"] = matched_iid
                        i += 2
                        continue
            i += 1
        if changed:
            sess.transcript_history = history
            flag_modified(sess, "transcript_history")


def extract_report_conversations(db: Session, report: Report) -> list[dict[str, Any]]:
    """Return all chronological voice-agent conversations belonging strictly to this customer report."""
    cust_id = report.customer_id
    cust_name_low = report.customer.name.lower()
    interactions = list(report.interactions)
    linked_session_ids = {i.session_id for i in interactions if i.session_id}
    transcript_to_iid = {i.original_transcript.strip().lower(): i.id for i in interactions if i.original_transcript}

    all_sessions = (
        db.execute(select(ConversationSession).order_by(ConversationSession.created_at.asc()))
        .scalars()
        .all()
    )

    conversations: list[dict[str, Any]] = []
    for sess in all_sessions:
        history = list(sess.transcript_history or [])
        has_tagged = any(
            m.get("customer_id") == cust_id or m.get("report_id") == report.id
            for m in history
        )
        is_candidate = has_tagged or (sess.id in linked_session_ids) or (sess.active_customer_id == cust_id) or (sess.active_report_id == report.id)
        if not is_candidate:
            continue

        filtered_msgs: list[dict[str, Any]] = []
        idx = 0
        in_customer_thread = False
        while idx < len(history):
            msg = history[idx]
            msg_cid = msg.get("customer_id")
            msg_rid = msg.get("report_id")

            # Explicitly tagged for THIS customer/report
            if msg_cid == cust_id or msg_rid == report.id:
                filtered_msgs.append(msg)
                in_customer_thread = True
                idx += 1
                continue

            # Explicitly tagged for a DIFFERENT customer -> exclude strictly and break thread
            if msg_cid is not None or msg_rid is not None:
                in_customer_thread = False
                idx += 1
                continue

            # Legacy untagged message: match against this report's interactions, customer name, or immediate pronoun follow-up
            if msg.get("role") == "user":
                txt_low = str(msg.get("text", "")).strip().lower()
                matched_iid = transcript_to_iid.get(txt_low)
                is_pronoun_followup = in_customer_thread and any(
                    w in txt_low.split() for w in ("they", "them", "their", "they're", "it")
                ) and "clear everything" not in txt_low
                if matched_iid is not None or cust_name_low in txt_low or is_pronoun_followup:
                    in_customer_thread = True
                    tagged_user = {**msg, "customer_id": cust_id, "report_id": report.id, "interaction_id": matched_iid}
                    filtered_msgs.append(tagged_user)
                    if idx + 1 < len(history) and history[idx + 1].get("role") == "assistant" and history[idx + 1].get("customer_id") is None:
                        tagged_assistant = {**history[idx + 1], "customer_id": cust_id, "report_id": report.id, "interaction_id": matched_iid}
                        filtered_msgs.append(tagged_assistant)
                        idx += 2
                        continue
                else:
                    in_customer_thread = False
            idx += 1

        if filtered_msgs:
            conversations.append(
                {
                    "session_id": sess.id,
                    "title": sess.title,
                    "started_at": sess.created_at,
                    "updated_at": sess.updated_at,
                    "message_count": len(filtered_msgs),
                    "messages": filtered_msgs,
                }
            )

    return conversations
