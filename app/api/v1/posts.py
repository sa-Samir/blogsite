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

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Post, User
from app.pagination import PageParams, page_params, paginate
from app.responses import ok
from app.schemas import Envelope, Page, PostCreate, PostRead, PostUpdate
from app.security import get_current_user, get_current_user_optional
from app.slugs import unique_slug

router = APIRouter(prefix="/posts", tags=["posts"])

NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")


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
    db: Session = Depends(get_db),
):
    """List published posts, newest first, with pagination."""
    stmt = (
        select(Post)
        .where(Post.is_published.is_(True))
        # selectinload: fetch all the authors in ONE extra query. Without it,
        # SQLAlchemy would run a separate query per post to get its author
        # (the "N+1 queries" problem, which gets slow as the list grows).
        .options(selectinload(Post.author))
        # created_at has microseconds, so it decides the order. Post.id is
        # just a tie-breaker so the order is always the same between requests.
        .order_by(Post.created_at.desc(), Post.id.desc())
    )
    if author is not None:
        stmt = stmt.join(Post.author).where(User.username == author)
    return ok("Posts", paginate(db, stmt, page))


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
    return ok("Post", post)


@router.post("", response_model=Envelope[PostRead], status_code=status.HTTP_201_CREATED)
def create_post(
    post_in: PostCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # The author comes from the token, never from the request body.
    post = Post(
        **post_in.model_dump(),
        slug=unique_slug(db, post_in.title),
        author_id=current_user.id,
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
