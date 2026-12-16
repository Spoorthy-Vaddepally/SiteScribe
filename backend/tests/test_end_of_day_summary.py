"""Accuracy tests for SiteScribe's 12-part End-of-Day Summary."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient


def test_report_update_without_interaction_not_counted_as_interaction(client: TestClient) -> None:
    cust = client.post("/api/v1/customers", json={"name": "Summit Freight"}).json()["data"]
    rep = client.post(
        "/api/v1/reports",
        json={
            "customer_id": cust["id"],
            "title": "Q1 Renewal",
            "category": "Pricing Discussion",
            "summary": "Initial summary.",
        },
    ).json()["data"]

    # Manually edit the report WITHOUT logging an Interaction
    upd = client.patch(f"/api/v1/reports/{rep['id']}", json={"summary": "Refined pricing notes internally."})
    assert upd.status_code == 200

    today_str = datetime.now(timezone.utc).date().isoformat()
    summary = client.get("/api/v1/daily-summary", params={"target_date": today_str}).json()["data"]
    facts = summary["confirmed_facts"]

    assert facts["total_customer_interactions"] == 0
    assert len(facts["interactions"]) == 0
    assert len(facts["reports_created"]) == 1


def test_full_12_item_summary_historical_date_and_voice_trigger(client: TestClient) -> None:
    c1 = client.post("/api/v1/customers", json={"name": "Acme Logistics"}).json()["data"]
    c2 = client.post("/api/v1/customers", json={"name": "Northstar Health"}).json()["data"]
    sess = client.post("/api/v1/sessions", json={"title": "EOD Test"}).json()["data"]

    today = datetime.now(timezone.utc).date()
    today_iso = today.isoformat()
    historical_dt = datetime.combine(today - timedelta(days=5), datetime.min.time(), tzinfo=timezone.utc).replace(hour=14)
    historical_date_str = historical_dt.date().isoformat()

    # Historical interaction 5 days ago
    hist_rep = client.post(
        "/api/v1/reports",
        json={"customer_id": c2["id"], "title": "Historical Visit", "category": "Visit Summary"},
    ).json()["data"]
    client.post(
        f"/api/v1/reports/{hist_rep['id']}/interactions",
        json={
            "channel": "Meeting",
            "summary": "Historical site visit",
            "original_transcript": "Met Northstar 5 days ago.",
            "occurred_at": historical_dt.isoformat(),
        },
    )

    # Today's rich multi-sentence voice interaction with requirements, objections, competitors, buying signals, commitments
    today_ts = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": (
                "Met with Sarah Chen at Acme Logistics today. "
                "They require 120 seats across four hubs. "
                "They raised a security concern about SSO compliance. "
                "They mentioned competitor FieldCraft lacks offline voice sync. "
                "CFO approved the annual expansion budget. "
                "We promised to send the revised contract before Friday."
            ),
            "source": "voice",
            "occurred_at": today_ts,
            "idempotency_key": "eod-rich-1",
        },
    )

    # Completed task today + overdue task
    t_done = client.post(
        "/api/v1/tasks",
        json={"customer_id": c1["id"], "title": "Prepare Acme rollout deck", "priority": "Medium"},
    ).json()["data"]
    client.patch(f"/api/v1/tasks/{t_done['id']}/status", json={"status": "completed"})

    client.post(
        "/api/v1/tasks",
        json={
            "customer_id": c2["id"],
            "title": "Send HIPAA BAA packet to Northstar Health",
            "priority": "Urgent",
            "due_at": (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(),
        },
    )

    # 1. Verify today's summary contains all 12 grounded sections + clear separation of recommendations
    today_summary = client.get("/api/v1/daily-summary", params={"target_date": today_iso}).json()["data"]
    facts = today_summary["confirmed_facts"]
    recs = today_summary["recommendations"]

    assert facts["total_customer_interactions"] == 1
    assert any(c["customer_name"] == "Acme Logistics" for c in facts["customers_visited"])
    assert len(facts["reports_created"]) >= 1
    assert len(facts["customer_requirements"]) >= 1
    assert len(facts["objections"]) >= 1
    assert len(facts["competitor_mentions"]) >= 1
    assert len(facts["buying_signals"]) >= 1
    assert len(facts["commitments"]) >= 1
    assert any(t["id"] == t_done["id"] for t in facts["tasks_completed"])
    assert len(facts["tasks_pending"]) >= 1
    assert len(facts["overdue_tasks"]) >= 1
    assert len(recs["tomorrows_priorities"]) >= 1
    assert "separate from confirmed database facts" in recs["disclaimer"].lower()

    # 2. Verify historical date query isolates only that date's interactions
    hist_summary = client.get("/api/v1/daily-summary", params={"target_date": historical_date_str}).json()["data"]
    assert hist_summary["confirmed_facts"]["total_customer_interactions"] == 1
    assert hist_summary["confirmed_facts"]["interactions"][0]["customer_name"] == "Northstar Health"

    # 3. Voice request "Summarize my day" returns grounded spoken summary
    voice_res = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "Summarize my day", "source": "voice", "occurred_at": today_ts},
    ).json()["data"]
    assert voice_res["extraction"]["intent"] == "end_of_day_summary"
    assert voice_res["action_result"]["action"] == "summary"
    assert "1 customer interactions" in voice_res["assistant_message"]["text"].lower()
