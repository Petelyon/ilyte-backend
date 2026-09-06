"""
Shared pytest fixtures.

Key design choice: each test gets its own fresh SQLite file-backed DB
(not the dev lytepay.db, and not a shared in-memory DB — SQLite's
":memory:" mode doesn't play well with multiple connections, and
FastAPI's TestClient can open more than one). Tables are created
directly from the models for speed; we don't run Alembic migrations
in tests — migration correctness is checked separately by actually
running `alembic upgrade head` in CI (see README).

Rate limiting is disabled in tests: it's tested explicitly in
test_rate_limiting.py against a real limiter instance, but leaving it
on globally would make unrelated tests flaky depending on execution
order/speed.
"""
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app import models  # noqa: F401 - ensures all tables are registered


@pytest.fixture()
def db_session(tmp_path):
    db_path = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    session = TestSessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db_session):
    # Rate limiting is per-process global state (slowapi's Limiter) —
    # disable it for the general test client so unrelated tests can't
    # trip each other's limits depending on run order. See
    # test_rate_limiting.py for a client that leaves it on.
    from app.main import app

    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    app.state.limiter.enabled = False

    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        app.state.limiter.enabled = True  # restore so other tests (e.g. rate-limit tests) see it on


def unique_email() -> str:
    return f"user_{uuid.uuid4().hex[:10]}@example.com"


@pytest.fixture()
def signed_up_user(client):
    """Creates a user and returns (email, password, access_token, refresh_token)."""
    email = unique_email()
    password = "password123"
    resp = client.post(
        "/auth/signup",
        json={"full_name": "Test User", "email": email, "password": password},
    )
    assert resp.status_code == 201, resp.text

    login = client.post(
        "/auth/login",
        data={"username": email, "password": password},
    )
    assert login.status_code == 200, login.text
    tokens = login.json()
    return {
        "email": email,
        "password": password,
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
    }


@pytest.fixture()
def auth_headers(signed_up_user):
    return {"Authorization": f"Bearer {signed_up_user['access_token']}"}
