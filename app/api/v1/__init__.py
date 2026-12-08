"""Version 1 of the API: every route here is served under /api/v1.

Paths in this package's comments (e.g. "POST /auth/login") are relative to
/api/v1, so the full URL is /api/v1/auth/login.
"""

from fastapi import APIRouter

from app.api.v1 import auth, comments, posts, reactions, tags, users

PREFIX = "/v1"

router = APIRouter(prefix=PREFIX)
router.include_router(auth.router)
router.include_router(users.router)
router.include_router(posts.router)
router.include_router(comments.router)
router.include_router(tags.router)
router.include_router(reactions.router)
