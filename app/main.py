"""Entry point: creates the FastAPI app and plugs in the routers.

Run everything from the blog/ folder (the one containing app/), with the
virtual environment active:

    alembic upgrade head        # first time, and after new migrations
    fastapi dev app/main.py     # recommended: auto-reloads when you save
    # or:  python -m app.main

Then open http://127.0.0.1:8000/docs to try the API in your browser.

Why not `python app/main.py`? Python then treats app/ as the starting folder
and looks for imports *inside* it, so `import app...` can't find the `app`
package. `python -m app.main` starts from blog/ and runs it as part of the
package, so the imports work.
"""

import sys

if __name__ == "__main__" and not __package__:
    # Started as `python app/main.py`. Explain instead of crashing below.
    sys.exit(
        "Don't run this file directly. From the blog/ folder, run:\n"
        "    fastapi dev app/main.py\n"
        "or:\n"
        "    python -m app.main"
    )

from fastapi import FastAPI  # noqa: E402

from app.api import api_router  # noqa: E402
from app.config import settings  # noqa: E402
from app.errors import ERROR_RESPONSES_DOC, register_error_handlers  # noqa: E402
from app.responses import ok  # noqa: E402
from app.schemas import Envelope  # noqa: E402

# Tables are no longer created here: Alembic migrations own the database
# schema now (see alembic/ and the README).
app = FastAPI(title=settings.app_name, responses=ERROR_RESPONSES_DOC)

import os
from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()],
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# Every error, from any endpoint, comes out as {"message", "error"}.
# (Successes are {"message", "data"}: see ok() in app/responses.py.)
register_error_handlers(app)

# Every endpoint lives under /api/<version>/..., e.g. /api/v1/posts.
# See app/api/__init__.py for how versions work.
app.include_router(api_router)


@app.get("/", tags=["health"], response_model=Envelope[None])
def root():
    return ok(f"Welcome to {settings.app_name}. See /docs for the API.")


if __name__ == "__main__":
    # `python -m app.main` lands here. reload=True restarts the server when
    # you save a file; it needs the app as an import string, "app.main:app".
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
