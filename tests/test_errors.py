"""Every error response must have the same shape:

    {"message": str, "error": {"code": str, "details": [...]}}
"""

import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.errors import register_error_handlers


def assert_error(resp, status_code: int, code: str, message: str | None = None):
    assert resp.status_code == status_code, resp.text
    body = resp.json()
    assert set(body) == {"message", "error"}
    assert set(body["error"]) == {"code", "details"}
    assert body["error"]["code"] == code
    assert isinstance(body["message"], str) and body["message"]
    if message is not None:
        assert body["message"] == message
    return body


def test_not_found(client):
    assert_error(client.get("/api/v1/posts/nope"), 404, "not_found", "Post not found")


def test_unknown_url(client):
    assert_error(client.get("/does-not-exist"), 404, "not_found")


def test_wrong_method(client):
    assert_error(client.put(f"/api/v1/posts/{uuid.uuid4()}", json={}), 405, "method_not_allowed")


def test_unauthorized_keeps_www_authenticate_header(client):
    resp = client.get("/api/v1/users/me")
    assert_error(resp, 401, "unauthorized")
    assert resp.headers["www-authenticate"] == "Bearer"


def test_wrong_password(client, make_user):
    make_user("alice")
    resp = client.post("/api/v1/auth/login", json={"username": "alice", "password": "wrong-pass"})
    assert_error(resp, 401, "unauthorized", "Incorrect username or password")


def test_forbidden(client, make_user):
    alice, bob = make_user("alice"), make_user("bob")
    post = client.post("/api/v1/posts", json={"title": "t", "content": "c"}, headers=alice).json()["data"]
    resp = client.delete(f"/api/v1/posts/{post['id']}", headers=bob)
    assert_error(resp, 403, "forbidden", "You can only change your own posts")


def test_conflict(client, make_user):
    make_user("alice")
    resp = client.post(
        "/api/v1/auth/register",
        json={"username": "alice", "email": "new@example.com", "password": "pass-12345"},
    )
    assert_error(resp, 409, "conflict")


def test_validation_error_lists_each_bad_field(client):
    resp = client.post(
        "/api/v1/auth/register", json={"username": "a", "email": "nope", "password": "short"}
    )
    body = assert_error(resp, 422, "validation_error", "Request validation failed")

    by_field = {d["field"]: d for d in body["error"]["details"]}
    assert set(by_field) == {"username", "email", "password"}
    assert by_field["username"]["location"] == "body"
    assert "at least 3 characters" in by_field["username"]["message"]


def test_validation_error_in_query_params(client):
    body = assert_error(client.get("/api/v1/posts", params={"limit": 0}), 422, "validation_error")
    assert body["error"]["details"] == [
        {"field": "limit", "location": "query", "message": "Input should be greater than or equal to 1"}
    ]


def test_missing_body_has_no_field(client, make_user):
    alice = make_user("alice")
    body = assert_error(client.post("/api/v1/posts", headers=alice), 422, "validation_error")
    assert body["error"]["details"][0]["field"] is None
    assert body["error"]["details"][0]["location"] == "body"


def test_unexpected_crash_is_500_without_leaking_details():
    # A tiny separate app, so we can add an endpoint that crashes on purpose.
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret database password is hunter2")

    # raise_server_exceptions=False: behave like a real server and return the
    # 500 response, instead of re-raising the error into the test.
    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get("/boom")
    assert_error(resp, 500, "internal_error", "Something went wrong on our side")
    assert "hunter2" not in resp.text
