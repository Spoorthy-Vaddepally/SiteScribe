"""Complete end-to-end integration verification of all 10 SiteScribe scenarios."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.database import Base, create_sqlite_engine, get_db
from app.main import create_app


def _make_client(db_path: Path) -> tuple[TestClient, object]:
    engine = create_sqlite_engine(f"sqlite:///{db_path.as_posix()}")
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    app = create_app()

    def _override_db() -> Iterator[Session]:
        db = SessionFactory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app), engine


def test_all_10_end_to_end_scenarios_and_persistence_across_restart(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("LLM_API_KEY", "")
    get_settings.cache_clear()
    db_path = tmp_path / "integration_sitescribe.db"
    client, engine = _make_client(db_path)

    now = datetime.now(timezone.utc).replace(microsecond=0)
    today_date = now.date()
    now_iso = now.isoformat()

    with client:
        # Bootstrap existing customer & open report
        existing_cust = client.post(
            "/api/v1/customers",
            json={"name": "Acme Logistics", "contact_name": "Sarah Chen", "status": "Active"},
        ).json()["data"]
        existing_rep = client.post(
            "/api/v1/reports",
            json={
                "customer_id": existing_cust["id"],
                "title": "Q4 Fleet Expansion Pricing",
                "category": "Pricing Discussion",
                "summary": "Initial 80-seat quote.",
            },
        ).json()["data"]
        sess = client.post("/api/v1/sessions", json={"title": "E2E Session"}).json()["data"]
        sid = sess["id"]

        # Scenario 1: Update about existing customer -> updates correct existing report
        s1 = client.post(
            f"/api/v1/sessions/{sid}/utterances",
            json={
                "transcript": "Spoke with Sarah Chen at Acme Logistics. They want 120 seats with an annual contract discount.",
                "source": "voice",
                "occurred_at": now_iso,
                "idempotency_key": "e2e-s1",
            },
        ).json()["data"]
        assert s1["status"] == "completed"
        assert s1["action_result"]["action"] == "updated_report"
        assert s1["action_result"]["report_id"] == existing_rep["id"]

        # Scenario 2: New customer -> creates customer AND relevant report
        s2 = client.post(
            f"/api/v1/sessions/{sid}/utterances",
            json={
                "transcript": "Met with Quantum Robotics today. They require SOC2 security compliance before pilot launch.",
                "source": "voice",
                "occurred_at": now_iso,
                "idempotency_key": "e2e-s2",
            },
        ).json()["data"]
        assert s2["status"] == "completed"
        assert s2["action_result"]["action"] == "created_report"
        new_cust_id = s2["action_result"]["customer_id"]
        first_new_rep_id = s2["action_result"]["report_id"]
        assert client.get(f"/api/v1/customers/{new_cust_id}").json()["data"]["name"] == "Quantum Robotics"

        # Scenario 3: Another update about the same customer (Quantum Robotics) on a DIFFERENT topic -> consolidates into single customer report
        s3 = client.post(
            f"/api/v1/sessions/{sid}/utterances",
            json={
                "transcript": "Quantum Robotics also mentioned competitor FieldCraft lacks offline voice capture.",
                "source": "voice",
                "occurred_at": now_iso,
                "idempotency_key": "e2e-s3",
            },
        ).json()["data"]
        assert s3["status"] == "completed"
        assert s3["action_result"]["action"] == "updated_report"
        assert s3["action_result"]["report_id"] == first_new_rep_id
        quantum_reports = client.get("/api/v1/reports", params={"customer_id": new_cust_id}).json()["data"]
        assert len(quantum_reports) == 1

        # Scenario 4: Ask about today's planned work -> retrieves scheduled activities
        client.post(
            "/api/v1/planned-activities",
            json={
                "customer_id": existing_cust["id"],
                "title": "Finalize 120-seat commercial quote with Sarah Chen",
                "activity_type": "Meeting",
                "activity_date": today_date.isoformat(),
                "activity_time": "16:30:00",
            },
        )
        s4 = client.post(
            f"/api/v1/sessions/{sid}/utterances",
            json={"transcript": "What do I have planned today?", "occurred_at": now_iso},
        ).json()["data"]
        assert "finalize 120-seat commercial quote" in s4["assistant_message"]["text"].lower()

        # Scenario 5: Ask what to do next -> determined from actual tasks & appointments
        urgent_due = (now - timedelta(hours=2)).isoformat()
        urgent_task = client.post(
            "/api/v1/tasks",
            json={
                "customer_id": new_cust_id,
                "report_id": first_new_rep_id,
                "title": "Send SOC2 packet to Quantum Robotics",
                "priority": "Urgent",
                "task_type": "Deadline",
                "due_at": urgent_due,
            },
        ).json()["data"]
        s5 = client.post(
            f"/api/v1/sessions/{sid}/utterances",
            json={"transcript": "What should I do next?", "occurred_at": now_iso},
        ).json()["data"]
        assert "send soc2 packet to quantum robotics" in s5["assistant_message"]["text"].lower()
        assert "why:" in s5["assistant_message"]["text"].lower()

        # Scenario 6: Create follow-up commitment -> creates task with exact parsed deadline
        s6 = client.post(
            f"/api/v1/sessions/{sid}/utterances",
            json={
                "transcript": "Remind me to call Acme Logistics tomorrow at 2 pm",
                "occurred_at": "2026-12-15T10:00:00+00:00",
                "idempotency_key": "e2e-s6",
            },
        ).json()["data"]
        assert s6["action_result"]["action"] == "created_task"
        created_task = client.get(f"/api/v1/tasks/{s6['action_result']['task_id']}").json()["data"]
        assert created_task["due_at"].startswith("2026-12-16T14:00:00")

        # Scenario 7: Ask about previous interaction -> retrieves historical info
        s7 = client.post(
            f"/api/v1/sessions/{sid}/utterances",
            json={"transcript": "What happened in my previous meeting with Acme Logistics?", "occurred_at": now_iso},
        ).json()["data"]
        assert "acme logistics" in s7["assistant_message"]["text"].lower()
        assert "120 seats" in s7["assistant_message"]["text"].lower()

        # Scenario 8: Ask for end-of-day summary -> grounded records included accurately
        s8 = client.post(
            f"/api/v1/sessions/{sid}/utterances",
            json={"transcript": "Summarize my day", "occurred_at": now_iso},
        ).json()["data"]
        assert s8["action_result"]["action"] == "summary"
        summary_data = s8["action_result"]["details"]["daily_summary"]
        assert summary_data["confirmed_facts"]["total_customer_interactions"] == 3
        assert len(summary_data["confirmed_facts"]["overdue_tasks"]) >= 1

        # Scenario 9: Ambiguous customer information -> asks clarification before updating records
        client.post("/api/v1/customers", json={"name": "Acme Health"})
        reports_before_ambig = client.get("/api/v1/reports").json()["meta"]["total"]
        s9 = client.post(
            f"/api/v1/sessions/{sid}/utterances",
            json={
                "transcript": "Spoke with Acme about a billing discount.",
                "occurred_at": now_iso,
                "idempotency_key": "e2e-s9",
            },
        ).json()["data"]
        assert s9["status"] == "needs_clarification"
        assert s9["clarification"]["reason"] == "ambiguous_customer"
        assert client.get("/api/v1/reports").json()["meta"]["total"] == reports_before_ambig

    # Dispose engine completely to simulate app restart / refresh
    engine.dispose()

    # Scenario 10: Fresh client & fresh SQLAlchemy engine against same SQLite DB -> all records remain persistent
    client2, engine2 = _make_client(db_path)
    try:
        with client2:
            assert client2.get("/api/v1/customers").json()["meta"]["total"] == 3
            assert client2.get("/api/v1/reports").json()["meta"]["total"] == 2
            assert client2.get(f"/api/v1/tasks/{urgent_task['id']}").json()["data"]["title"] == "Send SOC2 packet to Quantum Robotics"
            persisted_sess = client2.get(f"/api/v1/sessions/{sid}").json()["data"]
            assert persisted_sess["pending_clarification"] is not None
            assert len(persisted_sess["transcript_history"]) >= 10
    finally:
        engine2.dispose()
        get_settings.cache_clear()
