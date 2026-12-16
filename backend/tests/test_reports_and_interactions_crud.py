"""Tests for Reports CRUD, search, and chronological Interaction logging."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_reports_crud_search_and_chronological_interactions(client: TestClient) -> None:
    cust = client.post(
        "/api/v1/customers",
        json={"name": "Apex Logistics", "contact_name": "Sarah Chen"},
    ).json()["data"]

    # Create report
    rep = client.post(
        "/api/v1/reports",
        json={
            "customer_id": cust["id"],
            "title": "Q4 Fleet Expansion Pricing",
            "category": "Pricing Discussion",
            "status": "Open",
            "summary": "Initial 80-seat quote requested.",
            "structured_data": {"seats": 80},
        },
    )
    assert rep.status_code == 201
    rid = rep.json()["data"]["id"]

    # Create session
    sess = client.post("/api/v1/sessions", json={"title": "Field Notes", "active_customer_id": cust["id"]})
    assert sess.status_code == 201
    sid = sess.json()["data"]["id"]

    # Add two chronological interactions
    i1 = client.post(
        f"/api/v1/reports/{rid}/interactions",
        json={
            "session_id": sid,
            "channel": "Meeting",
            "summary": "First scoping discussion",
            "original_transcript": "Met Sarah. They want 80 seats across Chicago.",
            "structured_data": {"hub": "Chicago"},
            "occurred_at": "2026-12-15T10:00:00+00:00",
        },
    )
    assert i1.status_code == 201

    i2 = client.post(
        f"/api/v1/reports/{rid}/interactions",
        json={
            "session_id": sid,
            "channel": "Voice Note",
            "summary": "Increased scope to 120 seats",
            "original_transcript": "Sarah called back and increased scope to 120 seats with annual billing.",
            "structured_data": {"seats": 120, "billing": "Annual"},
            "updated_report_summary": "Expanded from 80 to 120 seats with annual billing.",
            "occurred_at": "2026-12-15T15:00:00+00:00",
        },
    )
    assert i2.status_code == 201

    # Retrieve report detail -> interactions must be chronological and preserve transcripts
    detail = client.get(f"/api/v1/reports/{rid}").json()["data"]
    assert detail["summary"] == "Expanded from 80 to 120 seats with annual billing."
    assert detail["structured_data"]["seats"] == 120
    assert detail["structured_data"]["hub"] == "Chicago"
    assert len(detail["interactions"]) == 2
    assert detail["interactions"][0]["original_transcript"].startswith("Met Sarah.")
    assert detail["interactions"][1]["original_transcript"].startswith("Sarah called back")

    # Search reports
    search = client.get("/api/v1/reports", params={"q": "Apex", "category": "Pricing Discussion"})
    assert search.status_code == 200
    assert search.json()["meta"]["total"] == 1

    # Update report status
    upd = client.patch(f"/api/v1/reports/{rid}", json={"status": "In Progress"})
    assert upd.status_code == 200
    assert upd.json()["data"]["status"] == "In Progress"

    # Delete report
    deleted = client.delete(f"/api/v1/reports/{rid}")
    assert deleted.status_code == 200
    assert client.get(f"/api/v1/reports/{rid}").status_code == 404
