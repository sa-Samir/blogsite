import pytest
from sqlalchemy import select, update

from app.models import Tag, User

API = "/api/v1"


@pytest.fixture
def alice(make_user):
    return make_user("alice")


def new_post(client, headers, title="Hello", content="Body", **fields):
    body = {"title": title, "content": content, "is_published": True, **fields}
    resp = client.post(f"{API}/posts", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


def titles(resp):
    assert resp.status_code == 200, resp.text
    return [p["title"] for p in resp.json()["data"]["items"]]


# ---------- tags ----------


def test_tags_are_normalised_and_deduplicated(client, alice):
    post = new_post(client, alice, tags=["#Python", "python", "Web Dev"])
    assert post["tags"] == ["python", "web-dev"]


@pytest.mark.parametrize("tags", [["bad!tag"], ["#"], ["x" * 31], ["a", "b", "c", "d", "e", "f"]])
def test_invalid_tags_rejected(client, alice, tags):
    resp = client.post(f"{API}/posts", json={"title": "t", "content": "c", "tags": tags}, headers=alice)
    assert resp.status_code == 422


def test_tags_are_shared_between_posts(client, alice, db):
    new_post(client, alice, title="A", tags=["python"])
    new_post(client, alice, title="B", tags=["python"])
    assert len(db.scalars(select(Tag)).all()) == 1


def test_update_replaces_tags(client, alice):
    post = new_post(client, alice, tags=["python", "web"])
    url = f"{API}/posts/{post['id']}"
    resp = client.patch(url, json={"tags": ["rust"]}, headers=alice)
    assert resp.json()["data"]["tags"] == ["rust"]
    # Leaving tags out keeps them; [] removes all.
    assert client.patch(url, json={"title": "New"}, headers=alice).json()["data"]["tags"] == ["rust"]
    assert client.patch(url, json={"tags": []}, headers=alice).json()["data"]["tags"] == []


def test_filter_by_tag(client, alice):
    new_post(client, alice, title="Py", tags=["python"])
    new_post(client, alice, title="Rs", tags=["rust"])
    assert titles(client.get(f"{API}/posts?tag=python")) == ["Py"]
    assert titles(client.get(f"{API}/posts?tag=%23Python")) == ["Py"]  # "#Python"


def test_list_tags_counts_published_only(client, alice):
    new_post(client, alice, title="A", tags=["python", "web"])
    new_post(client, alice, title="B", tags=["python"])
    new_post(client, alice, title="Draft", tags=["secret"], is_published=False)
    data = client.get(f"{API}/tags").json()["data"]
    assert data == [{"name": "python", "post_count": 2}, {"name": "web", "post_count": 1}]


# ---------- search ----------


def test_search_title_content_and_tags(client, alice):
    new_post(client, alice, title="FastAPI tips", content="Use dependencies")
    new_post(client, alice, title="Cooking", content="Pasta with fastapi sauce")
    new_post(client, alice, title="Rust", content="Borrow checker", tags=["fastapi-alt"])
    new_post(client, alice, title="Other", content="Nothing here")
    assert sorted(titles(client.get(f"{API}/posts?q=FASTAPI"))) == ["Cooking", "FastAPI tips", "Rust"]


def test_search_needs_every_word(client, alice):
    new_post(client, alice, title="Python tips", content="decorators")
    new_post(client, alice, title="Python news", content="releases")
    assert titles(client.get(f"{API}/posts?q=python decorators")) == ["Python tips"]


def test_search_wildcards_are_literal(client, alice):
    new_post(client, alice, title="100% sure")
    new_post(client, alice, title="100 percent")
    assert titles(client.get(f"{API}/posts?q=100%25")) == ["100% sure"]  # "100%"


def test_search_skips_drafts(client, alice):
    new_post(client, alice, title="Secret plan", is_published=False)
    assert titles(client.get(f"{API}/posts?q=secret")) == []


def test_search_too_short(client):
    assert client.get(f"{API}/posts?q=a").status_code == 422


def test_filters_combine(client, alice, make_user):
    bob = make_user("bob")
    new_post(client, alice, title="Alice python", tags=["python"])
    new_post(client, bob, title="Bob python", tags=["python"])
    assert titles(client.get(f"{API}/posts?tag=python&author=bob&q=bob")) == ["Bob python"]


# ---------- sorting ----------


def test_sort_oldest_and_discussed(client, alice, db):
    db.execute(update(User).values(is_verified=True))
    db.commit()
    a = new_post(client, alice, title="A")
    new_post(client, alice, title="B")
    client.post(f"{API}/posts/{a['id']}/comments", json={"content": "hi"}, headers=alice)

    assert titles(client.get(f"{API}/posts")) == ["B", "A"]
    assert titles(client.get(f"{API}/posts?sort=oldest")) == ["A", "B"]
    assert titles(client.get(f"{API}/posts?sort=discussed")) == ["A", "B"]
    assert client.get(f"{API}/posts?sort=random").status_code == 422
