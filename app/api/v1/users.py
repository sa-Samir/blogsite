"""User endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Post, User
from app.pagination import PageParams, page_params, paginate
from app.responses import ok
from app.schemas import Envelope, Page, PostRead, UserRead
from app.security import get_current_user

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=Envelope[UserRead])
def read_me(current_user: User = Depends(get_current_user)):
    """Return the logged-in user. Without a valid token this returns 401."""
    return ok("Current user", current_user)


@router.get("/me/posts", response_model=Envelope[Page[PostRead]])
def read_my_posts(
    page: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """All of the logged-in user's posts, INCLUDING drafts. Newest first."""
    stmt = (
        select(Post)
        .where(Post.author_id == current_user.id)
        .options(selectinload(Post.author))
        .order_by(Post.created_at.desc(), Post.id.desc())
    )
    return ok("Your posts", paginate(db, stmt, page))
