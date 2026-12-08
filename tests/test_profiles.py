import pytest

API = "/api/v1"


@pytest.fixture
def alice(make_user):
    return make_user("alice")


def test_profile_starts_empty_and_is_public(client, alice):
    resp = client.get(f"{API}/users/alice")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["username"] == "alice"
    assert data["display_name"] is None and data["bio"] is None and data["avatar_url"] is None
    assert "email" not in data and "is_verified" not in data


def test_unknown_user_404(client):
    assert client.get(f"{API}/users/nobody").status_code == 404


def test_update_profile(client, alice):
    body = {"display_name": "Alice Smith", "bio": "I write.", "avatar_url": "https://img.example.com/a.png"}
    resp = client.patch(f"{API}/users/me", json=body, headers=alice)
    assert resp.status_code == 200
    me = resp.json()["data"]
    assert me["display_name"] == "Alice Smith"
    assert me["avatar_url"] == "https://img.example.com/a.png"
    assert me["email"] == "alice@example.com"  # /me is private, so it has the email

    # Only sent fields change; null clears one.
    client.patch(f"{API}/users/me", json={"bio": None}, headers=alice)
    data = client.get(f"{API}/users/alice").json()["data"]
    assert data["bio"] is None and data["display_name"] == "Alice Smith"


def test_author_on_posts_shows_profile(client, alice):
    client.patch(f"{API}/users/me", json={"display_name": "Alice S"}, headers=alice)
    post = client.post(f"{API}/posts", json={"title": "t", "content": "c"}, headers=alice).json()["data"]
    assert post["author"]["display_name"] == "Alice S"
    assert "email" not in post["author"]


@pytest.mark.parametrize(
    "body",
    [
        {"avatar_url": "not a url"},
        {"avatar_url": "javascript:alert(1)"},
        {"display_name": ""},
        {"bio": "x" * 501},
    ],
)
def test_profile_validation(client, alice, body):
    assert client.patch(f"{API}/users/me", json=body, headers=alice).status_code == 422


def test_update_needs_login(client):
    assert client.patch(f"{API}/users/me", json={"bio": "x"}).status_code == 401


def test_post_count_counts_published_only(client, alice):
    client.post(f"{API}/posts", json={"title": "a", "content": "c", "is_published": True}, headers=alice)
    client.post(f"{API}/posts", json={"title": "b", "content": "c"}, headers=alice)
    assert client.get(f"{API}/users/alice").json()["data"]["post_count"] == 1


@pytest.mark.parametrize("name", ["me", "ME", "admin"])
def test_reserved_usernames(client, name):
    resp = client.post(
        f"{API}/auth/register",
        json={"username": name, "email": "x@example.com", "password": "long-enough-1"},
    )
    assert resp.status_code == 422


def test_posts_have_excerpt_and_reading_time(client, alice):
    body = {"title": "t", "content": "## Intro\n\nHello **there**"}
    post = client.post(f"{API}/posts", json=body, headers=alice).json()["data"]
    assert post["content"] == body["content"]  # Markdown stored as written
    assert post["excerpt"] == "Intro Hello there"
    assert post["reading_time_minutes"] == 1
