import jwt

from app.config import settings

USER = {"username": "alice", "email": "Alice@Example.com", "password": "s3cret-pass"}


def register(client, **overrides):
    return client.post("/api/v1/auth/register", json={**USER, **overrides})


def login(client, username="alice", password="s3cret-pass"):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def test_register_returns_user_without_password(client):
    resp = register(client)
    assert resp.status_code == 201
    body = resp.json()["data"]
    assert body["username"] == "alice"
    assert body["email"] == "alice@example.com"  # normalised to lowercase
    assert "password" not in body and "hashed_password" not in body


def test_register_duplicate_username_or_email_is_409(client):
    register(client)
    assert register(client, email="other@example.com").status_code == 409
    assert register(client, username="bob", email="ALICE@example.com").status_code == 409


def test_register_validates_input(client):
    assert register(client, password="short").status_code == 422
    assert register(client, email="not-an-email").status_code == 422
    assert register(client, username="has spaces").status_code == 422


def test_login_with_username_or_email(client):
    register(client)
    assert login(client).status_code == 200
    assert login(client, username="alice@example.com").status_code == 200


def test_login_wrong_password_or_unknown_user_is_401(client):
    register(client)
    assert login(client, password="wrong-pass").status_code == 401
    assert login(client, username="nobody").status_code == 401


def test_me_with_token(client):
    register(client)
    token = login(client).json()["data"]["access_token"]

    resp = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json()["data"]["username"] == "alice"


def test_me_without_or_with_bad_token_is_401(client):
    assert client.get("/api/v1/users/me").status_code == 401
    bad = {"Authorization": "Bearer not-a-real-token"}
    assert client.get("/api/v1/users/me", headers=bad).status_code == 401


def test_me_with_token_signed_by_wrong_key_is_401(client):
    user_id = register(client).json()["data"]["id"]  # a real user's id...
    # ...but signed with the wrong key, so the token must be rejected.
    forged = jwt.encode({"sub": user_id}, "some-other-secret-key-of-32-bytes!!", algorithm="HS256")
    assert client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_expired_token_is_401(client):
    user_id = register(client).json()["data"]["id"]
    expired = jwt.encode({"sub": user_id, "exp": 0}, settings.secret_key, algorithm="HS256")
    assert client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_token_with_non_uuid_subject_is_401(client):
    register(client)
    token = jwt.encode({"sub": "1", "type": "access"}, settings.secret_key, algorithm="HS256")
    assert client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


# ---------- email verification flag ----------


def test_new_user_is_not_verified(client):
    assert register(client).json()["data"]["is_verified"] is False

    token = login(client).json()["data"]["access_token"]
    me = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"}).json()["data"]
    assert me["is_verified"] is False


def test_cannot_mark_yourself_verified_when_registering(client):
    # UserCreate has no is_verified field, so this extra key is ignored.
    assert register(client, is_verified=True).json()["data"]["is_verified"] is False


def test_is_verified_is_not_shown_on_public_author_info(client):
    register(client)
    token = login(client).json()["data"]["access_token"]
    post = client.post(
        "/api/v1/posts",
        json={"title": "t", "content": "c"},
        headers={"Authorization": f"Bearer {token}"},
    ).json()["data"]
    assert set(post["author"]) == {"id", "username", "display_name", "avatar_url"}


# ---------- login request format ----------


def test_login_takes_json_not_form_data(client):
    register(client)
    form = client.post("/api/v1/auth/login", data={"username": "alice", "password": "s3cret-pass"})
    assert form.status_code == 422


def test_login_requires_both_fields(client):
    resp = client.post("/api/v1/auth/login", json={"username": "alice"})
    assert resp.status_code == 422
    assert [d["field"] for d in resp.json()["error"]["details"]] == ["password"]

    resp = client.post("/api/v1/auth/login", json={"username": "", "password": ""})
    assert {d["field"] for d in resp.json()["error"]["details"]} == {"username", "password"}


def test_login_docs_show_only_username_and_password():
    from app.main import app

    spec = app.openapi()
    body = spec["paths"]["/api/v1/auth/login"]["post"]["requestBody"]["content"]
    assert list(body) == ["application/json"]
    ref = body["application/json"]["schema"]["$ref"].rsplit("/", 1)[1]
    assert set(spec["components"]["schemas"][ref]["properties"]) == {"username", "password"}
