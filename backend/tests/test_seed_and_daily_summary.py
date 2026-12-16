"""Tests for seed data completeness and daily summary data retrieval."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient


def test_seed_data_and_daily_summary(seeded_client: TestClient) -> None:
    health = seeded_client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["data"]["status"] == "ok"

    # At least 5 customers
    custs = seeded_client.get("/api/v1/customers").json()
    assert custs["meta"]["total"] >= 5

    # Multiple reports
    reps = seeded_client.get("/api/v1/reports").json()
    assert reps["meta"]["total"] >= 5

    # Week's worth of planned activities across distinct dates
    acts = seeded_client.get("/api/v1/planned-activities").json()["data"]
    distinct_dates = {a["activity_date"] for a in acts}
    assert len(acts) >= 7
    assert len(distinct_dates) >= 5

    # Daily summary endpoint
    today_str = datetime.now(timezone.utc).date().isoformat()
    summary_res = seeded_client.get("/api/v1/daily-summary", params={"target_date": today_str})
    assert summary_res.status_code == 200
    summary = summary_res.json()["data"]
    assert summary["metrics"]["interactions_today"] >= 1
    assert summary["metrics"]["planned_activities_today"] >= 1
    assert summary["confirmed_facts"]["total_customer_interactions"] >= 1
    assert len(summary["confirmed_facts"]["customers_visited"]) >= 1
    assert len(summary["confirmed_facts"]["opportunities_identified"]) >= 1
    assert len(summary["confirmed_facts"]["tasks_pending"]) >= 1
    assert len(summary["recommendations"]["tomorrows_priorities"]) >= 1
