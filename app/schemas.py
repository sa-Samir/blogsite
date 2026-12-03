"""Pydantic schemas: the shape of data coming IN to and going OUT of the API.

Models (models.py) describe the database. Schemas describe the API.
Keeping them separate lets you hide fields (like a password hash later) and
validate input before it ever reaches the database.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

# ---------- Users ----------


class UserCreate(BaseModel):
    """Body for POST /api/v1/auth/register."""

    # pattern: letters, numbers, underscores only (so usernames are URL-safe).
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_]+$")
    email: EmailStr  # Pydantic checks it looks like a real email address
    password: str = Field(min_length=8, max_length=128)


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

    model_config = ConfigDict(from_attributes=True)


class AuthorRead(BaseModel):
    """The public view of a user, shown on their posts.

    Deliberately smaller than UserRead: anyone can read posts, so we don't
    want to hand out every author's email address.
    """

    id: uuid.UUID
    username: str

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


class PostBase(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1)
    is_published: bool = False


class PostCreate(PostBase):
    """Body for POST /posts.

    There's no author field: the author is always the logged-in user. Letting
    the client send an author_id would let anyone post as someone else.
    """


class PostUpdate(BaseModel):
    """Body for PATCH /posts/{id}. Every field is optional: send only what changes."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1)
    is_published: bool | None = None


class PostRead(PostBase):
    """What the API returns for a post."""

    id: uuid.UUID
    slug: str
    created_at: datetime
    updated_at: datetime
    author: AuthorRead  # nested object, e.g. {"id": 1, "username": "alice"}

    # Lets Pydantic read values straight from a SQLAlchemy object.
    model_config = ConfigDict(from_attributes=True)


# ---------- Pagination ----------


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
