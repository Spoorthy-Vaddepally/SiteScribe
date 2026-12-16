"""Tests for Tasks CRUD + status updates and PlannedActivities CRUD."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient


def test_tasks_crud_and_status_updates(client: TestClient) -> None:
    c1 = client.post("/api/v1/customers", json={"name": "Northstar Health"}).json()["data"]
    c2 = client.post("/api/v1/customers", json={"name": "Other Co"}).json()["data"]
    rep = client.post(
        "/api/v1/reports",
        json={"customer_id": c1["id"], "title": "Security Review", "category": "Objection Log"},
    ).json()["data"]

    # Mismatched customer_id & report_id must fail cleanly
    mismatch = client.post(
        "/api/v1/tasks",
        json={"customer_id": c2["id"], "report_id": rep["id"], "title": "Bad link"},
    )
    assert mismatch.status_code == 400

    overdue_iso = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
    created = client.post(
        "/api/v1/tasks",
        json={
            "customer_id": c1["id"],
            "report_id": rep["id"],
            "title": "Send SOC2 report",
            "task_type": "Deadline",
            "priority": "Urgent",
            "due_at": overdue_iso,
        },
    )
    assert created.status_code == 201
    tid = created.json()["data"]["id"]
    assert created.json()["data"]["is_overdue"] is True

    # Filter overdue tasks
    ov = client.get("/api/v1/tasks", params={"overdue_only": True})
    assert ov.status_code == 200
    assert ov.json()["meta"]["total"] == 1

    # Update task title & priority
    upd = client.patch(f"/api/v1/tasks/{tid}", json={"priority": "High"})
    assert upd.status_code == 200
    assert upd.json()["data"]["priority"] == "High"

    # Explicit status update -> completed sets completed_at
    st = client.patch(f"/api/v1/tasks/{tid}/status", json={"status": "completed"})
    assert st.status_code == 200
    assert st.json()["data"]["status"] == "completed"
    assert st.json()["data"]["completed_at"] is not None
    assert st.json()["data"]["is_overdue"] is False

    # Delete task
    assert client.delete(f"/api/v1/tasks/{tid}").status_code == 200
    assert client.get(f"/api/v1/tasks/{tid}").status_code == 404


def test_planned_activities_crud(client: TestClient) -> None:
    cust = client.post("/api/v1/customers", json={"name": "Vertex Mfg"}).json()["data"]

    act = client.post(
        "/api/v1/planned-activities",
        json={
            "customer_id": cust["id"],
            "title": "Plant Telemetry Demo",
            "activity_type": "Demo",
            "activity_date": "2026-12-16",
            "activity_time": "14:30:00",
            "notes": "Focus on Midwest rollout",
        },
    )
    assert act.status_code == 201
    aid = act.json()["data"]["id"]
    assert act.json()["data"]["is_completed"] is False

    # List by date
    listed = client.get("/api/v1/planned-activities", params={"activity_date": "2026-12-16"})
    assert listed.status_code == 200
    assert listed.json()["meta"]["total"] == 1

    # Complete activity
    upd = client.patch(f"/api/v1/planned-activities/{aid}", json={"is_completed": True})
    assert upd.status_code == 200
    assert upd.json()["data"]["is_completed"] is True
    assert upd.json()["data"]["completed_at"] is not None

    # Delete activity
    assert client.delete(f"/api/v1/planned-activities/{aid}").status_code == 200
    assert client.get(f"/api/v1/planned-activities/{aid}").status_code == 404
