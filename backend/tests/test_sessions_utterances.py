"""Tests for complete multi-sentence utterance submission on ConversationSession."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_submit_complete_multi_sentence_utterance(client: TestClient) -> None:
    cust = client.post("/api/v1/customers", json={"name": "Acme Logistics"}).json()["data"]
    rep = client.post(
        "/api/v1/reports",
        json={
            "customer_id": cust["id"],
            "title": "Q4 Fleet Pricing",
            "category": "Pricing Discussion",
            "summary": "Initial 80-seat pricing inquiry.",
        },
    ).json()["data"]
    sess = client.post("/api/v1/sessions", json={"title": "Voice Test"}).json()["data"]

    multi_sentence = (
        "Spoke with Sarah Chen at Acme Logistics today. "
        "They confirmed 120 seats across four regional hubs and want a 12 percent annual discount. "
        "Send the revised annual quote before Friday."
    )
    res = client.post(
        f"/api/v1/sessions/{sess['id']}/utterances",
        json={
            "transcript": multi_sentence,
            "source": "voice",
            "idempotency_key": "sess-utt-1",
        },
    )
    assert res.status_code == 200
    body = res.json()["data"]
    assert body["status"] == "completed"
    assert body["extraction"]["intent"] == "customer_update"
    assert body["extraction"]["report_category"] == "Pricing Discussion"
    assert body["action_result"]["action"] == "updated_report"
    assert body["action_result"]["report_id"] == rep["id"]
    assert body["user_message"]["text"] == multi_sentence
    assert len(body["session"]["transcript_history"]) == 2
