def _deposit(client, headers, amount, idem_key=None):
    hdrs = dict(headers)
    if idem_key:
        hdrs["Idempotency-Key"] = idem_key
    return client.post("/wallet/deposit", headers=hdrs, json={"amount": amount})


def test_deposit_increases_balance(client, auth_headers):
    resp = _deposit(client, auth_headers, 5000)
    assert resp.status_code == 200
    assert resp.json()["balance_after"] == 5000.0

    wallet = client.get("/wallet/me", headers=auth_headers).json()
    assert wallet["balance"] == 5000.0


def test_deposit_with_repeated_idempotency_key_does_not_double_credit(client, auth_headers):
    first = _deposit(client, auth_headers, 1000, idem_key="dep-abc")
    second = _deposit(client, auth_headers, 1000, idem_key="dep-abc")
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]  # same transaction replayed

    wallet = client.get("/wallet/me", headers=auth_headers).json()
    assert wallet["balance"] == 1000.0  # not 2000


def test_deposit_without_idempotency_key_is_not_deduplicated(client, auth_headers):
    _deposit(client, auth_headers, 500)
    _deposit(client, auth_headers, 500)

    wallet = client.get("/wallet/me", headers=auth_headers).json()
    assert wallet["balance"] == 1000.0  # two separate deposits


def test_transfer_moves_money_between_users(client, auth_headers, signed_up_user):
    _deposit(client, auth_headers, 1000)

    recipient_email = "recipient@example.com"
    client.post(
        "/auth/signup",
        json={"full_name": "Recipient", "email": recipient_email, "password": "password123"},
    )

    resp = client.post(
        "/wallet/transfer",
        headers=auth_headers,
        json={"recipient_email": recipient_email, "amount": 300},
    )
    assert resp.status_code == 200
    assert resp.json()["balance_after"] == 700.0

    sender_wallet = client.get("/wallet/me", headers=auth_headers).json()
    assert sender_wallet["balance"] == 700.0

    recipient_login = client.post(
        "/auth/login", data={"username": recipient_email, "password": "password123"}
    ).json()
    recipient_wallet = client.get(
        "/wallet/me", headers={"Authorization": f"Bearer {recipient_login['access_token']}"}
    ).json()
    assert recipient_wallet["balance"] == 300.0


def test_transfer_fails_with_insufficient_balance(client, auth_headers):
    client.post(
        "/auth/signup",
        json={"full_name": "Recipient2", "email": "recipient2@example.com", "password": "password123"},
    )
    resp = client.post(
        "/wallet/transfer",
        headers=auth_headers,
        json={"recipient_email": "recipient2@example.com", "amount": 100},
    )
    assert resp.status_code == 400


def test_transfer_to_self_is_rejected(client, auth_headers, signed_up_user):
    _deposit(client, auth_headers, 1000)
    resp = client.post(
        "/wallet/transfer",
        headers=auth_headers,
        json={"recipient_email": signed_up_user["email"], "amount": 100},
    )
    assert resp.status_code == 400


def test_transfer_to_unknown_recipient_returns_404(client, auth_headers):
    _deposit(client, auth_headers, 1000)
    resp = client.post(
        "/wallet/transfer",
        headers=auth_headers,
        json={"recipient_email": "nobody@example.com", "amount": 100},
    )
    assert resp.status_code == 404


def test_transaction_history_lists_all_entries(client, auth_headers):
    _deposit(client, auth_headers, 100)
    _deposit(client, auth_headers, 200)

    history = client.get("/wallet/transactions", headers=auth_headers).json()
    assert len(history) == 2
    assert {t["amount"] for t in history} == {100.0, 200.0}
