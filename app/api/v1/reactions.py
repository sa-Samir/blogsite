"""Likes and bookmarks on posts (needs login; published posts only).

PUT means "make it so" and DELETE means "undo it". Both are idempotent:
liking an already-liked post, or unliking a post you never liked, just
returns the current state instead of an error. That makes a heart button
simple: send PUT or DELETE and draw what comes back, even after a
double-click.

Your bookmarks: GET /users/me/bookmarks.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Bookmark, Post, PostLike, User
from app.responses import ok
from app.schemas import BookmarkState, Envelope, LikeState
from app.security import get_current_user

router = APIRouter(prefix="/posts/{post_id}", tags=["likes & bookmarks"])


def get_post(post_id: uuid.UUID, db: Session, *, must_be_published: bool) -> Post:
    """404 if missing. Liking/saving needs a published post; UNdoing works
    even if the author unpublished it meanwhile, so it can always be undone."""
    post = db.get(Post, post_id)
    if post is None or (must_be_published and not post.is_published):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    return post


def like_state(db: Session, post: Post, liked: bool) -> dict:
    db.refresh(post)  # reload like_count after the change
    return {"liked": liked, "like_count": post.like_count}


@router.put("/like", response_model=Envelope[LikeState])
def like_post(
    post_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    post = get_post(post_id, db, must_be_published=True)
    if db.get(PostLike, (user.id, post.id)) is None:
        db.add(PostLike(user_id=user.id, post_id=post.id))
        db.commit()
    return ok("Post liked", like_state(db, post, True))


@router.delete("/like", response_model=Envelope[LikeState])
def unlike_post(
    post_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    post = get_post(post_id, db, must_be_published=False)
    like = db.get(PostLike, (user.id, post.id))
    if like is not None:
        db.delete(like)
        db.commit()
    return ok("Like removed", like_state(db, post, False))


@router.put("/bookmark", response_model=Envelope[BookmarkState])
def bookmark_post(
    post_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    post = get_post(post_id, db, must_be_published=True)
    if db.get(Bookmark, (user.id, post.id)) is None:
        db.add(Bookmark(user_id=user.id, post_id=post.id))
        db.commit()
    return ok("Post bookmarked", {"bookmarked": True})


@router.delete("/bookmark", response_model=Envelope[BookmarkState])
def remove_bookmark(
    post_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    post = get_post(post_id, db, must_be_published=False)
    bookmark = db.get(Bookmark, (user.id, post.id))
    if bookmark is not None:
        db.delete(bookmark)
        db.commit()
    return ok("Bookmark removed", {"bookmarked": False})
