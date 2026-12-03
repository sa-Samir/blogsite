"""Turn post titles into unique URL slugs.

"Hello, World!"   -> "hello-world"
"Café & Crème"    -> "cafe-creme"
A second "Hello, World!" post -> "hello-world-2"
"""

import re
import unicodedata
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Post

MAX_SLUG_LENGTH = 80  # leaves room under the 100-char column for "-123"


def slugify(text: str) -> str:
    # Split accented letters into letter + accent ("é" -> "e" + "´"),
    # then drop anything that isn't plain ASCII (the accents, emoji, etc.).
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    # Any run of characters that aren't a-z or 0-9 becomes a single hyphen.
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    text = text[:MAX_SLUG_LENGTH].rstrip("-")
    # A title like "!!!" or "日本語" leaves nothing, so fall back to "post".
    return text or "post"


def unique_slug(db: Session, title: str, exclude_post_id: uuid.UUID | None = None) -> str:
    """slugify(title), plus "-2", "-3", ... if that slug is already taken.

    exclude_post_id: when re-slugging an existing post, don't count its own
    current slug as "taken".
    """
    base = slugify(title)

    # Fetch every slug that is `base` or starts with `base-` in one query.
    stmt = select(Post.slug).where((Post.slug == base) | Post.slug.startswith(f"{base}-"))
    if exclude_post_id is not None:
        stmt = stmt.where(Post.id != exclude_post_id)
    taken = set(db.scalars(stmt))

    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"
