"""Regression tests reproducing real browser voice transcripts and multi-turn updates."""

from __future__ import annotations

from fastapi.testclient import TestClient
import pytest


def test_real_voice_transcript_regressions(client: TestClient) -> None:
    sess = client.post("/api/v1/sessions", json={"title": "Real Voice Test"}).json()["data"]
    sid = sess["id"]
    now_iso = "2026-12-15T18:20:00+00:00"

    # 1. Greeting + ASR wake word variant + "plans for today" without '?'
    r1 = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "good evening side scrap what do I have plans for today",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r1["status"] == "completed"
    assert r1["extraction"]["intent"] == "retrieve_information"
    assert "scheduled activities" in r1["assistant_message"]["text"].lower()

    # 2. ASR grammar variant "what I did plan for today"
    r2 = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "what I did plan for today",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r2["status"] == "completed"
    assert r2["extraction"]["intent"] == "retrieve_information"
    assert "scheduled activities" in r2["assistant_message"]["text"].lower()

    # 3. Multi-item daily plan with dotted "a.m." / "p.m."
    r3 = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": (
                "yes I have to visit ABC Enterprises at 10:00 a.m. "
                "meet xyz technology is at 12:00 p.m. and "
                "call pqr Industries at 3:00 p.m. "
                "I also need to prepare quotations by 5:00 p.m."
            ),
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r3["status"] == "completed"
    acts = client.get("/api/v1/planned-activities").json()["data"]
    tasks = client.get("/api/v1/tasks").json()["data"]
    assert len(acts) == 3
    assert {a["activity_time"] for a in acts} == {"10:00:00", "12:00:00", "15:00:00"}
    assert len(tasks) == 1
    assert "quotations" in tasks[0]["title"].lower()
    assert tasks[0]["due_at"].startswith("2026-12-15T17:00:00")

    # 4. Visiting ABC Enterprises -> creates customer & synthesized Pricing Discussion report
    r4 = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "I just visited ABC Enterprises their interested in our premium enterprise software but the price is too high they asked whether we can offer a 10% discount",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r4["status"] == "completed"
    assert r4["action_result"]["action"] == "created_report"
    assert r4["action_result"]["customer_name"] == "ABC Enterprises"
    rep_id = r4["action_result"]["report_id"]

    # 5. Follow-up "the abc Enterprises said they would decide by Friday" MUST update the SAME report (NOT create a 2nd report!)
    r5 = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "the abc Enterprises said they would decide by Friday",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r5["status"] == "completed"
    assert r5["action_result"]["action"] == "updated_report"
    assert r5["action_result"]["report_id"] == rep_id

    all_abc_reports = client.get("/api/v1/reports", params={"customer_id": r4["action_result"]["customer_id"]}).json()["data"]
    assert len(all_abc_reports) == 1
    detail = client.get(f"/api/v1/reports/{rep_id}").json()["data"]
    assert len(detail["interactions"]) == 2
    assert "10% discount" in detail["summary"]
    assert "Friday" in detail["summary"]


def test_missing_customer_reply_resolves_cleanly_without_looping(client: TestClient) -> None:
    sess = client.post("/api/v1/sessions", json={"title": "No Loop Test"}).json()["data"]
    sid = sess["id"]

    t1 = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={"transcript": "They asked for a 10 percent annual discount on software seats."},
    ).json()["data"]
    assert t1["status"] == "needs_clarification"
    assert t1["clarification"]["reason"] == "missing_information"

    t2 = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={"transcript": "ABC Enterprises"},
    ).json()["data"]
    assert t2["status"] == "completed"
    assert t2["action_result"]["customer_name"] == "ABC Enterprises"
    assert t2["action_result"]["action"] == "created_report"


def test_asr_normalization_declined_task_and_clean_summary(client: TestClient) -> None:
    now_iso = "2026-12-15T18:25:00+00:00"
    sess = client.post("/api/v1/sessions", json={"title": "Natural ASR Transcript"}).json()["data"]
    sid = sess["id"]

    # 1. Create ABC Enterprises report with initial pricing update & follow-up task
    r1 = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "I just visited ABC Enterprises they are interested in our premium enterprise software but they think the price is too high and they asked whether we can offer a 10% discount",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r1["status"] == "completed"
    assert r1["action_result"]["action"] == "created_report"
    abc_report_id = r1["action_result"]["report_id"]

    # 2. Declining a follow-up task should be acknowledged naturally without asking for missing customer name
    r_decline = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "no there are no task be added regarding xyzo Technology",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r_decline["status"] == "completed"
    assert r_decline["action_result"]["action"] == "none"
    assert "won't add any follow-up task" in r_decline["assistant_message"]["text"].lower()

    # 3. "pick you are Industries ... the want to understand ..." must create/update PQR Industries report, NOT a task
    r_pqr = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "I call pick you are Industries there interested in our basic package but the want to understand the implementation timeline before deciding",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r_pqr["status"] == "completed"
    assert r_pqr["action_result"]["action"] == "created_report"
    assert r_pqr["action_result"]["customer_name"] == "PQR Industries"

    # 4. Follow-up with ASR mishearing "free on board" normalizes cleanly and does not leak raw utterance into summary
    r_abc2 = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "I spoke to abc Enterprises again they said they might proceed if you can include free on board with the discounted package",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r_abc2["status"] == "completed"
    assert r_abc2["action_result"]["action"] == "updated_report"
    assert r_abc2["action_result"]["report_id"] == abc_report_id

    r_ask = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "what is ABC Enterprises expecting from",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r_ask["status"] == "completed"
    answer_lower = r_ask["assistant_message"]["text"].lower()
    assert "i spoke to abc enterprises again" not in answer_lower
    assert "free onboarding" in answer_lower
    assert "10% discount" in answer_lower


def test_clear_everything_for_fresh_day_wipes_all_records(client: TestClient) -> None:
    now_iso = "2026-12-15T18:30:00+00:00"
    other_sess = client.post("/api/v1/sessions", json={"title": "Yesterday Session"}).json()["data"]
    sess = client.post("/api/v1/sessions", json={"title": "Fresh Day Test"}).json()["data"]
    sid = sess["id"]

    # Populate activity, task, customer, report, interaction, and an active pending clarification
    client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "I have to visit ABC Enterprises at 10 AM and prepare quotations by 5 PM",
            "source": "voice",
            "occurred_at": now_iso,
        },
    )
    client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "I visited ABC Enterprises and they requested a 10% discount",
            "source": "voice",
            "occurred_at": now_iso,
        },
    )
    # Trigger a pending clarification in the other session (missing customer) before clearing
    clar_turn = client.post(
        f"/api/v1/sessions/{other_sess['id']}/utterances",
        json={
            "transcript": "They asked for an annual contract",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert clar_turn["status"] == "needs_clarification"

    # Verify non-empty before clear
    assert len(client.get("/api/v1/customers").json()["data"]) >= 1
    assert len(client.get("/api/v1/reports").json()["data"]) >= 1
    assert len(client.get("/api/v1/tasks").json()["data"]) >= 1
    assert len(client.get("/api/v1/planned-activities").json()["data"]) >= 1

    # Ask to clear everything to start a new fresh day (even while pending clarification is active)
    r_clear = client.post(
        f"/api/v1/sessions/{other_sess['id']}/utterances",
        json={
            "transcript": "clear everything to start a new fresh day",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r_clear["status"] == "completed"
    assert r_clear["extraction"]["intent"] == "clear_workspace"
    assert r_clear["action_result"]["action"] == "cleared_workspace"
    assert "fresh day" in r_clear["assistant_message"]["text"].lower()

    # Every database table and previous session should be wiped
    assert client.get("/api/v1/customers").json()["data"] == []
    assert client.get("/api/v1/reports").json()["data"] == []
    assert client.get("/api/v1/tasks").json()["data"] == []
    assert client.get("/api/v1/planned-activities").json()["data"] == []

    sessions_after = client.get("/api/v1/sessions").json()["data"]
    assert len(sessions_after) == 1
    assert sessions_after[0]["id"] == other_sess["id"]
    assert sessions_after[0]["id"] != sid
    assert sessions_after[0]["pending_clarification"] is None
    assert len(sessions_after[0]["transcript_history"]) == 2

    # Asking about today right after works cleanly on empty DB
    r_today = client.post(
        f"/api/v1/sessions/{other_sess['id']}/utterances",
        json={
            "transcript": "what do I have planned for today?",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert "no scheduled activities" in r_today["assistant_message"]["text"].lower()


def test_delete_individual_company_report_via_voice_and_api(client: TestClient) -> None:
    now_iso = "2026-12-15T18:40:00+00:00"
    sess = client.post("/api/v1/sessions", json={"title": "Delete Report Test"}).json()["data"]
    sid = sess["id"]

    # Create reports for two companies
    r_abc = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "I visited ABC Enterprises and they want a 10% discount",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    abc_rep_id = r_abc["action_result"]["report_id"]

    r_xyz = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "I met XYZ Technologies and they want SAP integration",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    xyz_rep_id = r_xyz["action_result"]["report_id"]

    # Voice command deletes only ABC Enterprises' report, leaving XYZ Technologies intact
    r_del = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "delete the report for ABC Enterprises",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r_del["status"] == "completed"
    assert r_del["extraction"]["intent"] == "delete_report"
    assert r_del["action_result"]["action"] == "deleted_report"
    assert r_del["action_result"]["report_id"] == abc_rep_id

    remaining_reports = client.get("/api/v1/reports").json()["data"]
    assert [r["id"] for r in remaining_reports] == [xyz_rep_id]

    # REST DELETE deletes the remaining individual report cleanly
    del_resp = client.delete(f"/api/v1/reports/{xyz_rep_id}")
    assert del_resp.status_code == 200
    assert client.get("/api/v1/reports").json()["data"] == []


def test_live_llm_failure_falls_back_cleanly_to_deterministic_backup(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx
    from app.config import get_settings
    import app.services.llm_extractor as llm_mod

    # Enable live gemini config, then force HTTP 429 failures to verify instant backup fallback
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    get_settings.cache_clear()

    class _FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, *args, **kwargs):
            req = httpx.Request("POST", str(url))
            resp = httpx.Response(429, request=req, json={"error": {"message": "Quota exceeded"}})
            raise httpx.HTTPStatusError("429 Too Many Requests", request=req, response=resp)

    monkeypatch.setattr(llm_mod.httpx, "Client", _FailingClient)

    sess = client.post("/api/v1/sessions", json={"title": "Fallback Test"}).json()["data"]
    sid = sess["id"]
    now_iso = "2026-12-15T18:50:00+00:00"

    r1 = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "I visited ABC Enterprises and they requested a 10% discount",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r1["status"] == "completed"
    assert r1["action_result"]["action"] == "created_report"
    assert r1["action_result"]["customer_name"] == "ABC Enterprises"

    r2 = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={"transcript": "What is ABC Enterprises expecting?", "source": "voice", "occurred_at": now_iso},
    ).json()["data"]
    assert r2["status"] == "completed"
    assert "10% discount" in r2["assistant_message"]["text"].lower()


def test_stale_session_id_recovers_cleanly_on_utterance(client: TestClient) -> None:
    stale_id = "f83320b1-d4ea-4e4d-b975-bdf905acc9bb"
    resp = client.post(
        f"/api/v1/sessions/{stale_id}/utterances",
        json={"transcript": "What do I have planned for today?", "source": "voice"},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["session"]["id"] == stale_id
    assert "no scheduled activities" in data["assistant_message"]["text"].lower()


def test_spaced_acronyms_company_isolation_and_schedule_followup_context(client: TestClient) -> None:
    sess = client.post("/api/v1/sessions", json={"title": "Natural Flow"}).json()["data"]
    sid = sess["id"]
    now_iso = "2026-12-15T09:00:00+00:00"

    # 1. Spaced acronyms in daily plan split into 3 scheduled activities + 1 task
    r_plan = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "yes I have to visit ABC Enterprises at 10:00 a.m. meet x y z Technology at 12 p.m. and call pick you are Industries at 3 p.m. I also need to prepare quotations by 5:00 p.m.",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r_plan["status"] == "completed"
    assert len(client.get("/api/v1/planned-activities").json()["data"]) == 3
    assert len(client.get("/api/v1/tasks").json()["data"]) == 1

    # 2. "I visit to a b c Enterprises..." normalizes to ABC Enterprises
    r_abc = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "I visit to a b c Enterprises the interested in our premium enterprise software",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r_abc["action_result"]["customer_name"] == "ABC Enterprises"

    # 3. "I am at xyz Technology..." creates XYZ Technology (must NOT overwrite with active customer ABC Enterprises!)
    r_xyz = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "I am at xyz Technology the like the product demonstration but the want to know whether our software supports SAP integration they want a technical discussion with our team",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    assert r_xyz["action_result"]["customer_name"] == "XYZ Technology"
    assert "consolidated report" in r_xyz["assistant_message"]["text"].lower()

    # 4. "yes schedule it" -> asks when -> "today 5:00 p.m." preserves activity title instead of naming it "today 5:00 p.m."
    r_pqr = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={
            "transcript": "I called pqr Industries they are interested in our basic package but the want to understand the implementation timeline before decided",
            "source": "voice",
            "occurred_at": now_iso,
        },
    ).json()["data"]
    pqr_cid = r_pqr["action_result"]["customer_id"]

    r_ask_when = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={"transcript": "yes schedule it", "source": "voice", "occurred_at": now_iso},
    ).json()["data"]
    assert r_ask_when["status"] == "needs_clarification"
    assert "when would you like me to schedule" in r_ask_when["assistant_message"]["text"].lower()

    r_sched = client.post(
        f"/api/v1/sessions/{sid}/utterances",
        json={"transcript": "today 5:00 p.m.", "source": "voice", "occurred_at": now_iso},
    ).json()["data"]
    assert r_sched["status"] == "completed"
    assert r_sched["action_result"]["action"] == "scheduled_activity"
    act = client.get(f"/api/v1/planned-activities/{r_sched['action_result']['activity_id']}").json()["data"]
    assert act["customer_id"] == pqr_cid
    assert "today 5:00" not in act["title"].lower()
    assert "implementation timeline" in act["title"].lower()
    assert act["activity_date"] == "2026-12-15"
    assert act["activity_time"] == "17:00:00"


def test_conversational_reply_receives_full_report_context_when_live(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import httpx
    from app.config import get_settings
    import app.services.llm_extractor as llm_mod

    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "gemini-3.5-flash-lite")
    get_settings.cache_clear()

    captured_prompts: list[str] = []

    class _MockGeminiClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, *args, **kwargs):
            user_txt = kwargs["json"]["contents"][0]["parts"][0]["text"]
            captured_prompts.append(user_txt)
            req = httpx.Request("POST", str(url))
            if "known_customers" in user_txt:
                payload = {
                    "intent": "customer_update",
                    "customer_name": "ABC Enterprises",
                    "company_name": "ABC Enterprises",
                    "report_category": "Pricing Discussion",
                    "interaction_summary": "ABC Enterprises wants a 10% discount on the enterprise plan.",
                    "customer_requirements": ["10% discount"],
                    "objections": ["Price is too high"],
                    "competitor_mentions": [],
                    "buying_signals": ["Interested in enterprise plan"],
                    "commitments": [],
                    "follow_up_actions": [],
                    "deadlines": [],
                    "missing_information": [],
                    "confidence": 0.95,
                }
            elif "existing_summary" in user_txt:
                payload = {
                    "title": "ABC Enterprises — Pricing Discussion",
                    "summary": "ABC Enterprises is interested in the enterprise plan but requested a 10% discount.",
                    "structured_data": {"requirements": ["10% discount"], "objections": ["Price is too high"]},
                    "report_change": "Created pricing discussion report",
                }
            else:
                payload = {
                    "reply": "I logged ABC Enterprises' pricing update and the 10% discount request. Did they mention their target decision date or budget range?"
                }
            return httpx.Response(
                200,
                request=req,
                json={"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]},
            )

    monkeypatch.setattr(llm_mod.httpx, "Client", _MockGeminiClient)

    sess = client.post("/api/v1/sessions", json={"title": "AI Chat Context"}).json()["data"]
    res = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "I visited ABC Enterprises and they want a 10% discount on our enterprise plan."},
    ).json()["data"]

    assert res["status"] == "completed"
    assert "budget range" in res["assistant_message"]["text"]
    # Verify the final composer call received full customer_reports grounding context
    composer_payload = json.loads(captured_prompts[-1])
    assert composer_payload["grounding_context"]["customer"]["name"] == "ABC Enterprises"
    assert len(composer_payload["grounding_context"]["customer_reports"]) == 1


def test_affirmative_yes_yes_creates_contextual_task_instead_of_scheduling_yes(client, db_session_factory, monkeypatch):
    """Replying 'yes yes' after assistant offers a follow-up task must create that task with due date, never ask 'When would you like me to schedule Yes?'."""
    from app.config import get_settings
    from app.models import ConversationSession, Customer, Report

    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    get_settings.cache_clear()

    sess = client.post("/api/v1/sessions", json={"title": "Apex Follow-up"}).json()["data"]
    with db_session_factory() as db_session:
        cust = Customer(name="Apex Distributors", status="Active")
        db_session.add(cust)
        db_session.flush()
        cust_id = cust.id
        rep = Report(
            customer_id=cust.id,
            title="Apex Distributors",
            category="Customer Report",
            status="In Progress",
            summary="Apex Distributors raised pricing concerns and requested an annual discount.",
            structured_data={"follow_up_actions": ["Follow up on annual discount proposal"]},
        )
        db_session.add(rep)
        db_session.flush()

        db_sess = db_session.get(ConversationSession, sess["id"])
        assert db_sess is not None
        db_sess.active_customer_id = cust.id
        db_sess.active_report_id = rep.id
        db_sess.transcript_history = [
            {
                "id": "u1",
                "role": "user",
                "source": "Voice",
                "text": "I met Apex Distributors. They have pricing concerns and asked for an annual discount. Remind me to follow up next month.",
                "timestamp": "2026-12-16T11:40:00+00:00",
            },
            {
                "id": "a1",
                "role": "assistant",
                "source": "Voice",
                "text": "I've updated the report for Apex Distributors with their pricing concerns and annual discount request. Since you mentioned reminding you to follow up next month, should I go ahead and set a task for that?",
                "timestamp": "2026-12-16T11:40:05+00:00",
                "customer_id": cust.id,
                "report_id": rep.id,
            },
        ]
        db_session.commit()

    res = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "yes yes", "source": "voice", "occurred_at": "2026-12-16T11:41:00+00:00"},
    ).json()["data"]

    assert res["status"] == "completed"
    assert res["action_result"]["action"] == "created_task"
    assert res["action_result"]["customer_id"] == cust_id
    assert "when would you like me to schedule" not in res["assistant_message"]["text"].lower()

    tasks = client.get("/api/v1/tasks").json()["data"]
    apex_tasks = [t for t in tasks if t["customer_id"] == cust_id]
    assert len(apex_tasks) == 1
    assert "follow up" in apex_tasks[0]["title"].lower()
    assert "yes" not in apex_tasks[0]["title"].lower()
    assert apex_tasks[0]["due_at"] is not None
    assert apex_tasks[0]["due_at"].startswith("2027-01-16")

    # Declining with 'no thanks' must also not create any bogus task
    res_no = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "no thanks", "source": "voice", "occurred_at": "2026-12-16T11:42:00+00:00"},
    ).json()["data"]
    assert res_no["action_result"]["action"] == "none"
    assert len(client.get("/api/v1/tasks").json()["data"]) == 1


def test_compound_schedule_and_create_task_british_summary_and_explicit_task_command(client, monkeypatch):
    """Compound schedule+task utterances must persist BOTH PlannedActivity and Task, explicit title commands must create a task, and 'no summarise the day' must trigger daily summary."""
    from app.config import get_settings

    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    get_settings.cache_clear()

    sess = client.post("/api/v1/sessions", json={"title": "Compound Workflow"}).json()["data"]

    # 1. Create BrightPath Technologies
    client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "I met with BrightPath Technologies today. They want automated approval workflows and role-based access.",
            "source": "text",
            "occurred_at": "2026-12-16T11:55:00+00:00",
        },
    )

    # 2. Compound schedule demo + create prep task
    r_bp = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": (
                "Yes, schedule a technical demo with BrightPath Technologies for tomorrow at 2 PM. "
                "Also, create a task for me to prepare a demo covering automated approval workflows, "
                "role-based access, and real-time tracking before the meeting."
            ),
            "source": "text",
            "occurred_at": "2026-12-16T11:56:00+00:00",
        },
    ).json()["data"]
    assert r_bp["status"] == "completed"
    assert r_bp["action_result"]["action"] == "scheduled_activity"

    acts = client.get("/api/v1/planned-activities").json()["data"]
    tasks = client.get("/api/v1/tasks").json()["data"]
    assert len(acts) == 1
    assert acts[0]["customer_name"] == "BrightPath Technologies"
    assert acts[0]["activity_date"] == "2026-12-17"
    assert acts[0]["activity_time"].startswith("14:00")

    assert len(tasks) == 1
    assert tasks[0]["customer_name"] == "BrightPath Technologies"
    assert "automated approval workflows" in tasks[0]["title"].lower()
    assert tasks[0]["due_at"] is not None

    # 3. Apex Distributors report + compound schedule & prep task
    client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": "I met with Apex Distributors today. They distribute consumer electronics and want an order management demo.",
            "source": "text",
            "occurred_at": "2026-12-16T11:57:00+00:00",
        },
    )
    r_ap = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": (
                "Alright, schedule the Apex Distributors product demo for Friday at 11 AM. "
                "Also create a task for me to prepare a data migration plan and a sample inventory synchronization walkthrough by Thursday evening."
            ),
            "source": "text",
            "occurred_at": "2026-12-16T11:58:00+00:00",
        },
    ).json()["data"]
    assert r_ap["status"] == "completed"
    assert len(client.get("/api/v1/planned-activities").json()["data"]) == 2
    all_tasks = client.get("/api/v1/tasks").json()["data"]
    assert len(all_tasks) == 2
    assert any(t["customer_name"] == "Apex Distributors" and "migration plan" in t["title"].lower() for t in all_tasks)

    # 4. Explicit 'with the title "..."' task command must create a task, not a report interaction
    bp_before = len(client.get("/api/v1/reports/1").json()["data"]["interactions"])
    r_explicit = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": (
                'I don\'t see the BrightPath Technologies preparation task in my pending tasks. '
                'Please create it now with the title "Prepare technical demo for BrightPath Technologies". '
                'Set its deadline before tomorrow\'s 2 PM demo.'
            ),
            "source": "text",
            "occurred_at": "2026-12-16T11:59:00+00:00",
        },
    ).json()["data"]
    assert r_explicit["action_result"]["action"] == "created_task"
    assert len(client.get("/api/v1/tasks").json()["data"]) == 3
    assert any(t["title"] == "Prepare technical demo for BrightPath Technologies" for t in client.get("/api/v1/tasks").json()["data"])
    assert len(client.get("/api/v1/reports/1").json()["data"]["interactions"]) == bp_before

    # 5. 'no summarise the day' must run end-of-day summary
    r_sum = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={"transcript": "no summarise the day", "source": "text", "occurred_at": "2026-12-16T12:00:00+00:00"},
    ).json()["data"]
    assert r_sum["action_result"]["action"] == "summary"
    assert r_sum["action_result"]["details"]["daily_summary"]["metrics"]["pending_followups"] == 3









