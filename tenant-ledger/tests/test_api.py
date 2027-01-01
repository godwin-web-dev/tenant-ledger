from datetime import datetime, timezone

def payload(external_id="cust-001", client_ref="client-A", amount_minor=12500):
    return {"client_ref": client_ref, "external_id": external_id,
            "transaction_type": "deposit", "amount_minor": amount_minor,
            "currency": "INR", "occurred_at": datetime.now(timezone.utc).isoformat()}

def test_create_and_balance_are_tenant_scoped(client):
    r = client.post("/transactions", headers={"X-Firm-ID": "firm-a"}, json=payload())
    assert r.status_code == 201
    assert client.get("/clients/client-A/balance", headers={"X-Firm-ID": "firm-a"}).json()["balances_minor"]["INR"] == 12500
    assert client.get("/transactions", headers={"X-Firm-ID": "firm-b"}).json() == []

def test_duplicate_is_rejected_per_firm(client):
    assert client.post("/transactions", headers={"X-Firm-ID": "firm-a"}, json=payload()).status_code == 201
    assert client.post("/transactions", headers={"X-Firm-ID": "firm-a"}, json=payload()).status_code == 409
    assert client.post("/transactions", headers={"X-Firm-ID": "firm-b"}, json=payload()).status_code == 201

def test_invalid_amount_is_rejected(client):
    data = payload(amount_minor=-1)
    assert client.post("/transactions", headers={"X-Firm-ID": "firm-a"}, json=data).status_code == 422

def test_reversal_preserves_original(client):
    original = client.post("/transactions", headers={"X-Firm-ID": "firm-a"}, json=payload()).json()
    reversal = client.post(f"/transactions/{original['id']}/reverse",
        headers={"X-Firm-ID": "firm-a"}, json={"external_id": "reverse-001", "reason": "entered incorrectly"})
    assert reversal.status_code == 201
    assert reversal.json()["reversal_of_id"] == original["id"]
    balance = client.get("/clients/client-A/balance", headers={"X-Firm-ID": "firm-a"}).json()
    assert balance["balances_minor"]["INR"] == 0

def test_bulk_import_is_partial(client):
    rows = [payload("bulk-1"), payload("bulk-2", amount_minor=-10)]
    result = client.post("/transactions/import", headers={"X-Firm-ID": "firm-a"}, json={"rows": rows})
    assert result.status_code == 200
    body = result.json()
    assert len(body["accepted_ids"]) == 1
    assert len(body["rejected"]) == 1
