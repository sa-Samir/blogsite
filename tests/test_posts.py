import uuid

import pytest


@pytest.fixture
def alice(make_user):
    return make_user("alice")


@pytest.fixture
def bob(make_user):
    return make_user("bob")


def new_post(client, headers, **fields):
    body = {"title": "Hello", "content": "Body", **fields}
    resp = client.post("/api/v1/posts", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


def titles(resp):
    return [p["title"] for p in resp.json()["data"]["items"]]


# ---------- creating ----------


def test_create_post_sets_author_from_token(client, alice):
    post = new_post(client, alice)
    assert post["author"]["username"] == "alice"
    assert "email" not in post["author"]  # authors' emails stay private
    assert post["is_published"] is False


def test_create_post_requires_login(client):
    resp = client.post("/api/v1/posts", json={"title": "x", "content": "y"})
    assert resp.status_code == 401


def test_cannot_choose_author_in_body(client, alice, bob):
    # Even if the client tries to send bob's id as author_id, it's ignored.
    bob_id = client.get("/api/v1/users/me", headers=bob).json()["data"]["id"]
    post = new_post(client, alice, author_id=bob_id)
    assert post["author"]["username"] == "alice"


def test_invalid_input_returns_422(client, alice):
    resp = client.post("/api/v1/posts", json={"title": "", "content": "c"}, headers=alice)
    assert resp.status_code == 422


# ---------- slugs ----------


def test_slug_is_made_from_title(client, alice):
    assert new_post(client, alice, title="Hello, World!")["slug"] == "hello-world"


def test_duplicate_titles_get_numbered_slugs(client, alice, bob):
    assert new_post(client, alice, title="Same")["slug"] == "same"
    assert new_post(client, bob, title="Same")["slug"] == "same-2"
    assert new_post(client, alice, title="Same")["slug"] == "same-3"


def test_draft_slug_follows_title_changes(client, alice):
    post = new_post(client, alice, title="First idea")
    resp = client.patch(f"/api/v1/posts/{post['id']}", json={"title": "Better idea"}, headers=alice)
    assert resp.json()["data"]["slug"] == "better-idea"


def test_published_slug_is_frozen(client, alice):
    post = new_post(client, alice, title="Launch day", is_published=True)
    resp = client.patch(f"/api/v1/posts/{post['id']}", json={"title": "Launch day!!"}, headers=alice)
    assert resp.json()["data"]["title"] == "Launch day!!"
    assert resp.json()["data"]["slug"] == "launch-day"  # old links keep working


def test_renaming_draft_to_its_own_title_keeps_slug(client, alice):
    post = new_post(client, alice, title="Same")
    resp = client.patch(f"/api/v1/posts/{post['id']}", json={"title": "Same"}, headers=alice)
    assert resp.json()["data"]["slug"] == "same"  # not "same-2"


# ---------- reading ----------


def test_list_only_shows_published(client, alice):
    new_post(client, alice, title="Draft")
    new_post(client, alice, title="Live", is_published=True)
    assert titles(client.get("/api/v1/posts")) == ["Live"]


def test_list_is_paginated_with_total(client, alice):
    for i in range(5):
        new_post(client, alice, title=f"Post {i}", is_published=True)

    body = client.get("/api/v1/posts", params={"skip": 1, "limit": 2}).json()["data"]
    assert body["total"] == 5
    assert (body["skip"], body["limit"]) == (1, 2)
    # Newest first: Post 4, [Post 3, Post 2], Post 1, Post 0
    assert [p["title"] for p in body["items"]] == ["Post 3", "Post 2"]


def test_list_rejects_bad_pagination(client):
    assert client.get("/api/v1/posts", params={"limit": 0}).status_code == 422
    assert client.get("/api/v1/posts", params={"limit": 101}).status_code == 422
    assert client.get("/api/v1/posts", params={"skip": -1}).status_code == 422


def test_list_filter_by_author(client, alice, bob):
    new_post(client, alice, title="A", is_published=True)
    new_post(client, bob, title="B", is_published=True)

    resp = client.get("/api/v1/posts", params={"author": "bob"})
    assert titles(resp) == ["B"]
    assert resp.json()["data"]["total"] == 1


def test_published_post_is_public_by_slug(client, alice):
    post = new_post(client, alice, title="Public one", is_published=True)
    resp = client.get("/api/v1/posts/public-one")
    assert resp.status_code == 200
    assert resp.json()["data"]["id"] == post["id"]


def test_draft_only_visible_to_author(client, alice, bob):
    draft = new_post(client, alice)
    url = f"/api/v1/posts/{draft['slug']}"

    assert client.get(url, headers=alice).status_code == 200
    assert client.get(url, headers=bob).status_code == 404
    assert client.get(url).status_code == 404  # anonymous


def test_my_posts_includes_drafts_and_only_mine(client, alice, bob):
    new_post(client, alice, title="Alice draft")
    new_post(client, alice, title="Alice live", is_published=True)
    new_post(client, bob, title="Bob live", is_published=True)

    resp = client.get("/api/v1/users/me/posts", headers=alice)
    assert set(titles(resp)) == {"Alice draft", "Alice live"}
    assert resp.json()["data"]["total"] == 2
    assert client.get("/api/v1/users/me/posts").status_code == 401


def test_missing_post_returns_404(client, alice):
    assert client.get("/api/v1/posts/no-such-post").status_code == 404
    missing = uuid.uuid4()  # a valid UUID that no post has
    assert client.patch(f"/api/v1/posts/{missing}", json={"title": "x"}, headers=alice).status_code == 404
    assert client.delete(f"/api/v1/posts/{missing}", headers=alice).status_code == 404


def test_ids_are_uuids(client, alice):
    post = new_post(client, alice)
    assert uuid.UUID(post["id"]).version == 4
    assert uuid.UUID(post["author"]["id"]).version == 4


def test_malformed_id_is_422(client, alice):
    resp = client.patch("/api/v1/posts/123", json={"title": "x"}, headers=alice)
    assert resp.status_code == 422
    assert resp.json()["error"]["details"][0]["field"] == "post_id"


# ---------- updating & deleting ----------


def test_author_can_update(client, alice):
    post = new_post(client, alice, title="Old", content="c")

    resp = client.patch(f"/api/v1/posts/{post['id']}", json={"title": "New"}, headers=alice)
    assert resp.status_code == 200
    assert resp.json()["data"]["title"] == "New"
    assert resp.json()["data"]["content"] == "c"  # untouched field stays the same


def test_other_user_cannot_update_or_delete(client, alice, bob):
    post = new_post(client, alice, is_published=True)
    url = f"/api/v1/posts/{post['id']}"

    assert client.patch(url, json={"title": "Hacked"}, headers=bob).status_code == 403
    assert client.delete(url, headers=bob).status_code == 403
    assert client.get(f"/api/v1/posts/{post['slug']}").json()["data"]["title"] == "Hello"  # unchanged


def test_update_and_delete_require_login(client, alice):
    post = new_post(client, alice)
    url = f"/api/v1/posts/{post['id']}"

    assert client.patch(url, json={"title": "x"}).status_code == 401
    assert client.delete(url).status_code == 401


def test_author_can_delete(client, alice):
    post = new_post(client, alice)

    resp = client.delete(f"/api/v1/posts/{post['id']}", headers=alice)
    assert resp.status_code == 200
    assert resp.json() == {"message": "Post deleted", "data": None}
    assert client.get(f"/api/v1/posts/{post['slug']}", headers=alice).status_code == 404


def test_bad_token_on_public_endpoint_is_401(client, alice):
    # A broken login should be reported, not silently treated as anonymous.
    post = new_post(client, alice, is_published=True)
    bad = {"Authorization": "Bearer garbage"}
    assert client.get(f"/api/v1/posts/{post['slug']}", headers=bad).status_code == 401
