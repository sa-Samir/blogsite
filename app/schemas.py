"""Pydantic schemas: the shape of data coming IN to and going OUT of the API.

Models (models.py) describe the database. Schemas describe the API.
Keeping them separate lets you hide fields (like a password hash later) and
validate input before it ever reaches the database.
"""

import re
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, field_validator, model_validator

# ---------- Users ----------


# Usernames nobody may register: "me" would clash with /users/me.
RESERVED_USERNAMES = {"me", "admin", "api"}


class UserCreate(BaseModel):
    """Body for POST /api/v1/auth/register."""

    # pattern: letters, numbers, underscores only (so usernames are URL-safe).
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_]+$")
    email: EmailStr  # Pydantic checks it looks like a real email address
    password: str = Field(min_length=8, max_length=128)

    @field_validator("username")
    @classmethod
    def not_reserved(cls, username: str) -> str:
        # /users/me is "the logged-in user", so a user called "me" could never
        # be reached at /users/{username}.
        if username.lower() in RESERVED_USERNAMES:
            raise ValueError("This username is reserved")
        return username


class LoginRequest(BaseModel):
    """Body for POST /api/v1/auth/login."""

    username: str = Field(
        min_length=1,
        description="Your username or your email address",
        examples=["alice"],
    )
    # No length rules beyond "not empty": when logging in we only check the
    # password against the stored hash. (Length rules belong in UserCreate.)
    password: str = Field(min_length=1, examples=["s3cret-pass"])


class UserRead(BaseModel):
    """What the API returns for a user. Note: NO password field at all."""

    id: uuid.UUID
    username: str
    email: EmailStr
    is_verified: bool  # has the user confirmed their email address?
    created_at: datetime
    display_name: str | None
    bio: str | None
    avatar_url: str | None

    model_config = ConfigDict(from_attributes=True)


class ProfileUpdate(BaseModel):
    """Body for PATCH /users/me. Send only the fields to change; send null
    to clear one."""

    display_name: str | None = Field(default=None, min_length=1, max_length=50)
    bio: str | None = Field(default=None, max_length=500)
    avatar_url: HttpUrl | None = Field(default=None, max_length=500)


class ProfileRead(BaseModel):
    """`data` of GET /users/{username}: the PUBLIC profile (no email)."""

    id: uuid.UUID
    username: str
    display_name: str | None
    bio: str | None
    avatar_url: str | None
    created_at: datetime
    post_count: int = 0  # published posts only

    model_config = ConfigDict(from_attributes=True)


class AuthorRead(BaseModel):
    """The public view of a user, shown on their posts.

    Deliberately smaller than UserRead: anyone can read posts, so we don't
    want to hand out every author's email address.
    """

    id: uuid.UUID
    username: str
    display_name: str | None = None
    avatar_url: str | None = None

    model_config = ConfigDict(from_attributes=True)


class Token(BaseModel):
    """`data` of POST /api/v1/auth/login and POST /api/v1/auth/refresh."""

    access_token: str  # short-lived; send as `Authorization: Bearer <token>`
    refresh_token: str  # long-lived; ONLY send to POST /api/v1/auth/refresh
    token_type: str = "bearer"
    expires_in: int  # seconds until access_token expires; refresh before then


class RefreshRequest(BaseModel):
    """Body for POST /api/v1/auth/refresh and POST /api/v1/auth/logout."""

    refresh_token: str = Field(min_length=1)


# ---------- Posts ----------

MAX_TAGS_PER_POST = 5


def normalize_tag(raw: str) -> str:
    """"#Machine Learning " -> "machine-learning". Raises ValueError if the
    result isn't 1-30 letters/digits separated by single hyphens."""
    name = re.sub(r"[\s_]+", "-", raw.strip().lstrip("#").lower())
    name = re.sub(r"-{2,}", "-", name).strip("-")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name) or len(name) > 30:
        raise ValueError(f"Invalid tag {raw!r}: use 1-30 letters, digits or hyphens")
    return name


def normalize_tags(tags: list[str] | None) -> list[str] | None:
    if tags is None:
        return None
    names = list(dict.fromkeys(normalize_tag(t) for t in tags))  # dedupe, keep order
    if len(names) > MAX_TAGS_PER_POST:
        raise ValueError(f"At most {MAX_TAGS_PER_POST} tags per post")
    return names


class PostBase(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1)
    is_published: bool = False


class PostCreate(PostBase):
    """Body for POST /posts.

    There's no author field: the author is always the logged-in user. Letting
    the client send an author_id would let anyone post as someone else.
    """

    tags: list[str] = Field(default=[], examples=[["python", "web-dev"]])

    _normalize_tags = field_validator("tags")(normalize_tags)


class PostUpdate(BaseModel):
    """Body for PATCH /posts/{id}. Every field is optional: send only what changes."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1)
    is_published: bool | None = None
    tags: list[str] | None = None  # replaces ALL the post's tags; [] removes them

    _normalize_tags = field_validator("tags")(normalize_tags)


class PostRead(PostBase):
    """What the API returns for a post."""

    id: uuid.UUID
    slug: str
    created_at: datetime
    updated_at: datetime
    author: AuthorRead  # nested object, e.g. {"id": 1, "username": "alice"}
    excerpt: str  # start of the content as plain text (Markdown removed)
    reading_time_minutes: int
    tags: list[str]  # e.g. ["python", "web-dev"]
    comment_count: int = 0  # comments + replies, not counting deleted ones
    like_count: int = 0
    # Only ever true for the logged-in user's own likes/bookmarks; always
    # false without a token.
    liked_by_me: bool = False
    bookmarked_by_me: bool = False

    # Lets Pydantic read values straight from a SQLAlchemy object.
    model_config = ConfigDict(from_attributes=True)

    @field_validator("tags", mode="before")
    @classmethod
    def tag_names(cls, tags: list) -> list[str]:
        # From the database these are Tag objects; the API shows just names.
        return [getattr(t, "name", t) for t in tags]


# ---------- Comments ----------

COMMENT_MAX_LENGTH = 2000


class CommentCreate(BaseModel):
    """Body for POST /posts/{post_id}/comments."""

    content: str = Field(min_length=1, max_length=COMMENT_MAX_LENGTH)
    # Leave out (or null) for a new top-level comment. To reply, send the id
    # of the comment you're replying to.
    parent_id: uuid.UUID | None = None


class CommentUpdate(BaseModel):
    """Body for PATCH /comments/{id}. Only the text can change."""

    content: str = Field(min_length=1, max_length=COMMENT_MAX_LENGTH)


class CommentRead(BaseModel):
    """What the API returns for a comment.

    A deleted comment that still has replies is returned with
    deleted=true and content/author set to null, so the frontend can show
    "[deleted]" with the replies still underneath.
    """

    id: uuid.UUID
    post_id: uuid.UUID
    parent_id: uuid.UUID | None  # null = top-level comment
    content: str | None
    author: AuthorRead | None
    created_at: datetime
    edited: bool  # show "(edited)" next to the comment
    deleted: bool
    reply_count: int  # replies under this comment; always 0 for a reply

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="after")
    def hide_deleted(self) -> "CommentRead":
        # The text stays out of the API once deleted, even though the row
        # (and its replies) are kept.
        if self.deleted:
            self.content = None
            self.author = None
        return self


# ---------- Pagination ----------


class LikeState(BaseModel):
    """`data` of PUT/DELETE /posts/{id}/like."""

    liked: bool
    like_count: int


class BookmarkState(BaseModel):
    """`data` of PUT/DELETE /posts/{id}/bookmark."""

    bookmarked: bool


class TagRead(BaseModel):
    """An entry of GET /tags."""

    name: str
    post_count: int  # published posts with this tag


class Page[T](BaseModel):
    """A page of results plus what a frontend needs to draw "next/prev".

    `Page[T]` is a *generic*: T is a placeholder for the item type, so
    Page[PostRead] is "a page of posts". Reusable for comments later.
    """

    items: list[T]
    total: int  # how many results exist in total (across all pages)
    skip: int
    limit: int


# ---------- Success envelope ----------
# Every SUCCESSFUL response has this shape (errors have "error" instead of
# "data"; see below):
#
#   {
#     "message": "Post created",      <- human-readable, safe to show
#     "data": { ...the post... }      <- the actual result (null if none)
#   }


class Envelope[T](BaseModel):
    """Wraps a result: Envelope[PostRead] is {"message": str, "data": PostRead}.

    Like Page[T], it's a generic: T is filled in per endpoint, so /docs
    shows the exact shape of `data` for each one. Envelope[None] means
    `data` is always null (e.g. "Email verified" has nothing to return).
    """

    message: str
    data: T


class ApiVersions(BaseModel):
    """`data` of GET /api."""

    versions: list[str]  # e.g. ["v1"]
    current: str  # the one new clients should use


# ---------- Errors ----------
# Every error the API returns has this shape (see app/errors.py):
#
#   {
#     "message": "Post not found",          <- human-readable, safe to show
#     "error": {
#       "code": "not_found",                <- stable, for code to check
#       "details": []                       <- per-field problems (validation)
#     }
#   }


class ErrorDetail(BaseModel):
    field: str | None = None  # e.g. "title"; None if not about one field
    location: str | None = None  # where it was: "body", "query", "path", ...
    message: str  # e.g. "String should have at least 1 character"


class ErrorBody(BaseModel):
    code: str
    details: list[ErrorDetail] = []


class ErrorResponse(BaseModel):
    message: str
    error: ErrorBody
