"""Shared test setup: every test gets a fresh, empty in-memory database."""

import os

# Tests must not depend on your real .env, so give them their own secret.
# This has to happen BEFORE app modules are imported (they read settings).
os.environ["SECRET_KEY"] = "test-secret-key-that-is-at-least-32-bytes-long"
# A fixed frontend origin for the CORS tests (not whatever your .env says).
os.environ["CORS_ORIGINS"] = "https://frontend.example.com"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app


@pytest.fixture
def testing_session():
    """A session factory for a fresh, empty in-memory database."""
    # StaticPool keeps one connection so the in-memory DB survives across requests.
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False)


@pytest.fixture
def db(testing_session):
    """A session on the SAME database the client uses, so a test can look at
    or change rows directly (e.g. to make a token expire)."""
    session = testing_session()
    yield session
    session.close()


@pytest.fixture
def client(testing_session):
    TestingSession = testing_session

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # Swap the real database for the test one.
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def make_user(client):
    """Factory: make_user("alice") registers + logs in, returns auth headers.

    Usage in a test:
        alice = make_user("alice")
        client.post("/api/v1/posts", json={...}, headers=alice)
    """

    def _make_user(username: str) -> dict[str, str]:
        password = "test-password-123"
        client.post(
            "/api/v1/auth/register",
            json={"username": username, "email": f"{username}@example.com", "password": password},
        )
        resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
        return {"Authorization": f"Bearer {resp.json()['data']['access_token']}"}

    return _make_user


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
    """Catch every email instead of sending it. autouse=True: applies to ALL
    tests automatically, so no test can ever send real email, whatever
    EMAILS_ENABLED says in your .env.

    Tests that care about emails take `outbox` as an argument and read it:
        assert outbox[0]["To"] == "alice@example.com"
    """
    sent = []
    monkeypatch.setattr("app.mailer.deliver", sent.append)
    return sent
