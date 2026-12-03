"""The HTTP API, grouped by version: everything lives under /api/<version>/.

Why version the API? Once a frontend or mobile app depends on a response
shape, changing it breaks them, and mobile users can't all be forced to
update the same day. With versions, breaking changes go into /api/v2 while
/api/v1 keeps working unchanged until old clients have moved over.

Adding v2 later:
1. Create app/api/v2/ (copy only the routers that change; reuse the rest).
2. Add  api_router.include_router(v2.router)  below and list it in VERSIONS.
3. Keep v1 running. Announce a retirement date, then remove it.

Non-breaking changes (a new endpoint, a new optional field in a response)
do NOT need a new version; add them to the current one.
"""

from fastapi import APIRouter

from app.api import v1
from app.responses import ok
from app.schemas import ApiVersions, Envelope

# Newest last. CURRENT is what new clients should use.
VERSIONS = ["v1"]
CURRENT_VERSION = "v1"

api_router = APIRouter(prefix="/api")
api_router.include_router(v1.router)


@api_router.get("", tags=["meta"], response_model=Envelope[ApiVersions])
def list_versions():
    """Which API versions exist, so a client can check before calling."""
    return ok("API versions", ApiVersions(versions=VERSIONS, current=CURRENT_VERSION))
