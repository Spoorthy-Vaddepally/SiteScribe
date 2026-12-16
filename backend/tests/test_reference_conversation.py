"""End-to-end test reproducing all 8 scenes of the SiteScribe reference conversation."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_full_8_scene_reference_conversation(client: TestClient) -> None:
    sess = client.post("/api/v1/sessions", json={"title": "Reference Conversation"}).json()["data"]
    sid = sess["id"]
    # Tuesday, Dec 15, 2026
    now_iso = "2026-12-15T09:00:00+00:00"

    def say(text: str) -> dict:
        res = client.post(
            f"/api/v1/sessions/{sid}/utterances",
            json={"transcript": text, "source": "voice", "occurred_at": now_iso},
        )
        assert res.status_code == 200
        return res.json()["data"]

    # Scene 1: Morning check & adding 4-item daily plan
    s1a = say("Good morning, SiteScribe. What do I have planned for today?")
    assert s1a["extraction"]["intent"] == "retrieve_information"
    assert "no scheduled activities" in s1a["assistant_message"]["text"].lower()

    s1b = say(
        "Yes. I have to visit ABC Enterprises at 10 AM, meet XYZ Technologies at 12 PM, "
        "and call PQR Industries at 3 PM. I also need to prepare quotations by 5 PM."
    )
    assert s1b["status"] == "completed"
    assert len(client.get("/api/v1/planned-activities").json()["data"]) == 3
    assert len(client.get("/api/v1/tasks").json()["data"]) == 1

    # Scene 2: First customer interaction (ABC Enterprises) + decision date + follow-up task
    s2a = say(
        "I just visited ABC Enterprises. They are interested in our premium enterprise software, "
        "but they think the price is too high. They asked whether we can offer a 10% discount."
    )
    assert s2a["status"] == "completed"
    assert s2a["action_result"]["action"] == "created_report"
    abc_cid = s2a["action_result"]["customer_id"]
    abc_rid = s2a["action_result"]["report_id"]

    s2b = say("They said they would decide by Friday.")
    assert s2b["action_result"]["action"] == "updated_report"
    assert s2b["action_result"]["report_id"] == abc_rid

    s2c = say("Yes, remind me to send a revised quotation by Thursday.")
    assert s2c["action_result"]["action"] == "created_task"
    abc_quote_tid = s2c["action_result"]["task_id"]
    assert client.get(f"/api/v1/tasks/{abc_quote_tid}").json()["data"]["customer_id"] == abc_cid

    # Scene 3: Second customer (XYZ Technologies) + schedule technical discussion tomorrow
    s3a = say(
        "I met XYZ Technologies. They liked our product demonstration, but they want to know "
        "whether our software supports SAP integration. They want a technical discussion with our team."
    )
    assert s3a["action_result"]["action"] == "created_report"
    xyz_cid = s3a["action_result"]["customer_id"]

    s3b = say("Yes, schedule it for tomorrow.")
    assert s3b["action_result"]["action"] == "scheduled_activity"
    tech_act = client.get(f"/api/v1/planned-activities/{s3b['action_result']['activity_id']}").json()["data"]
    assert tech_act["customer_id"] == xyz_cid
    assert tech_act["activity_date"] == "2026-12-16"

    # Scene 4: Third customer (PQR Industries) + follow-up task Friday
    s4a = say(
        "I called PQR Industries. They are interested in our basic package, "
        "but they want to understand the implementation timeline before deciding."
    )
    assert s4a["action_result"]["action"] == "created_report"
    pqr_cid = s4a["action_result"]["customer_id"]

    s4b = say("Yes, call them again on Friday.")
    assert s4b["action_result"]["action"] == "created_task"
    pqr_task = client.get(f"/api/v1/tasks/{s4b['action_result']['task_id']}").json()["data"]
    assert pqr_task["customer_id"] == pqr_cid

    # Scene 5: Return to ABC Enterprises -> updates existing report, does NOT create new report
    s5a = say(
        "I spoke to ABC Enterprises again. They said they might proceed "
        "if we can include free onboarding with the discounted package."
    )
    assert s5a["action_result"]["action"] == "updated_report"
    assert s5a["action_result"]["report_id"] == abc_rid

    s5b = say("No, they will still decide by Friday.")
    assert s5b["action_result"]["action"] == "updated_report"
    assert s5b["action_result"]["report_id"] == abc_rid

    # Verify ABC Enterprises has ONLY 1 living report with synthesized summary + 4 preserved interactions
    abc_reports = client.get("/api/v1/reports", params={"customer_id": abc_cid}).json()["data"]
    assert len(abc_reports) == 1
    abc_detail = client.get(f"/api/v1/reports/{abc_rid}").json()["data"]
    assert len(abc_detail["interactions"]) == 4
    assert "10% discount" in abc_detail["summary"]
    assert "free onboarding" in abc_detail["summary"].lower()
    assert "Friday" in abc_detail["summary"]

    # Scene 6: Ask questions about stored information & next action
    s6a = say("What is ABC Enterprises expecting from us?")
    ans_6a = s6a["assistant_message"]["text"].lower()
    assert "10% discount" in ans_6a
    assert "free onboarding" in ans_6a
    assert "friday" in ans_6a
    assert "revised quotation" in ans_6a

    s6b = say("What should I do next?")
    assert s6b["extraction"]["intent"] == "retrieve_information"
    assert "recommended next action" in s6b["assistant_message"]["text"].lower()

    # Scene 7: Complete a task
    s7 = say("I've prepared the revised quotation for ABC Enterprises. Mark that task as completed.")
    assert s7["action_result"]["action"] == "completed_task"
    assert client.get(f"/api/v1/tasks/{abc_quote_tid}").json()["data"]["status"] == "completed"

    # Scene 8: End-of-day summary
    s8 = say("Give me a complete summary of my day.")
    assert s8["action_result"]["action"] == "summary"
    facts = s8["action_result"]["details"]["daily_summary"]["confirmed_facts"]
    assert len(facts["customers_visited"]) == 3
    assert len(facts["reports_created"]) == 3
    assert facts["total_customer_interactions"] == 6
    assert len(facts["tasks_completed"]) == 1
