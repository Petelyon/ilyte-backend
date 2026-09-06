def test_report_outage_and_read_it_back(client, auth_headers):
    resp = client.post(
        "/outages",
        headers=auth_headers,
        json={"area_name": "Yaba", "suspected_cause": "transformer_fault", "description": "Sparks seen"},
    )
    assert resp.status_code == 201

    listing = client.get("/outages/area/Yaba").json()
    assert len(listing) == 1
    assert listing[0]["suspected_cause"] == "transformer_fault"


def test_area_summary_reports_most_common_cause(client, auth_headers):
    client.post("/outages", headers=auth_headers, json={"area_name": "Ikeja", "suspected_cause": "breaker_trip"})
    client.post("/outages", headers=auth_headers, json={"area_name": "Ikeja", "suspected_cause": "breaker_trip"})
    client.post("/outages", headers=auth_headers, json={"area_name": "Ikeja", "suspected_cause": "unknown"})

    summary = client.get("/outages/area/Ikeja/summary").json()
    assert summary["report_count_last_24h"] == 3
    assert summary["likely_cause"] == "breaker_trip"


def test_area_summary_with_no_reports(client):
    summary = client.get("/outages/area/NoReportsHere/summary").json()
    assert summary["report_count_last_24h"] == 0
    assert summary["likely_cause"] == "unknown"


def test_merchant_payment_moves_money_from_customer_to_merchant(client, auth_headers):
    client.post("/wallet/deposit", headers=auth_headers, json={"amount": 2000})

    client.post(
        "/auth/signup",
        json={"full_name": "Shop Owner", "email": "shop@example.com", "password": "password123", "role": "merchant"},
    )
    shop_login = client.post(
        "/auth/login", data={"username": "shop@example.com", "password": "password123"}
    ).json()
    shop_headers = {"Authorization": f"Bearer {shop_login['access_token']}"}
    merchant_id = client.post(
        "/merchants", headers=shop_headers, json={"business_name": "Test Shop", "category": "retail"}
    ).json()["id"]

    resp = client.post(
        "/merchants/pay",
        headers=auth_headers,
        json={"merchant_id": merchant_id, "amount": 750, "note": "Groceries"},
    )
    assert resp.status_code == 200
    assert resp.json()["balance_after"] == 1250.0

    merchant_wallet = client.get("/wallet/me", headers=shop_headers).json()
    assert merchant_wallet["balance"] == 750.0


def test_merchant_payment_idempotency_key_prevents_double_charge(client, auth_headers):
    client.post("/wallet/deposit", headers=auth_headers, json={"amount": 2000})
    client.post(
        "/auth/signup",
        json={"full_name": "Shop2", "email": "shop2@example.com", "password": "password123", "role": "merchant"},
    )
    shop_login = client.post(
        "/auth/login", data={"username": "shop2@example.com", "password": "password123"}
    ).json()
    shop_headers = {"Authorization": f"Bearer {shop_login['access_token']}"}
    merchant_id = client.post(
        "/merchants", headers=shop_headers, json={"business_name": "Shop2", "category": "retail"}
    ).json()["id"]

    headers = dict(auth_headers, **{"Idempotency-Key": "pay-once"})
    client.post("/merchants/pay", headers=headers, json={"merchant_id": merchant_id, "amount": 500})
    client.post("/merchants/pay", headers=headers, json={"merchant_id": merchant_id, "amount": 500})

    payer_wallet = client.get("/wallet/me", headers=auth_headers).json()
    assert payer_wallet["balance"] == 1500.0  # charged only once


def test_cannot_create_two_merchant_profiles_for_same_user(client, auth_headers):
    first = client.post("/merchants", headers=auth_headers, json={"business_name": "A", "category": "retail"})
    second = client.post("/merchants", headers=auth_headers, json={"business_name": "B", "category": "retail"})
    assert first.status_code == 201
    assert second.status_code == 400


def test_get_my_merchant_returns_own_profile(client, auth_headers):
    created = client.post(
        "/merchants", headers=auth_headers, json={"business_name": "My Shop", "category": "retail"}
    ).json()

    resp = client.get("/merchants/me", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["id"] == created["id"]
    assert resp.json()["business_name"] == "My Shop"


def test_get_my_merchant_404_when_no_profile_yet(client, auth_headers):
    resp = client.get("/merchants/me", headers=auth_headers)
    assert resp.status_code == 404


def test_get_my_merchant_is_not_shadowed_by_merchant_id_route(client, auth_headers):
    # Regression check for route-ordering: /me must not be matched as
    # /{merchant_id} with merchant_id="me".
    client.post("/merchants", headers=auth_headers, json={"business_name": "Shop", "category": "retail"})
    resp = client.get("/merchants/me", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["business_name"] == "Shop"
