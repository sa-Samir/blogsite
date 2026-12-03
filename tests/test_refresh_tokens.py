import hashlib
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.config import settings
from app.models import RefreshToken, utc_now


@pytest.fixture
def alice(client):
    client.post(
        "/api/v1/auth/register",
        json={"username": "alice", "email": "alice@example.com", "password": "pass-12345"},
    )


def login(client, username="alice", password="pass-12345") -> dict:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def refresh(client, refresh_token: str):
    return client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})


def me(client, access_token: str):
    return client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {access_token}"})


# ---------- login ----------


def test_login_returns_access_and_refresh_tokens(client, alice):
    tokens = login(client)
    assert set(tokens) == {"access_token", "refresh_token", "token_type", "expires_in"}
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] == settings.access_token_expire_minutes * 60
    assert tokens["access_token"] != tokens["refresh_token"]


def test_refresh_tokens_are_stored_hashed(client, alice, db):
    raw = login(client)["refresh_token"]
    row = db.scalar(select(RefreshToken))
    assert row.token_hash == hashlib.sha256(raw.encode()).hexdigest()
    assert raw not in row.token_hash


def test_each_login_is_its_own_session(client, alice):
    first, second = login(client), login(client)
    assert first["refresh_token"] != second["refresh_token"]
    # Both work independently.
    assert refresh(client, first["refresh_token"]).status_code == 200
    assert refresh(client, second["refresh_token"]).status_code == 200


# ---------- refreshing ----------


def test_refresh_gives_a_working_new_pair(client, alice):
    old = login(client)

    resp = refresh(client, old["refresh_token"])
    assert resp.status_code == 200
    new = resp.json()["data"]
    assert resp.json()["message"] == "Tokens refreshed"
    assert new["refresh_token"] != old["refresh_token"]

    assert me(client, new["access_token"]).json()["data"]["username"] == "alice"
    assert refresh(client, new["refresh_token"]).status_code == 200  # chain continues


def test_a_refresh_token_works_only_once(client, alice):
    tokens = login(client)
    assert refresh(client, tokens["refresh_token"]).status_code == 200

    resp = refresh(client, tokens["refresh_token"])
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "unauthorized"


def test_reusing_an_old_token_logs_out_the_whole_session(client, alice):
    stolen = login(client)["refresh_token"]
    # The real user refreshes and gets a new token...
    current = refresh(client, stolen).json()["data"]["refresh_token"]
    # ...then an attacker tries the copy they stole earlier.
    assert refresh(client, stolen).status_code == 401
    # Reuse detected: the real user's newer token is revoked too.
    assert refresh(client, current).status_code == 401


def test_reuse_only_affects_that_session(client, alice):
    session_a, session_b = login(client), login(client)  # e.g. phone and laptop
    refresh(client, session_a["refresh_token"])
    refresh(client, session_a["refresh_token"])  # reuse in session A

    assert refresh(client, session_b["refresh_token"]).status_code == 200


def test_expired_refresh_token_is_401(client, alice, db):
    tokens = login(client)
    row = db.scalar(select(RefreshToken))
    row.expires_at = utc_now() - timedelta(seconds=1)
    db.commit()

    assert refresh(client, tokens["refresh_token"]).status_code == 401


@pytest.mark.parametrize("bad", ["garbage", "x" * 43])
def test_unknown_refresh_token_is_401(client, bad):
    assert refresh(client, bad).status_code == 401


def test_refresh_requires_a_token(client):
    assert client.post("/api/v1/auth/refresh", json={}).status_code == 422
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": ""}).status_code == 422


# ---------- tokens can't be swapped ----------


def test_refresh_token_is_not_an_access_token(client, alice):
    tokens = login(client)
    assert me(client, tokens["refresh_token"]).status_code == 401


def test_access_token_is_not_a_refresh_token(client, alice):
    tokens = login(client)
    assert refresh(client, tokens["access_token"]).status_code == 401


# ---------- logout ----------


def test_logout_revokes_the_refresh_token(client, alice):
    tokens = login(client)
    resp = client.post("/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert resp.status_code == 200
    assert resp.json() == {"message": "Logged out", "data": None}

    assert refresh(client, tokens["refresh_token"]).status_code == 401


def test_logout_twice_or_with_unknown_token_is_fine(client, alice):
    tokens = login(client)
    for token in [tokens["refresh_token"], tokens["refresh_token"], "unknown"]:
        assert client.post("/api/v1/auth/logout", json={"refresh_token": token}).status_code == 200


def test_logout_only_ends_that_session(client, alice):
    phone, laptop = login(client), login(client)
    client.post("/api/v1/auth/logout", json={"refresh_token": phone["refresh_token"]})
    assert refresh(client, laptop["refresh_token"]).status_code == 200


def test_logout_all_revokes_every_session_of_that_user_only(client, alice):
    phone, laptop = login(client), login(client)
    client.post(
        "/api/v1/auth/register",
        json={"username": "bob", "email": "bob@example.com", "password": "pass-12345"},
    )
    bob = login(client, "bob")

    resp = client.post(
        "/api/v1/auth/logout-all", headers={"Authorization": f"Bearer {phone['access_token']}"}
    )
    assert resp.status_code == 200

    assert refresh(client, phone["refresh_token"]).status_code == 401
    assert refresh(client, laptop["refresh_token"]).status_code == 401
    assert refresh(client, bob["refresh_token"]).status_code == 200  # bob untouched


def test_logout_all_requires_login(client):
    assert client.post("/api/v1/auth/logout-all").status_code == 401
