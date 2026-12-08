"""Endpoints for blog posts.

Who can do what:
- Anyone            : list published posts, read a published post
- Logged-in user    : create a post (they become its author)
- The post's author : read their own drafts, edit, delete

URLs:
- Reading uses the slug:          GET    /posts/my-first-post
- Changing uses the id (a UUID):  PATCH  /posts/3f2b8c1e-...,  DELETE /posts/3f2b8c1e-...
  (ids never change, so an editor app can always find the post even
  if its slug does)

Note: these are plain `def` (not `async def`) because SQLAlchemy here is
synchronous. FastAPI runs plain `def` endpoints in a thread pool, so a slow
database call won't freeze the whole server.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Post, Tag, User
from app.pagination import PageParams, page_params, paginate
from app.post_flags import add_viewer_flags
from app.responses import ok
from app.schemas import Envelope, Page, PostCreate, PostRead, PostUpdate
from app.security import get_current_user, get_current_user_optional
from app.slugs import unique_slug

router = APIRouter(prefix="/posts", tags=["posts"])

NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")


def get_or_create_tags(db: Session, names: list[str]) -> list[Tag]:
    """Tag objects for these (already normalised) names, creating new ones."""
    existing = {t.name: t for t in db.scalars(select(Tag).where(Tag.name.in_(names)))}
    tags = []
    for name in names:
        if name not in existing:
            existing[name] = Tag(name=name)
            db.add(existing[name])
        tags.append(existing[name])
    return tags


def search_filter(q: str):
    """Every word of q must appear in the title, the content or a tag.

    Case-insensitive "contains" (SQL ILIKE / LIKE), so it works the same on
    SQLite and PostgreSQL. autoescape=True: a "%" or "_" typed by the user is
    searched for literally instead of acting as a wildcard. Fine for a blog
    of this size; PostgreSQL full-text search is the upgrade if it gets slow.
    """
    words = q.split()[:5]
    return [
        or_(
            Post.title.icontains(word, autoescape=True),
            Post.content.icontains(word, autoescape=True),
            Post.tags.any(Tag.name.icontains(word, autoescape=True)),
        )
        for word in words
    ]


SORT_ORDERS = {
    "newest": [Post.created_at.desc()],
    "oldest": [Post.created_at.asc()],
    "discussed": [Post.comment_count.desc(), Post.created_at.desc()],
    "popular": [Post.like_count.desc(), Post.created_at.desc()],
}


def get_own_post(post_id: uuid.UUID, user: User, db: Session) -> Post:
    """Look up a post the user is allowed to change, or raise 404/403.

    401 = "we don't know who you are"   (no/invalid token; handled earlier)
    403 = "we know who you are, but you're not allowed to do this"
    """
    post = db.get(Post, post_id)
    if post is None:
        raise NOT_FOUND
    if post.author_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only change your own posts",
        )
    return post


@router.get("", response_model=Envelope[Page[PostRead]])
def list_posts(
    page: PageParams = Depends(page_params),
    author: str | None = Query(None, description="Only show posts by this username"),
    tag: str | None = Query(None, description="Only show posts with this tag"),
    q: str | None = Query(
        None, min_length=2, max_length=100, description="Search title, content and tags"
    ),
    sort: Literal["newest", "oldest", "popular", "discussed"] = Query(
        "newest", description="newest | oldest | popular (most likes) | discussed (most comments)"
    ),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_current_user_optional),
):
    """List published posts with pagination. Filters can be combined."""
    stmt = (
        select(Post)
        .where(Post.is_published.is_(True))
        # selectinload: fetch all the authors in ONE extra query. Without it,
        # SQLAlchemy would run a separate query per post to get its author
        # (the "N+1 queries" problem, which gets slow as the list grows).
        .options(selectinload(Post.author))
        # Post.id is the final tie-breaker, so the order is always the same
        # between requests (otherwise pages could repeat or skip posts).
        .order_by(*SORT_ORDERS[sort], Post.id.desc())
    )
    if author is not None:
        stmt = stmt.join(Post.author).where(User.username == author)
    if tag is not None:
        stmt = stmt.where(Post.tags.any(Tag.name == tag.strip().lstrip("#").lower()))
    if q is not None:
        stmt = stmt.where(*search_filter(q))
    result = paginate(db, stmt, page)
    add_viewer_flags(db, result["items"], current_user)
    return ok("Posts", result)


@router.get("/{slug}", response_model=Envelope[PostRead])
def read_post(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_current_user_optional),
):
    post = db.scalar(select(Post).where(Post.slug == slug))
    if post is None:
        raise NOT_FOUND
    is_author = current_user is not None and current_user.id == post.author_id
    if not post.is_published and not is_author:
        # 404 rather than 403: other people shouldn't even learn that
        # this draft exists.
        raise NOT_FOUND
    add_viewer_flags(db, [post], current_user)
    return ok("Post", post)


@router.post("", response_model=Envelope[PostRead], status_code=status.HTTP_201_CREATED)
def create_post(
    post_in: PostCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # The author comes from the token, never from the request body.
    post = Post(
        **post_in.model_dump(exclude={"tags"}),
        slug=unique_slug(db, post_in.title),
        author_id=current_user.id,
        tags=get_or_create_tags(db, post_in.tags),
    )
    db.add(post)
    db.commit()
    db.refresh(post)  # reload to get id and timestamps set by the database
    return ok("Post created", post)


@router.patch("/{post_id}", response_model=Envelope[PostRead])
def update_post(
    post_id: uuid.UUID,
    post_in: PostUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = get_own_post(post_id, current_user, db)
    changes = post_in.model_dump(exclude_unset=True)
    if "tags" in changes:
        post.tags = get_or_create_tags(db, changes.pop("tags") or [])

    # Slug rule: while a post is still a draft, renaming it updates the slug.
    # Once published, the slug is frozen. People may have shared or bookmarked
    # the link, and changing it would break those links.
    was_draft = not post.is_published
    if "title" in changes and was_draft:
        post.slug = unique_slug(db, changes["title"], exclude_post_id=post.id)

    # exclude_unset=True above: only change the fields the client actually sent.
    for field, value in changes.items():
        setattr(post, field, value)
    db.commit()
    db.refresh(post)
    add_viewer_flags(db, [post], current_user)
    return ok("Post updated", post)


@router.delete("/{post_id}", response_model=Envelope[None])
def delete_post(
    post_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = get_own_post(post_id, current_user, db)
    db.delete(post)
    db.commit()
    # 200 with a message, not "204 No Content": a 204 can't have a body, and
    # every success response here has the {"message", "data"} shape.
    return ok("Post deleted")
