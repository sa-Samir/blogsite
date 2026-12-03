"""Every endpoint lives under /api/<version>/."""

from app.api import CURRENT_VERSION, VERSIONS
from app.config import API_V1_PATH
from app.main import app


def test_version_list(client):
    resp = client.get("/api")
    assert resp.status_code == 200
    assert resp.json() == {
        "message": "API versions",
        "data": {"versions": ["v1"], "current": "v1"},
    }
    assert CURRENT_VERSION in VERSIONS


def test_every_endpoint_is_versioned():
    # Only the welcome page and the version list may live outside /api/v1.
    unversioned = {"/", "/api"}
    for path in app.openapi()["paths"]:
        assert path in unversioned or path.startswith("/api/v1/"), path


def test_old_unprefixed_paths_are_gone(client):
    assert client.get("/posts").status_code == 404
    assert client.post("/auth/login", json={"username": "a", "password": "b"}).status_code == 404


def test_api_v1_path_constant_matches_the_routes():
    # The email link is built from API_V1_PATH; make sure it points at a real route.
    assert f"{API_V1_PATH}/auth/verify-email" in app.openapi()["paths"]
