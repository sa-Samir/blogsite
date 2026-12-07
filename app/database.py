"""Database connection setup."""

from collections.abc import Generator

from sqlalchemy import Engine, MetaData, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

# check_same_thread=False is only needed for SQLite: FastAPI may handle a
# request on a different thread than the one that opened the connection.
connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

# pool_pre_ping: check a pooled connection still works before using it.
# Hosted databases close connections that sit idle; without this, the first
# request after a quiet spell would fail with a "connection closed" error.
engine = create_engine(settings.database_url, connect_args=connect_args, pool_pre_ping=True)


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, connection_record):
    """SQLite ignores foreign keys unless you switch them on per connection.

    Without this, a post could point to a user id that doesn't exist.
    (PostgreSQL always enforces them, so this only matters for SQLite.)
    """
    if type(dbapi_connection).__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

# A factory that creates new database sessions.
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    """Parent class for all database tables (SQLAlchemy 2.x style)."""

    # Give every index/constraint a predictable name, e.g. "uq_users_email".
    # Without names, a future migration can't say "drop THAT constraint".
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


def get_db() -> Generator[Session, None, None]:
    """Give each request its own session and ALWAYS close it afterwards.

    Use it in an endpoint with:  db: Session = Depends(get_db)
    The code after `yield` runs when the request is finished, even if an
    error happened, so connections never leak.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
