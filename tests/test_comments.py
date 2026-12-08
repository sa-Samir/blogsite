import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.models import Comment, User, utc_now

API = "/api/v1"


@pytest.fixture
def verified(make_user, db):
    """Factory: a registered, logged-in user whose email is verified."""

    def _verified(username: str) -> dict[str, str]:
        headers = make_user(username)
        db.execute(update(User).where(User.username == username).values(is_verified=True))
        db.commit()
        return headers

    return _verified


@pytest.fixture
def alice(verified):  # writes the post
    return verified("alice")


@pytest.fixture
def bob(verified):  # comments on it
    return verified("bob")


@pytest.fixture
def post(client, alice):
    body = {"title": "Hello", "content": "Body", "is_published": True}
    return client.post(f"{API}/posts", json=body, headers=alice).json()["data"]


def comment(client, headers, post_id, content="Nice post", parent_id=None):
    body = {"content": content}
    if parent_id:
        body["parent_id"] = parent_id
    resp = client.post(f"{API}/posts/{post_id}/comments", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


def top_level(client, post_id):
    return client.get(f"{API}/posts/{post_id}/comments").json()["data"]


def replies(client, comment_id):
    return client.get(f"{API}/comments/{comment_id}/replies").json()["data"]


# ---------- writing ----------


def test_comment_and_list(client, bob, post):
    c = comment(client, bob, post["id"], "First!")
    assert c["author"]["username"] == "bob"
    assert c["parent_id"] is None
    assert c["edited"] is False and c["deleted"] is False

    page = top_level(client, post["id"])
    assert page["total"] == 1
    assert page["items"][0]["content"] == "First!"


def test_reading_needs_no_login(client, bob, post):
    comment(client, bob, post["id"])
    assert client.get(f"{API}/posts/{post['id']}/comments").status_code == 200


def test_comments_are_oldest_first(client, bob, post):
    for text in ["one", "two", "three"]:
        comment(client, bob, post["id"], text)
    assert [c["content"] for c in top_level(client, post["id"])["items"]] == ["one", "two", "three"]


def test_must_be_logged_in(client, post):
    resp = client.post(f"{API}/posts/{post['id']}/comments", json={"content": "hi"})
    assert resp.status_code == 401


def test_must_be_verified(client, make_user, post):
    carol = make_user("carol")  # registered but never clicked the email link
    resp = client.post(f"{API}/posts/{post['id']}/comments", json={"content": "hi"}, headers=carol)
    assert resp.status_code == 403
    assert "verify" in resp.json()["message"]


@pytest.mark.parametrize("content", ["", "x" * 2001])
def test_content_length(client, bob, post, content):
    resp = client.post(f"{API}/posts/{post['id']}/comments", json={"content": content}, headers=bob)
    assert resp.status_code == 422


# ---------- drafts and missing posts ----------


def test_no_comments_on_drafts(client, alice, bob):
    draft = client.post(
        f"{API}/posts", json={"title": "Draft", "content": "x"}, headers=alice
    ).json()["data"]
    url = f"{API}/posts/{draft['id']}/comments"
    assert client.get(url).status_code == 404
    assert client.post(url, json={"content": "hi"}, headers=bob).status_code == 404


def test_missing_post_is_404(client, bob):
    url = f"{API}/posts/{uuid.uuid4()}/comments"
    assert client.get(url).status_code == 404
    assert client.post(url, json={"content": "hi"}, headers=bob).status_code == 404


def test_unpublishing_hides_comments(client, alice, bob, post):
    c = comment(client, bob, post["id"])
    client.patch(f"{API}/posts/{post['id']}", json={"is_published": False}, headers=alice)
    assert client.get(f"{API}/comments/{c['id']}/replies").status_code == 404


# ---------- replies ----------


def test_reply(client, alice, bob, post):
    c = comment(client, bob, post["id"])
    r = comment(client, alice, post["id"], "Thanks!", parent_id=c["id"])
    assert r["parent_id"] == c["id"]

    # Replies aren't in the top-level list; they're counted on their parent.
    page = top_level(client, post["id"])
    assert page["total"] == 1
    assert page["items"][0]["reply_count"] == 1
    assert [x["content"] for x in replies(client, c["id"])["items"]] == ["Thanks!"]


def test_reply_to_reply_attaches_to_top_level(client, alice, bob, post):
    c = comment(client, bob, post["id"])
    r1 = comment(client, alice, post["id"], parent_id=c["id"])
    r2 = comment(client, bob, post["id"], parent_id=r1["id"])
    assert r2["parent_id"] == c["id"]
    assert replies(client, c["id"])["total"] == 2


def test_reply_parent_must_exist_on_same_post(client, alice, bob, post):
    other = client.post(
        f"{API}/posts", json={"title": "Other", "content": "x", "is_published": True}, headers=alice
    ).json()["data"]
    c = comment(client, bob, other["id"])
    for parent_id in [c["id"], str(uuid.uuid4())]:
        resp = client.post(
            f"{API}/posts/{post['id']}/comments",
            json={"content": "hi", "parent_id": parent_id},
            headers=bob,
        )
        assert resp.status_code == 404


# ---------- editing ----------


def test_author_can_edit(client, bob, post):
    c = comment(client, bob, post["id"])
    resp = client.patch(f"{API}/comments/{c['id']}", json={"content": "Fixed typo"}, headers=bob)
    assert resp.status_code == 200
    assert resp.json()["data"]["content"] == "Fixed typo"
    assert resp.json()["data"]["edited"] is True


def test_others_cannot_edit_even_post_author(client, alice, bob, post):
    c = comment(client, bob, post["id"])
    resp = client.patch(f"{API}/comments/{c['id']}", json={"content": "x"}, headers=alice)
    assert resp.status_code == 403


# ---------- deleting ----------


def test_author_can_delete(client, bob, post):
    c = comment(client, bob, post["id"])
    assert client.delete(f"{API}/comments/{c['id']}", headers=bob).status_code == 200
    assert top_level(client, post["id"])["total"] == 0


def test_post_author_can_moderate(client, alice, bob, post):
    c = comment(client, bob, post["id"])
    assert client.delete(f"{API}/comments/{c['id']}", headers=alice).status_code == 200


def test_strangers_cannot_delete(client, verified, bob, post):
    carol = verified("carol")
    c = comment(client, bob, post["id"])
    assert client.delete(f"{API}/comments/{c['id']}", headers=carol).status_code == 403


def test_delete_with_replies_keeps_thread(client, alice, bob, post, db):
    c = comment(client, bob, post["id"], "secret")
    comment(client, alice, post["id"], "reply", parent_id=c["id"])

    client.delete(f"{API}/comments/{c['id']}", headers=bob)

    shown = top_level(client, post["id"])["items"][0]
    assert shown["deleted"] is True
    assert shown["content"] is None and shown["author"] is None
    assert shown["reply_count"] == 1
    assert replies(client, c["id"])["items"][0]["content"] == "reply"
    # The text is wiped from the database, not just hidden.
    assert db.scalar(select(Comment.content).where(Comment.id == uuid.UUID(c["id"]))) == ""
    # A deleted comment can't be edited or deleted again.
    assert client.patch(f"{API}/comments/{c['id']}", json={"content": "x"}, headers=bob).status_code == 404
    assert client.delete(f"{API}/comments/{c['id']}", headers=bob).status_code == 404


def test_deleting_last_reply_removes_deleted_parent(client, alice, bob, post):
    c = comment(client, bob, post["id"])
    r = comment(client, alice, post["id"], parent_id=c["id"])
    client.delete(f"{API}/comments/{c['id']}", headers=bob)  # soft: has a reply

    client.delete(f"{API}/comments/{r['id']}", headers=alice)

    assert top_level(client, post["id"])["total"] == 0


def test_deleting_post_deletes_comments(client, alice, bob, post, db):
    c = comment(client, bob, post["id"])
    comment(client, alice, post["id"], parent_id=c["id"])
    client.delete(f"{API}/posts/{post['id']}", headers=alice)
    assert db.scalar(select(Comment)) is None


# ---------- counts and pagination ----------


def test_comment_count_on_posts(client, alice, bob, post):
    c = comment(client, bob, post["id"])
    comment(client, alice, post["id"], parent_id=c["id"])
    comment(client, bob, post["id"])

    listed = client.get(f"{API}/posts").json()["data"]["items"][0]
    assert listed["comment_count"] == 3
    assert client.get(f"{API}/posts/{post['slug']}").json()["data"]["comment_count"] == 3

    # Soft-deleted comments don't count.
    client.delete(f"{API}/comments/{c['id']}", headers=bob)
    assert client.get(f"{API}/posts/{post['slug']}").json()["data"]["comment_count"] == 2


def test_new_post_has_zero_comments(post):
    assert post["comment_count"] == 0


def test_pagination(client, bob, post, db):
    for i in range(3):
        comment(client, bob, post["id"], f"c{i}")
    resp = client.get(f"{API}/posts/{post['id']}/comments?skip=1&limit=1").json()["data"]
    assert resp["total"] == 3
    assert [c["content"] for c in resp["items"]] == ["c1"]


# ---------- flood limit ----------


def test_flood_limit(client, bob, post, db):
    for _ in range(5):
        comment(client, bob, post["id"])
    resp = client.post(f"{API}/posts/{post['id']}/comments", json={"content": "6"}, headers=bob)
    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "too_many_requests"
    assert resp.headers["Retry-After"] == "60"

    # A minute later, bob can comment again.
    db.execute(update(Comment).values(created_at=utc_now() - timedelta(minutes=2)))
    db.commit()
    comment(client, bob, post["id"])
