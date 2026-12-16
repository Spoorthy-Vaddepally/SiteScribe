"""Unit tests for AI report matching, creation, updates, ambiguity gating, and duplicate prevention."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_report_matching_preserves_history_and_timestamps(client: TestClient) -> None:
    cust = client.post("/api/v1/customers", json={"name": "Vertex Manufacturing"}).json()["data"]
    rep = client.post(
        "/api/v1/reports",
        json={
            "customer_id": cust["id"],
            "title": "Multi-Plant Telemetry",
            "category": "Opportunity Update",
            "summary": "Detroit pilot hit 94% adoption.",
        },
    ).json()["data"]
    client.post(
        f"/api/v1/reports/{rep['id']}/interactions",
        json={
            "channel": "Meeting",
            "summary": "Initial QBR",
            "original_transcript": "Detroit pilot hit 94 percent weekly adoption.",
            "occurred_at": "2026-12-14T10:00:00+00:00",
        },
    )
    sess = client.post("/api/v1/sessions", json={"title": "Matching Test"}).json()["data"]

    transcript = (
        "Met with Elena at Vertex Manufacturing about their Q1 expansion pipeline. "
        "They confirmed budget for two additional Midwest plants."
    )
    res = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": transcript,
            "source": "voice",
            "occurred_at": "2026-12-15T16:20:00+00:00",
            "idempotency_key": "match-1",
        },
    )
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["status"] == "completed"
    assert data["action_result"]["action"] == "updated_report"
    assert data["action_result"]["report_id"] == rep["id"]
    assert data["extraction"]["buying_signals"]

    detail = client.get(f"/api/v1/reports/{rep['id']}").json()["data"]
    assert "Detroit pilot hit 94% adoption." in detail["summary"]
    assert "Vertex Manufacturing" in detail["summary"]
    assert len(detail["interactions"]) == 2
    assert detail["interactions"][0]["original_transcript"] == "Detroit pilot hit 94 percent weekly adoption."
    assert detail["interactions"][1]["original_transcript"] == transcript
    assert detail["interactions"][1]["occurred_at"].startswith("2026-12-15T16:20:00")


def test_consolidates_new_topic_into_single_customer_report(client: TestClient) -> None:
    cust = client.post("/api/v1/customers", json={"name": "Horizon Energy"}).json()["data"]
    # Existing report is Visit Summary, and new update is Competitor Intel -> updates same consolidated report
    existing = client.post(
        "/api/v1/reports",
        json={
            "customer_id": cust["id"],
            "title": "Austin Kickoff",
            "category": "Visit Summary",
            "summary": "Intro meeting.",
        },
    ).json()["data"]
    sess = client.post("/api/v1/sessions", json={"title": "Consolidate Report Test"}).json()["data"]

    res = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "David Kim at Horizon Energy mentioned competitor FieldCraft drops notes offline.",
            "source": "voice",
            "idempotency_key": "create-rep-1",
        },
    )
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["status"] == "completed"
    assert data["extraction"]["report_category"] == "Competitor Intel"
    assert data["action_result"]["action"] == "updated_report"
    assert data["action_result"]["report_id"] == existing["id"]

    reports = client.get("/api/v1/reports", params={"customer_id": cust["id"]}).json()["data"]
    assert len(reports) == 1
    assert "Intro meeting." in reports[0]["summary"]
    assert "FieldCraft" in reports[0]["summary"]


def test_ambiguous_customer_blocks_db_commit_until_resolved(client: TestClient) -> None:
    c1 = client.post("/api/v1/customers", json={"name": "Acme Logistics"}).json()["data"]
    c2 = client.post("/api/v1/customers", json={"name": "Acme Health"}).json()["data"]
    sess = client.post("/api/v1/sessions", json={"title": "Ambiguity Test"}).json()["data"]

    # Ambiguous customer name "Acme"
    turn1 = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "Spoke with Acme today and they requested SOC2 security documentation.",
            "source": "voice",
            "idempotency_key": "ambig-1",
        },
    )
    assert turn1.status_code == 200
    body1 = turn1.json()["data"]
    assert body1["status"] == "needs_clarification"
    assert body1["clarification"]["reason"] == "ambiguous_customer"
    assert body1["action_result"]["action"] == "none"

    # Verify ZERO reports were committed before clarification
    assert client.get("/api/v1/reports").json()["meta"]["total"] == 0

    # Resolve by selecting Acme Health
    turn2 = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "Acme Health",
            "source": "text",
            "selected_option_id": f"cust:{c2['id']}",
            "idempotency_key": "ambig-2",
        },
    )
    assert turn2.status_code == 200
    body2 = turn2.json()["data"]
    assert body2["status"] == "completed"
    assert body2["action_result"]["action"] == "created_report"
    assert body2["action_result"]["customer_id"] == c2["id"]
    assert client.get("/api/v1/reports", params={"customer_id": c1["id"]}).json()["meta"]["total"] == 0
    assert client.get("/api/v1/reports", params={"customer_id": c2["id"]}).json()["meta"]["total"] == 1


def test_missing_information_asks_followup_before_committing(client: TestClient) -> None:
    client.post("/api/v1/customers", json={"name": "Northstar Health"})
    sess = client.post("/api/v1/sessions", json={"title": "Missing Info Test"}).json()["data"]

    # No customer named in utterance
    turn1 = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "They asked for an annual pricing discount on 50 seats.",
            "source": "voice",
            "idempotency_key": "miss-1",
        },
    )
    assert turn1.status_code == 200
    b1 = turn1.json()["data"]
    assert b1["status"] == "needs_clarification"
    assert b1["clarification"]["reason"] == "missing_information"
    assert "customer name" in b1["clarification"]["missing_fields"]
    assert client.get("/api/v1/reports").json()["meta"]["total"] == 0

    # Provide missing customer name
    turn2 = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "It was Northstar Health",
            "source": "voice",
            "idempotency_key": "miss-2",
        },
    )
    assert turn2.status_code == 200
    b2 = turn2.json()["data"]
    assert b2["status"] == "completed"
    assert b2["action_result"]["action"] == "created_report"
    assert b2["action_result"]["customer_name"] == "Northstar Health"


def test_legacy_duplicate_reports_consolidate_cleanly_on_update(client: TestClient) -> None:
    cust = client.post("/api/v1/customers", json={"name": "Titan Bio"}).json()["data"]
    r1 = client.post(
        "/api/v1/reports",
        json={"customer_id": cust["id"], "title": "East Lab Pricing", "category": "Pricing Discussion"},
    ).json()["data"]
    # Second POST for the same customer merges into the single consolidated report
    r2 = client.post(
        "/api/v1/reports",
        json={"customer_id": cust["id"], "title": "West Lab Pricing", "category": "Pricing Discussion"},
    ).json()["data"]
    assert r2["id"] == r1["id"]

    sess = client.post("/api/v1/sessions", json={"title": "Consolidated Update"}).json()["data"]
    t1 = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "Titan Bio asked for a 10 percent discount on their annual pricing contract.",
            "idempotency_key": "rep-amb-1",
        },
    ).json()["data"]
    assert t1["status"] == "completed"
    assert t1["action_result"]["report_id"] == r1["id"]
    assert len(client.get(f"/api/v1/reports/{r1['id']}").json()["data"]["interactions"]) == 1


def test_duplicate_retry_prevention_with_idempotency_key(client: TestClient) -> None:
    cust = client.post("/api/v1/customers", json={"name": "Beacon Retail"}).json()["data"]
    sess = client.post("/api/v1/sessions", json={"title": "Idempotency Test"}).json()["data"]

    payload = {
        "transcript": "Met with Beacon Retail. They approved onboarding 30 store managers.",
        "source": "voice",
        "idempotency_key": "retry-key-42",
    }
    first = client.post(f"/api/v1/sessions/{sess['id']}/utterances", json=payload)
    second = client.post(f"/api/v1/sessions/{sess['id']}/utterances", json=payload)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["data"]["action_result"]["report_id"] == second.json()["data"]["action_result"]["report_id"]
    assert first.json()["data"]["action_result"]["interaction_id"] == second.json()["data"]["action_result"]["interaction_id"]

    reports = client.get("/api/v1/reports", params={"customer_id": cust["id"]}).json()["data"]
    assert len(reports) == 1
    detail = client.get(f"/api/v1/reports/{reports[0]['id']}").json()["data"]
    assert len(detail["interactions"]) == 1


def test_never_invents_unstated_deadlines_or_missing_customer_info(client: TestClient) -> None:
    cust = client.post("/api/v1/customers", json={"name": "Cobalt Financial"}).json()["data"]
    sess = client.post("/api/v1/sessions", json={"title": "No Hallucination Test"}).json()["data"]

    # Task without deadline must leave due_at as None
    task_res = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "Create a task to follow up with Cobalt Financial about API logs",
            "idempotency_key": "no-inv-1",
        },
    ).json()["data"]
    assert task_res["extraction"]["intent"] == "create_task"
    assert task_res["extraction"]["deadlines"] == []
    task_id = task_res["action_result"]["task_id"]
    task_obj = client.get(f"/api/v1/tasks/{task_id}").json()["data"]
    assert task_obj["customer_id"] == cust["id"]
    assert task_obj["due_at"] is None

    # Retrieval for nonexistent customer must state nothing found
    q_res = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "What did Nebula Aerospace say about pricing?",
            "idempotency_key": "no-inv-2",
        },
    ).json()["data"]
    assert q_res["extraction"]["intent"] == "retrieve_information"
    assert "could not find" in q_res["assistant_message"]["text"].lower()
