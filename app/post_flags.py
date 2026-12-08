"""Fill in post.liked_by_me / post.bookmarked_by_me for the current user.

These depend on WHO is asking, so they can't be columns. For a page of
posts this runs two small queries in total ("which of these 10 posts did
this user like / bookmark?"), not two per post.
"""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Bookmark, Post, PostLike, User


def add_viewer_flags(db: Session, posts: Sequence[Post], user: User | None) -> None:
    if user is None or not posts:
        return  # anonymous visitor: the flags stay False
    ids = [post.id for post in posts]
    liked = set(
        db.scalars(select(PostLike.post_id).where(PostLike.user_id == user.id, PostLike.post_id.in_(ids)))
    )
    saved = set(
        db.scalars(select(Bookmark.post_id).where(Bookmark.user_id == user.id, Bookmark.post_id.in_(ids)))
    )
    for post in posts:
        post.liked_by_me = post.id in liked
        post.bookmarked_by_me = post.id in saved
