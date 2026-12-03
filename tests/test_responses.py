"""Every successful response must have the same shape:

    {"message": str, "data": <result or null>}

(Errors are {"message", "error"}; see test_errors.py.)
"""

import re

from app.main import app


def assert_success(resp, status_code: int = 200):
    assert resp.status_code == status_code, resp.text
    body = resp.json()
    assert set(body) == {"message", "data"}, body
    assert isinstance(body["message"], str) and body["message"]
    return body["data"]


def test_every_success_response_uses_the_envelope(client, outbox):
    # Walk through the whole API, the way a frontend would.
    assert assert_success(client.get("/")) is None

    user = assert_success(
        client.post(
            "/api/v1/auth/register",
            json={"username": "alice", "email": "alice@example.com", "password": "pass-12345"},
        ),
        201,
    )
    assert user["username"] == "alice"

    token = assert_success(
        client.post("/api/v1/auth/login", json={"username": "alice", "password": "pass-12345"})
    )
    assert token["token_type"] == "bearer"
    headers = {"Authorization": f"Bearer {token['access_token']}"}

    assert assert_success(client.get("/api/v1/users/me", headers=headers))["id"] == user["id"]

    assert assert_success(client.post("/api/v1/auth/resend-verification", headers=headers), 202) is None
    link_token = re.search(r"token=(\S+)", outbox[-1].get_body(("plain",)).get_content()).group(1)
    assert assert_success(client.get("/api/v1/auth/verify-email", params={"token": link_token})) is None

    post = assert_success(
        client.post("/api/v1/posts", json={"title": "Hi", "content": "c", "is_published": True}, headers=headers),
        201,
    )
    assert assert_success(client.get(f"/api/v1/posts/{post['slug']}"))["id"] == post["id"]
    assert assert_success(client.get("/api/v1/posts"))["total"] == 1
    assert assert_success(client.get("/api/v1/users/me/posts", headers=headers))["total"] == 1
    assert assert_success(
        client.patch(f"/api/v1/posts/{post['id']}", json={"title": "Hey"}, headers=headers)
    )["title"] == "Hey"
    assert assert_success(client.delete(f"/api/v1/posts/{post['id']}", headers=headers)) is None

    new_tokens = assert_success(
        client.post("/api/v1/auth/refresh", json={"refresh_token": token["refresh_token"]})
    )
    assert assert_success(
        client.post("/api/v1/auth/logout", json={"refresh_token": new_tokens["refresh_token"]})
    ) is None
    assert assert_success(client.post("/api/v1/auth/logout-all", headers=headers)) is None


def test_register_never_returns_the_password_hash(client):
    resp = client.post(
        "/api/v1/auth/register",
        json={"username": "alice", "email": "alice@example.com", "password": "pass-12345"},
    )
    assert "hashed_password" not in resp.text
    assert "pass-12345" not in resp.text


def test_docs_describe_the_envelope():
    """/docs should show {"message", "data"} for every successful response."""
    spec = app.openapi()
    for path, methods in spec["paths"].items():
        for method, operation in methods.items():
            success = next(code for code in operation["responses"] if code.startswith("2"))
            schema_ref = operation["responses"][success]["content"]["application/json"]["schema"]["$ref"]
            schema = spec["components"]["schemas"][schema_ref.rsplit("/", 1)[1]]
            assert set(schema["properties"]) == {"message", "data"}, f"{method.upper()} {path}"


def test_docs_offer_only_the_paste_a_token_login():
    schemes = app.openapi()["components"]["securitySchemes"]
    assert list(schemes) == ["HTTPBearer"]
