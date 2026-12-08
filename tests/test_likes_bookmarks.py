import uuid

import pytest
from sqlalchemy import select

from app.models import Bookmark, PostLike

API = "/api/v1"


@pytest.fixture
def alice(make_user):
    return make_user("alice")


@pytest.fixture
def bob(make_user):
    return make_user("bob")


def new_post(client, headers, title="Hello", published=True):
    body = {"title": title, "content": "Body", "is_published": published}
    return client.post(f"{API}/posts", json=body, headers=headers).json()["data"]


def like(client, headers, post_id):
    return client.put(f"{API}/posts/{post_id}/like", headers=headers)


# ---------- likes ----------


def test_like_and_unlike(client, alice, bob):
    post = new_post(client, alice)
    resp = like(client, bob, post["id"])
    assert resp.status_code == 200
    assert resp.json()["data"] == {"liked": True, "like_count": 1}

    resp = client.delete(f"{API}/posts/{post['id']}/like", headers=bob)
    assert resp.json()["data"] == {"liked": False, "like_count": 0}


def test_like_is_idempotent(client, alice, bob, db):
    post = new_post(client, alice)
    like(client, bob, post["id"])
    assert like(client, bob, post["id"]).json()["data"]["like_count"] == 1
    assert len(db.scalars(select(PostLike)).all()) == 1
    # Unliking twice is fine too.
    client.delete(f"{API}/posts/{post['id']}/like", headers=bob)
    assert client.delete(f"{API}/posts/{post['id']}/like", headers=bob).status_code == 200


def test_like_needs_login(client, alice):
    post = new_post(client, alice)
    assert client.put(f"{API}/posts/{post['id']}/like").status_code == 401


def test_cannot_like_drafts_or_missing(client, alice, bob):
    draft = new_post(client, alice, published=False)
    assert like(client, bob, draft["id"]).status_code == 404
    assert like(client, bob, uuid.uuid4()).status_code == 404


def test_like_count_and_liked_by_me_on_posts(client, alice, bob):
    post = new_post(client, alice)
    like(client, alice, post["id"])
    like(client, bob, post["id"])

    as_bob = client.get(f"{API}/posts/{post['slug']}", headers=bob).json()["data"]
    assert as_bob["like_count"] == 2 and as_bob["liked_by_me"] is True

    client.delete(f"{API}/posts/{post['id']}/like", headers=bob)
    as_bob = client.get(f"{API}/posts", headers=bob).json()["data"]["items"][0]
    assert as_bob["like_count"] == 1 and as_bob["liked_by_me"] is False

    anonymous = client.get(f"{API}/posts").json()["data"]["items"][0]
    assert anonymous["liked_by_me"] is False


def test_sort_popular(client, alice, bob):
    a = new_post(client, alice, "A")
    b = new_post(client, alice, "B")
    new_post(client, alice, "C")
    like(client, alice, a["id"])
    like(client, bob, a["id"])
    like(client, bob, b["id"])
    items = client.get(f"{API}/posts?sort=popular").json()["data"]["items"]
    assert [p["title"] for p in items] == ["A", "B", "C"]


# ---------- bookmarks ----------


def test_bookmark_and_list(client, alice, bob):
    first = new_post(client, alice, "First")
    second = new_post(client, alice, "Second")
    client.put(f"{API}/posts/{first['id']}/bookmark", headers=bob)
    resp = client.put(f"{API}/posts/{second['id']}/bookmark", headers=bob)
    assert resp.json()["data"] == {"bookmarked": True}

    page = client.get(f"{API}/users/me/bookmarks", headers=bob).json()["data"]
    assert [p["title"] for p in page["items"]] == ["Second", "First"]  # newest saved first
    assert all(p["bookmarked_by_me"] for p in page["items"])

    # Bookmarks are private.
    assert client.get(f"{API}/users/me/bookmarks", headers=alice).json()["data"]["total"] == 0


def test_remove_bookmark(client, alice, bob):
    post = new_post(client, alice)
    client.put(f"{API}/posts/{post['id']}/bookmark", headers=bob)
    resp = client.delete(f"{API}/posts/{post['id']}/bookmark", headers=bob)
    assert resp.json()["data"] == {"bookmarked": False}
    assert client.get(f"{API}/users/me/bookmarks", headers=bob).json()["data"]["total"] == 0


def test_bookmarked_by_me_on_post(client, alice, bob):
    post = new_post(client, alice)
    client.put(f"{API}/posts/{post['id']}/bookmark", headers=bob)
    assert client.get(f"{API}/posts/{post['slug']}", headers=bob).json()["data"]["bookmarked_by_me"] is True
    assert client.get(f"{API}/posts/{post['slug']}", headers=alice).json()["data"]["bookmarked_by_me"] is False


def test_unpublished_bookmark_hidden_but_removable(client, alice, bob):
    post = new_post(client, alice)
    client.put(f"{API}/posts/{post['id']}/bookmark", headers=bob)
    client.patch(f"{API}/posts/{post['id']}", json={"is_published": False}, headers=alice)

    assert client.get(f"{API}/users/me/bookmarks", headers=bob).json()["data"]["total"] == 0
    assert client.delete(f"{API}/posts/{post['id']}/bookmark", headers=bob).status_code == 200


def test_deleting_post_removes_likes_and_bookmarks(client, alice, bob, db):
    post = new_post(client, alice)
    like(client, bob, post["id"])
    client.put(f"{API}/posts/{post['id']}/bookmark", headers=bob)
    client.delete(f"{API}/posts/{post['id']}", headers=alice)
    assert db.scalar(select(PostLike)) is None
    assert db.scalar(select(Bookmark)) is None


def test_cors_allows_put(client):
    resp = client.options(
        f"{API}/posts/x/like",
        headers={"Origin": "https://frontend.example.com", "Access-Control-Request-Method": "PUT"},
    )
    assert resp.status_code == 200
    assert "PUT" in resp.headers["access-control-allow-methods"]
