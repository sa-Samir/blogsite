"""Checks that the Alembic migrations and models.py agree.

The other tests build tables straight from models.py, so they'd still pass
if you changed a model and FORGOT to create a migration. Then the real
database would be missing your change. This test catches that.

If it fails, run:  alembic revision --autogenerate -m "describe your change"
"""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text

from app.database import Base


def _alembic_config(connection) -> Config:
    cfg = Config("alembic.ini")
    cfg.attributes["connection"] = connection  # env.py uses this instead of .env
    return cfg


def test_migrations_match_models():
    engine = create_engine("sqlite://")
    with engine.connect() as connection:
        command.upgrade(_alembic_config(connection), "head")

        ctx = MigrationContext.configure(connection, opts={"compare_type": True})
        differences = compare_metadata(ctx, Base.metadata)
        assert differences == [], f"models.py and migrations differ: {differences}"


def test_migrations_can_downgrade_and_upgrade_again():
    engine = create_engine("sqlite://")
    with engine.connect() as connection:
        cfg = _alembic_config(connection)
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")


def test_adding_is_verified_keeps_existing_users():
    """Upgrade one step at a time with a user already in the table, the way
    a real database would be upgraded, and check that user survives."""
    engine = create_engine("sqlite://")
    with engine.connect() as connection:
        cfg = _alembic_config(connection)
        command.upgrade(cfg, "a2185aa8d280")  # before is_verified existed
        connection.execute(
            text(
                "INSERT INTO users (id, username, email, hashed_password, created_at) "
                "VALUES ('0b9c6f4e5a6d4b8e9f0a1b2c3d4e5f60', 'old', 'old@example.com', 'x', "
                "'2026-01-01 00:00:00')"
            )
        )
        connection.commit()

        command.upgrade(cfg, "head")

        row = connection.execute(text("SELECT username, is_verified FROM users")).one()
        assert row.username == "old"
        assert row.is_verified == 0  # existing users start unverified
