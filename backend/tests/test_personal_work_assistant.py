"""Unit tests for the SiteScribe Personal Work Assistant."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient


def test_schedule_pending_next_action_and_customer_queries(seeded_client: TestClient) -> None:
    sess = seeded_client.post("/api/v1/sessions", json={"title": "Work Assistant Test"}).json()["data"]
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    # 1. Today's schedule retrieval distinguishes scheduled activities from pending tasks
    r_today = seeded_client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "What do I have planned today?", "occurred_at": now_iso},
    ).json()["data"]
    reply_today = r_today["assistant_message"]["text"]
    assert "scheduled activities" in reply_today.lower()
    assert "separately" in reply_today.lower()
    assert "pending task" in reply_today.lower()

    # 2. Upcoming activity retrieval
    r_up = seeded_client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "What upcoming meetings do I have?", "occurred_at": now_iso},
    ).json()["data"]
    assert "upcoming scheduled" in r_up["assistant_message"]["text"].lower()

    # 3. Next action recommendation explains WHY
    r_next = seeded_client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "What should I do next?", "occurred_at": now_iso},
    ).json()["data"]
    next_reply = r_next["assistant_message"]["text"]
    assert "recommended next action" in next_reply.lower()
    assert "why:" in next_reply.lower()
    assert "northstar health" in next_reply.lower()
    assert "overdue" in next_reply.lower()

    # 4. Customer-specific pending query
    r_cust_pending = seeded_client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "What is pending with Acme Logistics?", "occurred_at": now_iso},
    ).json()["data"]
    assert "acme logistics" in r_cust_pending["assistant_message"]["text"].lower()
    assert "120-seat" in r_cust_pending["assistant_message"]["text"].lower()

    # 5. Previous meeting retrieval
    r_prev = seeded_client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "What happened in my previous meeting with Vertex Manufacturing?", "occurred_at": now_iso},
    ).json()["data"]
    assert "vertex manufacturing" in r_prev["assistant_message"]["text"].lower()
    assert "94%" in r_prev["assistant_message"]["text"] or "94 percent" in r_prev["assistant_message"]["text"]

    # 6. Follow-ups and commitments retrieval
    r_follow = seeded_client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "Which customers need follow-up?", "occurred_at": now_iso},
    ).json()["data"]
    assert "customers needing follow-up" in r_follow["assistant_message"]["text"].lower()


def test_intention_never_completes_task_and_ambiguity_asks_clarification(client: TestClient) -> None:
    c1 = client.post("/api/v1/customers", json={"name": "ABC Enterprises"}).json()["data"]
    c2 = client.post("/api/v1/customers", json={"name": "XYZ Corp"}).json()["data"]

    t1 = client.post(
        "/api/v1/tasks",
        json={"customer_id": c1["id"], "title": "Send annual quotation to ABC Enterprises", "priority": "High"},
    ).json()["data"]
    t2 = client.post(
        "/api/v1/tasks",
        json={"customer_id": c2["id"], "title": "Prepare renewal quotation for XYZ Corp", "priority": "Medium"},
    ).json()["data"]

    sess = client.post("/api/v1/sessions", json={"title": "Task Guard Test"}).json()["data"]

    # Saying "I intended to..." MUST NOT mark either task complete
    intent_turn = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "I intended to finish the quotation task for ABC Enterprises today"},
    ).json()["data"]
    assert intent_turn["extraction"]["intent"] != "complete_task"
    assert client.get(f"/api/v1/tasks/{t1['id']}").json()["data"]["status"] == "pending"
    assert client.get(f"/api/v1/tasks/{t2['id']}").json()["data"]["status"] == "pending"

    # Explicit completion matching multiple quotation tasks MUST ask clarification
    amb_turn = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "Mark the quotation task as completed"},
    ).json()["data"]
    assert amb_turn["status"] == "needs_clarification"
    assert amb_turn["clarification"]["reason"] == "ambiguous_task"
    assert client.get(f"/api/v1/tasks/{t1['id']}").json()["data"]["status"] == "pending"
    assert client.get(f"/api/v1/tasks/{t2['id']}").json()["data"]["status"] == "pending"

    # Selecting option completes only t1
    res_turn = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": t1["title"],
            "selected_option_id": f"task:{t1['id']}",
        },
    ).json()["data"]
    assert res_turn["status"] == "completed"
    assert res_turn["action_result"]["action"] == "completed_task"
    assert client.get(f"/api/v1/tasks/{t1['id']}").json()["data"]["status"] == "completed"
    assert client.get(f"/api/v1/tasks/{t2['id']}").json()["data"]["status"] == "pending"


def test_schedule_reschedule_and_deadline_updates(client: TestClient) -> None:
    cust = client.post("/api/v1/customers", json={"name": "Delta Foods"}).json()["data"]
    due = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    task = client.post(
        "/api/v1/tasks",
        json={"customer_id": cust["id"], "title": "Send pricing sheet to Delta Foods", "due_at": due},
    ).json()["data"]

    sess = client.post("/api/v1/sessions", json={"title": "Schedule Test"}).json()["data"]
    now_iso = "2026-12-15T10:00:00+00:00"

    # Schedule activity
    sched = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "Schedule a meeting with Delta Foods tomorrow at 2 pm",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert sched["action_result"]["action"] == "scheduled_activity"
    act_id = sched["action_result"]["activity_id"]
    act = client.get(f"/api/v1/planned-activities/{act_id}").json()["data"]
    assert act["activity_date"] == "2026-12-16"
    assert act["activity_time"] == "14:00:00"

    # Reschedule activity
    resched = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "Reschedule the meeting with Delta Foods to Friday at 11 am",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert resched["action_result"]["action"] == "rescheduled_activity"
    act_after = client.get(f"/api/v1/planned-activities/{act_id}").json()["data"]
    assert act_after["activity_date"] == "2026-12-18"
    assert act_after["activity_time"] == "11:00:00"

    # Update task deadline
    upd_due = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "Update deadline for Delta Foods pricing sheet to Friday at 4 pm",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert upd_due["action_result"]["action"] == "updated_deadline"
    task_after = client.get(f"/api/v1/tasks/{task['id']}").json()["data"]
    assert task_after["due_at"].startswith("2026-12-18T16:00:00")
