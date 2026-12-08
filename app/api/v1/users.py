"""User endpoints.

- /users/me...         : the logged-in user (needs a token)
- /users/{username}    : anyone's public profile (no email address)
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Bookmark, Post, User
from app.pagination import PageParams, page_params, paginate
from app.post_flags import add_viewer_flags
from app.responses import ok
from app.schemas import Envelope, Page, PostRead, ProfileRead, ProfileUpdate, UserRead
from app.security import get_current_user

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=Envelope[UserRead])
def read_me(current_user: User = Depends(get_current_user)):
    """Return the logged-in user. Without a valid token this returns 401."""
    return ok("Current user", current_user)


@router.patch("/me", response_model=Envelope[UserRead])
def update_me(
    profile_in: ProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Edit your public profile: display_name, bio, avatar_url.

    Only the fields you send change. Send null to clear a field.
    """
    for field, value in profile_in.model_dump(exclude_unset=True).items():
        # HttpUrl -> plain string for the database; "" bio -> NULL.
        setattr(current_user, field, str(value) if value else None)
    db.commit()
    db.refresh(current_user)
    return ok("Profile updated", current_user)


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
    result = paginate(db, stmt, page)
    add_viewer_flags(db, result["items"], current_user)
    return ok("Your posts", result)


@router.get("/me/bookmarks", response_model=Envelope[Page[PostRead]])
def read_my_bookmarks(
    page: PageParams = Depends(page_params),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Posts you bookmarked, most recently saved first. Posts that have since
    been unpublished are left out (but stay saved, in case they come back)."""
    stmt = (
        select(Post)
        .join(Bookmark, Bookmark.post_id == Post.id)
        .where(Bookmark.user_id == current_user.id, Post.is_published.is_(True))
        .options(selectinload(Post.author))
        .order_by(Bookmark.created_at.desc(), Post.id.desc())
    )
    result = paginate(db, stmt, page)
    add_viewer_flags(db, result["items"], current_user)
    return ok("Your bookmarks", result)


@router.get("/{username}", response_model=Envelope[ProfileRead])
def read_profile(username: str, db: Session = Depends(get_db)):
    """A user's public profile. Their posts: GET /posts?author={username}."""
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    post_count = db.scalar(
        select(func.count(Post.id)).where(Post.author_id == user.id, Post.is_published.is_(True))
    )
    profile = ProfileRead.model_validate(user).model_copy(update={"post_count": post_count})
    return ok("Profile", profile)
