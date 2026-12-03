"""Shared pagination: run a query for one page AND count all matching rows."""

from fastapi import Query
from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session


class PageParams(BaseModel):
    skip: int
    limit: int


def page_params(
    skip: int = Query(0, ge=0, description="How many results to skip"),
    limit: int = Query(10, ge=1, le=100, description="Max results to return (1-100)"),
) -> PageParams:
    """Dependency so every list endpoint gets the same skip/limit rules.

    Use it like:  page: PageParams = Depends(page_params)
    """
    return PageParams(skip=skip, limit=limit)


def paginate(db: Session, stmt: Select, page: PageParams) -> dict:
    """Return {"items", "total", "skip", "limit"} for a SELECT statement.

    Two queries run:
    1. COUNT(*) over everything the statement matches (ignoring order,
       which doesn't change the count).
    2. The statement itself, limited to one page.
    """
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = db.scalar(count_stmt)
    items = db.scalars(stmt.offset(page.skip).limit(page.limit)).all()
    return {"items": items, "total": total, "skip": page.skip, "limit": page.limit}
