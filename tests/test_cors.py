"""CORS: browsers only let a website call this API if the response carries
Access-Control-Allow-Origin for that website's origin."""

from app.config import Settings
from app.database import get_db
from app.main import app

ALLOWED = "https://frontend.example.com"  # set in conftest.py
OTHER = "https://evil.example.com"


def preflight(client, origin):
    # Before a cross-site POST with JSON or an Authorization header, the
    # browser first sends this OPTIONS request and checks the answer.
    return client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )


def test_preflight_from_allowed_origin(client):
    resp = preflight(client, ALLOWED)
    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == ALLOWED
    allowed_headers = resp.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers and "content-type" in allowed_headers


def test_preflight_from_other_origin_is_refused(client):
    resp = preflight(client, OTHER)
    assert resp.status_code == 400
    assert "access-control-allow-origin" not in resp.headers


def test_normal_response_has_cors_header(client):
    resp = client.get("/api/v1/posts", headers={"Origin": ALLOWED})
    assert resp.headers["access-control-allow-origin"] == ALLOWED


def test_error_responses_have_cors_header(client):
    resp = client.get("/api/v1/posts/nope", headers={"Origin": ALLOWED})
    assert resp.status_code == 404
    assert resp.headers["access-control-allow-origin"] == ALLOWED


def test_crash_500_still_has_cors_header(client):
    """Without this, the browser shows "CORS error" and hides the real 500."""

    def broken_database():
        raise RuntimeError("database is down")

    app.dependency_overrides[get_db] = broken_database
    resp = client.get("/api/v1/posts", headers={"Origin": ALLOWED})
    assert resp.status_code == 500
    assert resp.json()["error"]["code"] == "internal_error"
    assert resp.headers["access-control-allow-origin"] == ALLOWED


def test_cors_origins_setting_forgives_common_mistakes():
    settings = Settings(
        secret_key="x",
        cors_origins=' "https://a.example.com/" , http://localhost:5173 ,, ',
    )
    assert settings.cors_origin_list == ["https://a.example.com", "http://localhost:5173"]
