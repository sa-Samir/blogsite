import pytest

from app.config import Settings


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        # What Render / Heroku hand you -> the driver we install (psycopg v3)
        ("postgresql://u:p@host:5432/blog", "postgresql+psycopg://u:p@host:5432/blog"),
        ("postgres://u:p@host/blog", "postgresql+psycopg://u:p@host/blog"),
        # Already explicit, or not PostgreSQL: left alone
        ("postgresql+psycopg://u:p@host/blog", "postgresql+psycopg://u:p@host/blog"),
        ("sqlite:///./blog.db", "sqlite:///./blog.db"),
    ],
)
def test_database_url_uses_psycopg(given, expected):
    assert Settings(secret_key="x", database_url=given).database_url == expected
