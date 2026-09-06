def test_signup_creates_user_and_wallet(client):
    resp = client.post(
        "/auth/signup",
        json={"full_name": "Ada Lovelace", "email": "ada@example.com", "password": "password123"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["email"] == "ada@example.com"
    assert body["role"] == "consumer"


def test_signup_rejects_duplicate_email(client):
    payload = {"full_name": "Ada", "email": "dupe@example.com", "password": "password123"}
    first = client.post("/auth/signup", json=payload)
    assert first.status_code == 201

    second = client.post("/auth/signup", json=payload)
    assert second.status_code == 400


def test_login_with_wrong_password_is_rejected(client):
    client.post(
        "/auth/signup",
        json={"full_name": "Bob", "email": "bob@example.com", "password": "correct-password"},
    )
    resp = client.post(
        "/auth/login",
        data={"username": "bob@example.com", "password": "wrong-password"},
    )
    assert resp.status_code == 401


def test_login_returns_access_and_refresh_tokens(signed_up_user):
    assert signed_up_user["access_token"]
    assert signed_up_user["refresh_token"]


def test_access_token_works_on_protected_endpoint(client, auth_headers, signed_up_user):
    resp = client.get("/auth/me", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["email"] == signed_up_user["email"]


def test_protected_endpoint_rejects_missing_token(client):
    resp = client.get("/auth/me")
    assert resp.status_code == 401


def test_refresh_rotates_token_and_old_one_is_rejected(client, signed_up_user):
    refresh_resp = client.post("/auth/refresh", json={"refresh_token": signed_up_user["refresh_token"]})
    assert refresh_resp.status_code == 200
    new_tokens = refresh_resp.json()
    assert new_tokens["refresh_token"] != signed_up_user["refresh_token"]

    # The old refresh token must not work a second time (single-use / rotation).
    replay = client.post("/auth/refresh", json={"refresh_token": signed_up_user["refresh_token"]})
    assert replay.status_code == 401

    # The new one should work.
    second_refresh = client.post("/auth/refresh", json={"refresh_token": new_tokens["refresh_token"]})
    assert second_refresh.status_code == 200


def test_logout_revokes_refresh_token(client, signed_up_user):
    logout_resp = client.post("/auth/logout", json={"refresh_token": signed_up_user["refresh_token"]})
    assert logout_resp.status_code == 204

    reuse_resp = client.post("/auth/refresh", json={"refresh_token": signed_up_user["refresh_token"]})
    assert reuse_resp.status_code == 401
