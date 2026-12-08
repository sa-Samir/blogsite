"""Alembic setup: tells Alembic which database to use and what the tables
SHOULD look like (our models), so `alembic revision --autogenerate` can work
out what changed.

Common commands (run from the blog/ folder, with the venv active):
    alembic upgrade head                           # apply all migrations
    alembic revision --autogenerate -m "add x"     # create a migration after editing models.py
    alembic downgrade -1                           # undo the last migration
    alembic current                                # which migration is the DB on?
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import text

import app.models  # noqa: F401  (imported so every model registers on Base.metadata)
from app.database import Base, engine

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# What the database should look like, according to models.py.
target_metadata = Base.metadata


def _configure_and_run(connection) -> None:
    is_sqlite = connection.dialect.name == "sqlite"
    if is_sqlite:
        # SQLite can't change most things about an existing column, so Alembic
        # "batch mode" copies the table, changes the copy, and swaps it in.
        # Foreign-key checks must be off while it does that, or dropping the
        # old table would trip them. (Our app turns them ON for normal use.)
        connection.execute(text("PRAGMA foreign_keys=OFF"))
        connection.commit()

    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=is_sqlite,
        compare_type=True,  # also notice when a column's type changes
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql`: print the SQL instead of running it."""
    context.configure(
        url=str(engine.url),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=engine.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # Tests can hand us a ready-made connection (see tests/test_migrations.py).
    # Otherwise, use the app's own engine, i.e. DATABASE_URL from .env.
    connection = config.attributes.get("connection")
    if connection is not None:
        _configure_and_run(connection)
        return

    # Shows up in the deploy logs, so you can see WHICH database is migrated.
    # hide_password keeps the password out of the logs.
    print(f"Running migrations on: {engine.url.render_as_string(hide_password=True)}")
    with engine.connect() as connection:
        _configure_and_run(connection)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
