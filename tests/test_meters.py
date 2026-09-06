def _link_meter(client, headers, **overrides):
    payload = {
        "meter_number": overrides.pop("meter_number", "04512233445"),
        "label": "Home",
        "auto_topup_enabled": False,
        "low_balance_threshold_kwh": 10.0,
        "auto_topup_amount_naira": 1000.0,
    }
    payload.update(overrides)
    return client.post("/meters", headers=headers, json=payload)


def test_link_meter(client, auth_headers):
    resp = _link_meter(client, auth_headers)
    assert resp.status_code == 201
    assert resp.json()["meter_number"] == "04512233445"
    assert resp.json()["current_units_kwh"] == 0.0


def test_cannot_link_same_meter_number_twice(client, auth_headers):
    _link_meter(client, auth_headers, meter_number="04512299999")
    resp = _link_meter(client, auth_headers, meter_number="04512299999")
    assert resp.status_code == 400


def test_purchase_token_debits_wallet_and_credits_meter(client, auth_headers):
    client.post("/wallet/deposit", headers=auth_headers, json={"amount": 2000})
    meter_id = _link_meter(client, auth_headers).json()["id"]

    resp = client.post(
        f"/meters/{meter_id}/purchase-token",
        headers=auth_headers,
        json={"amount_naira": 500},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["amount_naira"] == 500.0
    assert body["units_kwh"] > 0
    assert len(body["token_code"]) == 20  # mock 20-digit token, matches real STS format

    wallet = client.get("/wallet/me", headers=auth_headers).json()
    assert wallet["balance"] == 1500.0

    meter = client.get("/meters", headers=auth_headers).json()[0]
    assert meter["current_units_kwh"] == body["units_kwh"]


def test_purchase_token_fails_with_insufficient_balance(client, auth_headers):
    meter_id = _link_meter(client, auth_headers).json()["id"]
    resp = client.post(
        f"/meters/{meter_id}/purchase-token",
        headers=auth_headers,
        json={"amount_naira": 500},
    )
    assert resp.status_code == 400


def test_purchase_token_idempotency_key_prevents_double_purchase(client, auth_headers):
    client.post("/wallet/deposit", headers=auth_headers, json={"amount": 2000})
    meter_id = _link_meter(client, auth_headers).json()["id"]
    headers = dict(auth_headers, **{"Idempotency-Key": "buy-once"})

    first = client.post(f"/meters/{meter_id}/purchase-token", headers=headers, json={"amount_naira": 500})
    second = client.post(f"/meters/{meter_id}/purchase-token", headers=headers, json={"amount_naira": 500})
    assert first.json()["id"] == second.json()["id"]

    wallet = client.get("/wallet/me", headers=auth_headers).json()
    assert wallet["balance"] == 1500.0  # only charged once


def test_cannot_access_another_users_meter(client, auth_headers):
    meter_id = _link_meter(client, auth_headers).json()["id"]

    client.post(
        "/auth/signup",
        json={"full_name": "Other User", "email": "other@example.com", "password": "password123"},
    )
    other_login = client.post(
        "/auth/login", data={"username": "other@example.com", "password": "password123"}
    ).json()
    other_headers = {"Authorization": f"Bearer {other_login['access_token']}"}

    resp = client.post(
        f"/meters/{meter_id}/purchase-token", headers=other_headers, json={"amount_naira": 100}
    )
    assert resp.status_code == 403


def test_simulate_reading_records_usage_and_updates_meter(client, auth_headers):
    client.post("/wallet/deposit", headers=auth_headers, json={"amount": 2000})
    meter_id = _link_meter(client, auth_headers).json()["id"]
    client.post(f"/meters/{meter_id}/purchase-token", headers=auth_headers, json={"amount_naira": 1000})

    before = client.get("/meters", headers=auth_headers).json()[0]["current_units_kwh"]
    reading = client.post(f"/meters/{meter_id}/simulate-reading", headers=auth_headers)
    assert reading.status_code == 200

    after = client.get("/meters", headers=auth_headers).json()[0]["current_units_kwh"]
    assert after <= before  # usage should have decreased (or stayed same, never increased by itself)


def test_auto_topup_fires_when_units_drop_below_threshold(client, auth_headers):
    client.post("/wallet/deposit", headers=auth_headers, json={"amount": 5000})
    # High threshold (within the allowed range) guarantees the very
    # first simulated reading trips it.
    meter_id = _link_meter(
        client, auth_headers, auto_topup_enabled=True, low_balance_threshold_kwh=1000
    ).json()["id"]

    client.post(f"/meters/{meter_id}/simulate-reading", headers=auth_headers)

    meter = client.get("/meters", headers=auth_headers).json()[0]
    # Units should have gone UP overall (auto-topup added more than the tiny simulated usage removed).
    assert meter["current_units_kwh"] > 0

    wallet = client.get("/wallet/me", headers=auth_headers).json()
    assert wallet["balance"] < 5000.0  # auto-topup spent money


def test_meter_status_includes_prediction_fields(client, auth_headers):
    client.post("/wallet/deposit", headers=auth_headers, json={"amount": 2000})
    meter_id = _link_meter(client, auth_headers).json()["id"]
    client.post(f"/meters/{meter_id}/purchase-token", headers=auth_headers, json={"amount_naira": 1000})

    resp = client.get(f"/meters/{meter_id}/status", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert "predicted_days_remaining" in body
    assert "average_daily_usage_kwh" in body
    assert body["meter"]["id"] == meter_id
