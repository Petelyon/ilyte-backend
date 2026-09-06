"""
Rate limiting is disabled in the shared `client` fixture (see conftest)
so unrelated tests can't trip each other's limits. This file uses its
own client with the limiter left on, specifically to verify the limits
themselves work.
"""
from fastapi.testclient import TestClient

from app.database import get_db


def test_signup_is_rate_limited_per_ip(db_session):
    from app.main import app

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    # Deliberately do NOT disable the limiter here.

    with TestClient(app) as client:
        statuses = []
        for i in range(7):
            resp = client.post(
                "/auth/signup",
                json={
                    "full_name": f"Spammer {i}",
                    "email": f"spammer{i}@example.com",
                    "password": "password123",
                },
            )
            statuses.append(resp.status_code)

    app.dependency_overrides.clear()

    assert statuses.count(201) == 5  # signup limit is 5/minute
    assert statuses.count(429) == 2
