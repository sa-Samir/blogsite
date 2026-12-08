"""Tags: topics like "python" or "travel" that authors attach to posts.

Posts with a tag: GET /posts?tag=python. This router lists the tags
themselves, most-used first, e.g. for a tag cloud or a "Topics" menu.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Post, Tag, post_tags
from app.responses import ok
from app.schemas import Envelope, TagRead

router = APIRouter(prefix="/tags", tags=["tags"])


@router.get("", response_model=Envelope[list[TagRead]])
def list_tags(
    limit: int = Query(20, ge=1, le=100, description="How many tags to return"),
    db: Session = Depends(get_db),
):
    """Tags used by at least one PUBLISHED post, most-used first."""
    post_count = func.count(Post.id).label("post_count")
    rows = db.execute(
        select(Tag.name, post_count)
        .join(post_tags, post_tags.c.tag_id == Tag.id)
        .join(Post, Post.id == post_tags.c.post_id)
        .where(Post.is_published.is_(True))
        .group_by(Tag.id, Tag.name)
        .order_by(post_count.desc(), Tag.name)
        .limit(limit)
    ).all()
    return ok("Tags", [{"name": name, "post_count": count} for name, count in rows])
