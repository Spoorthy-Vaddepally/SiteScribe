"""Tests for Customer CRUD, search, and error validation."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_customer_full_crud_and_search(client: TestClient) -> None:
    # Create
    c1 = client.post(
        "/api/v1/customers",
        json={
            "name": "Orion Bio",
            "company": "Orion Biosciences Inc.",
            "contact_name": "Dr. Maya Lin",
            "contact_role": "VP Clinical Ops",
            "email": "maya@orionbio.example",
            "segment": "Biotech",
            "status": "Prospect",
        },
    )
    assert c1.status_code == 201
    cid = c1.json()["data"]["id"]
    assert c1.json()["data"]["created_at"] is not None

    # Create second customer
    client.post("/api/v1/customers", json={"name": "Summit Freight", "status": "Active"})

    # Search by query
    search = client.get("/api/v1/customers", params={"q": "Orion"})
    assert search.status_code == 200
    assert search.json()["meta"]["total"] == 1
    assert search.json()["data"][0]["id"] == cid

    # Read single
    get_res = client.get(f"/api/v1/customers/{cid}")
    assert get_res.status_code == 200
    assert get_res.json()["data"]["contact_name"] == "Dr. Maya Lin"

    # Update
    upd = client.patch(f"/api/v1/customers/{cid}", json={"status": "Active", "segment": "Enterprise"})
    assert upd.status_code == 200
    assert upd.json()["data"]["status"] == "Active"
    assert upd.json()["data"]["segment"] == "Enterprise"

    # Delete
    del_res = client.delete(f"/api/v1/customers/{cid}")
    assert del_res.status_code == 200
    assert del_res.json()["data"]["deleted"] is True

    # Confirm 404 after delete
    missing = client.get(f"/api/v1/customers/{cid}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"


def test_customer_validation_errors(client: TestClient) -> None:
    bad = client.post("/api/v1/customers", json={"name": "", "status": "InvalidStatus"})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "VALIDATION_ERROR"
