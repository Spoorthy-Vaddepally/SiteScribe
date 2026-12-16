"""End-to-end tests for single consolidated customer report & scoped conversation history."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.models import ConversationSession, Customer, Interaction, Report
from app.services.report_consolidation import consolidate_duplicate_reports


def test_greenleaf_retail_consolidation_and_history_isolation(
    client: TestClient,
    db_session_factory,
) -> None:
    # Seed legacy GreenLeaf Retail state (2 separate reports + 2 interactions + mixed session + unrelated customer)
    t1 = datetime(2026, 12, 16, 5, 49, 44, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 16, 5, 51, 49, tzinfo=timezone.utc)
    t3 = datetime(2026, 12, 16, 6, 10, 0, tzinfo=timezone.utc)

    with db_session_factory() as db:
        greenleaf = Customer(name="GreenLeaf Retail", status="Active")
        unrelated = Customer(name="BlueSky Logistics", status="Active")
        db.add_all([greenleaf, unrelated])
        db.flush()

        r_visit = Report(
            customer_id=greenleaf.id,
            title="GreenLeaf Retail - Visit Summary",
            category="Visit Summary",
            status="Open",
            summary="GreenLeaf Retail operates approximately 25 stores and is experiencing stock mismatches from spreadsheets.",
            structured_data={"store_count": 25, "current_system": "Spreadsheets", "pain_points": ["Stock mismatches"]},
            last_interaction_at=t1,
            created_at=t1,
            updated_at=t1,
        )
        r_opp = Report(
            customer_id=greenleaf.id,
            title="GreenLeaf Retail - Opportunity Update",
            category="Opportunity Update",
            status="Open",
            summary="GreenLeaf Retail wants to implement within the next two months, pending billing system integration.",
            structured_data={
                "buying_signals": ["Wants to implement within the next two months"],
                "customer_requirements": ["Integrate with their existing billing system"],
                "deadlines": ["Within the next two months"],
            },
            last_interaction_at=t2,
            created_at=t2,
            updated_at=t2,
        )
        r_unrelated = Report(
            customer_id=unrelated.id,
            title="BlueSky Logistics",
            category="Customer Report",
            status="Open",
            summary="BlueSky Logistics wants fleet GPS tracking.",
            last_interaction_at=t1,
            created_at=t1,
            updated_at=t1,
        )
        db.add_all([r_visit, r_opp, r_unrelated])
        db.flush()

        sess = ConversationSession(
            title="Morning Field Session",
            active_customer_id=greenleaf.id,
            active_report_id=r_opp.id,
            transcript_history=[
                {
                    "id": "m0",
                    "role": "user",
                    "source": "Voice",
                    "text": "clear everything to start a new fresh day",
                    "timestamp": "2026-12-16T05:46:38+00:00",
                },
                {
                    "id": "m0a",
                    "role": "assistant",
                    "source": "Voice",
                    "text": "Workspace cleared.",
                    "timestamp": "2026-12-16T05:46:38+00:00",
                },
                {
                    "id": "m1",
                    "role": "user",
                    "source": "Text",
                    "text": "I just had a meeting with GreenLeaf Retail. They operate around 25 stores and use spreadsheets.",
                    "timestamp": t1.isoformat(),
                },
                {
                    "id": "m1a",
                    "role": "assistant",
                    "source": "Text",
                    "text": "Logged GreenLeaf Retail's 25-store spreadsheet inventory problem.",
                    "timestamp": t1.isoformat(),
                },
                {
                    "id": "m2",
                    "role": "user",
                    "source": "Text",
                    "text": "Yes, they want to implement within two months and integrate with their existing billing system.",
                    "timestamp": t2.isoformat(),
                },
                {
                    "id": "m2a",
                    "role": "assistant",
                    "source": "Text",
                    "text": "Noted the two-month timeline and billing system integration requirement.",
                    "timestamp": t2.isoformat(),
                },
                {
                    "id": "m_other",
                    "role": "user",
                    "source": "Text",
                    "text": "BlueSky Logistics wants fleet GPS tracking.",
                    "timestamp": t3.isoformat(),
                    "customer_id": unrelated.id,
                    "report_id": r_unrelated.id,
                },
                {
                    "id": "m_other_a",
                    "role": "assistant",
                    "source": "Text",
                    "text": "Logged BlueSky Logistics.",
                    "timestamp": t3.isoformat(),
                    "customer_id": unrelated.id,
                    "report_id": r_unrelated.id,
                },
            ],
        )
        db.add(sess)
        db.flush()

        db.add_all(
            [
                Interaction(
                    report_id=r_visit.id,
                    session_id=sess.id,
                    channel="Call",
                    summary="Met with GreenLeaf Retail about 25 stores using spreadsheets.",
                    original_transcript="I just had a meeting with GreenLeaf Retail. They operate around 25 stores and use spreadsheets.",
                    occurred_at=t1,
                ),
                Interaction(
                    report_id=r_opp.id,
                    session_id=sess.id,
                    channel="Call",
                    summary="GreenLeaf wants 2-month implementation and billing system integration.",
                    original_transcript="Yes, they want to implement within two months and integrate with their existing billing system.",
                    occurred_at=t2,
                ),
            ]
        )
        db.commit()

        # Consolidate existing duplicate reports
        merged = consolidate_duplicate_reports(db)
        db.commit()
        assert merged == 1
        greenleaf_id = greenleaf.id
        sess_id = sess.id

    # Verify GreenLeaf Retail now has 1 consolidated report
    gl_reports = client.get("/api/v1/reports", params={"customer_id": greenleaf_id}).json()["data"]
    assert len(gl_reports) == 1
    consolidated_id = gl_reports[0]["id"]
    assert gl_reports[0]["title"] == "GreenLeaf Retail"

    # Second session adds the new GreenLeaf update
    sess2 = client.post("/api/v1/sessions", json={"title": "Follow-up Voice Chat"}).json()["data"]
    upd = client.post(
        f"/api/v1/sessions/{sess2['id']}/utterances",
        json={
            "transcript": "GreenLeaf also wants automated low-stock alerts and integration with their existing billing system.",
            "source": "voice",
            "occurred_at": "2026-12-16T07:00:00+00:00",
        },
    ).json()["data"]
    assert upd["status"] == "completed"
    assert upd["action_result"]["action"] == "updated_report"
    assert upd["action_result"]["report_id"] == consolidated_id

    # 1. No new report created
    assert len(client.get("/api/v1/reports", params={"customer_id": greenleaf_id}).json()["data"]) == 1

    # 2 & 3. Existing report updated and overall summary reflects all known information
    detail = client.get(f"/api/v1/reports/{consolidated_id}").json()["data"]
    summary_low = detail["summary"].lower()
    assert "25 stores" in summary_low
    assert "billing system" in summary_low
    assert "low-stock alerts" in summary_low

    # Structured Customer Details sections populated accurately without inventing missing details
    sd = detail["structured_data"]
    assert any("25 stores" in x.lower() for x in sd["company_information"])
    assert any("billing system" in x.lower() for x in sd["integration_requirements"])
    assert any("low-stock alerts" in x.lower() for x in sd["product_interests"])
    assert "competitors" not in sd  # never invented

    # 4 & 6. All 3 interactions preserved in chronological order with original timestamps
    assert len(detail["interactions"]) == 3
    assert detail["interactions"][0]["occurred_at"].startswith("2026-12-16T05:49:44")
    assert detail["interactions"][1]["occurred_at"].startswith("2026-12-16T05:51:49")
    assert "low-stock alerts" in detail["interactions"][2]["original_transcript"].lower()

    # 5, 6, 7. History endpoint returns ONLY GreenLeaf Retail conversations (both sessions individually), excluding BlueSky & unrelated turns
    convs = client.get(f"/api/v1/reports/{consolidated_id}/conversations").json()["data"]
    assert len(convs) == 2
    assert convs[0]["session_id"] == sess_id
    assert convs[1]["session_id"] == sess2["id"]
    all_texts = " ".join(m["text"].lower() for c in convs for m in c["messages"])
    assert "25 stores" in all_texts
    assert "low-stock alerts" in all_texts
    assert "bluesky" not in all_texts
    assert "clear everything" not in all_texts
