"""Endpoints for comments on posts.

Who can do what:
- Anyone                      : read comments and replies on a published post
- Logged-in, VERIFIED user    : comment or reply (unverified users get 403;
                                otherwise anyone could spam from made-up emails)
- The comment's author        : edit it, delete it
- The post's author           : delete any comment on their post (moderation)

Comments only exist on published posts. For a draft or a missing post every
endpoint answers 404, the same as GET /posts/{slug} does.

Replies go ONE level deep: replying to a reply attaches the new comment to
the same top-level comment (see models.Comment).

Posts are addressed by id here, not slug: a draft's slug can change, its id
never does.
"""

import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.database import get_db
from app.models import Comment, Post, User, utc_now
from app.pagination import PageParams, page_params, paginate
from app.responses import ok
from app.schemas import CommentCreate, CommentRead, CommentUpdate, Envelope, Page
from app.security import get_current_user

router = APIRouter(tags=["comments"])

POST_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
COMMENT_NOT_FOUND = HTTPException(
    status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found"
)


def get_published_post(post_id: uuid.UUID, db: Session) -> Post:
    post = db.get(Post, post_id)
    if post is None or not post.is_published:
        raise POST_NOT_FOUND
    return post


def get_comment(comment_id: uuid.UUID, db: Session) -> Comment:
    """A comment on a published post, or 404."""
    comment = db.get(Comment, comment_id)
    if comment is None or not comment.post.is_published:
        raise COMMENT_NOT_FOUND
    return comment


def check_not_flooding(user: User, db: Session) -> None:
    """At most settings.comments_per_minute comments per user per minute.

    One COUNT query; no extra services needed. 429 = "Too Many Requests",
    and Retry-After tells the client how many seconds to wait.
    """
    since = utc_now() - timedelta(minutes=1)
    recent = db.scalar(
        select(func.count(Comment.id)).where(
            Comment.author_id == user.id, Comment.created_at >= since
        )
    )
    if recent >= settings.comments_per_minute:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You're commenting too fast. Please wait a minute and try again.",
            headers={"Retry-After": "60"},
        )


@router.get("/posts/{post_id}/comments", response_model=Envelope[Page[CommentRead]])
def list_comments(
    post_id: uuid.UUID,
    page: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
):
    """Top-level comments on a post, oldest first (reads like a conversation).

    Each has a reply_count; load the replies with GET /comments/{id}/replies.
    """
    get_published_post(post_id, db)
    stmt = (
        select(Comment)
        .where(Comment.post_id == post_id, Comment.parent_id.is_(None))
        .options(selectinload(Comment.author))  # all authors in one query
        .order_by(Comment.created_at, Comment.id)
    )
    return ok("Comments", paginate(db, stmt, page))


@router.get("/comments/{comment_id}/replies", response_model=Envelope[Page[CommentRead]])
def list_replies(
    comment_id: uuid.UUID,
    page: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
):
    """Replies to one top-level comment, oldest first."""
    get_comment(comment_id, db)
    stmt = (
        select(Comment)
        .where(Comment.parent_id == comment_id)
        .options(selectinload(Comment.author))
        .order_by(Comment.created_at, Comment.id)
    )
    return ok("Replies", paginate(db, stmt, page))


@router.post(
    "/posts/{post_id}/comments",
    response_model=Envelope[CommentRead],
    status_code=status.HTTP_201_CREATED,
)
def create_comment(
    post_id: uuid.UUID,
    comment_in: CommentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Comment on a post, or reply by sending parent_id."""
    if not current_user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address before commenting",
        )
    get_published_post(post_id, db)

    parent_id = None
    if comment_in.parent_id is not None:
        parent = db.get(Comment, comment_in.parent_id)
        if parent is None or parent.post_id != post_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Parent comment not found"
            )
        # Replying to a reply? Attach to its top-level comment instead, so
        # threads stay one level deep.
        parent_id = parent.parent_id or parent.id

    check_not_flooding(current_user, db)

    comment = Comment(
        post_id=post_id,
        author_id=current_user.id,
        parent_id=parent_id,
        content=comment_in.content,
    )
    db.add(comment)
    db.commit()
    db.refresh(comment)
    return ok("Reply added" if parent_id else "Comment added", comment)


@router.patch("/comments/{comment_id}", response_model=Envelope[CommentRead])
def update_comment(
    comment_id: uuid.UUID,
    comment_in: CommentUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    comment = get_comment(comment_id, db)
    if comment.deleted:
        raise COMMENT_NOT_FOUND
    if comment.author_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only edit your own comments",
        )
    comment.content = comment_in.content
    comment.edited_at = utc_now()
    db.commit()
    db.refresh(comment)
    return ok("Comment updated", comment)


@router.delete("/comments/{comment_id}", response_model=Envelope[None])
def delete_comment(
    comment_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a comment. Allowed for its author and for the post's author.

    - No replies: the row is removed.
    - Has replies: "soft delete". The row stays, marked deleted with its text
      wiped, so the replies keep their place under a "[deleted]" comment.
    - Deleting the LAST reply under an already-deleted comment removes that
      empty "[deleted]" comment too, so it doesn't hang around forever.
    """
    comment = get_comment(comment_id, db)
    if comment.deleted:
        raise COMMENT_NOT_FOUND
    if current_user.id not in (comment.author_id, comment.post.author_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only delete your own comments, or comments on your posts",
        )

    if comment.reply_count > 0:
        comment.deleted_at = utc_now()
        comment.content = ""  # don't keep text the author asked us to delete
    else:
        parent = db.get(Comment, comment.parent_id) if comment.parent_id else None
        db.delete(comment)
        db.flush()  # delete the reply first, before (maybe) its parent
        # reply_count was loaded before this delete, so 1 = "only this one".
        if parent is not None and parent.deleted and parent.reply_count <= 1:
            db.delete(parent)
    db.commit()
    return ok("Comment deleted")
