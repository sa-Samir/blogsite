"""App settings, read from environment variables or a .env file.

Keeping config here (instead of hard-coding it around the app) means you can
change the database or, later, the JWT secret without touching the code.
"""

import os

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# URL prefix of the current API version. Used where code builds full URLs,
# such as the link in the verification email. (Not a setting: changing it
# would break every client, so it's a code change, not a .env change.)
API_V1_PATH = "/api/v1"


class Settings(BaseSettings):
    # Default values are used when the variable isn't set in .env.
    app_name: str = "My Blog"
    # SQLite locally (a file, zero setup). In production use PostgreSQL:
    # hosts like Render wipe the web server's disk on every deploy, which
    # would delete a SQLite file and all its data.
    database_url: str = "sqlite:///./blog.db"

    @field_validator("database_url")
    @classmethod
    def use_psycopg_driver(cls, url: str) -> str:
        """Point PostgreSQL URLs at the psycopg (v3) driver.

        Render, Heroku etc. give URLs like "postgresql://..." or the older
        "postgres://...". SQLAlchemy reads a bare "postgresql://" as "use
        psycopg2" (which we don't install) and doesn't know "postgres://" at
        all. "postgresql+psycopg://" names the driver in requirements.txt.
        """
        # Forgive stray spaces/quotes from copy-pasting into a dashboard.
        url = url.strip().strip("\"'").strip()
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                url = "postgresql+psycopg://" + url.removeprefix(prefix)
                break

        # Render sets RENDER=true on its servers. SQLite there would lose all
        # data on every deploy, so stop with a clear message instead.
        if url.startswith("sqlite") and os.environ.get("RENDER"):
            raise ValueError(
                "DATABASE_URL is not set to a PostgreSQL database on Render. "
                "In the Render dashboard open your web service -> Environment and "
                "set DATABASE_URL to your Render PostgreSQL 'Internal Database URL' "
                "(it starts with postgresql://)."
            )
        return url

    # Login tokens (JWT). secret_key has NO default on purpose: the app
    # refuses to start without one, so you can't accidentally ship "change-me".
    secret_key: str
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    # How long a refresh token works. The user stays logged in this long
    # without typing their password, as long as the app keeps refreshing.
    refresh_token_expire_days: int = 30

    # Where this API is reachable. Used to build links inside emails.
    app_base_url: str = "http://127.0.0.1:8000"

    # Websites (frontends) allowed to call this API from a browser, comma-
    # separated, e.g. "https://blogsite-fe.onrender.com,http://localhost:5173".
    # Each must be an ORIGIN: scheme + host (+ port), no path, no trailing "/".
    cors_origins: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        """CORS_ORIGINS as a clean list.

        Forgives the two most common mistakes, which otherwise make CORS fail
        silently: a trailing slash ("https://x.com/") and quotes typed into a
        hosting dashboard ('"https://x.com"'). Browsers send the origin with
        neither, and the match must be exact.
        """
        origins = []
        for origin in self.cors_origins.split(","):
            origin = origin.strip().strip("\"'").rstrip("/")
            if origin:
                origins.append(origin)
        return origins

    # ----- Email -----
    # False: emails are only printed to the server log (handy in development).
    # True:  emails are really sent through the SMTP server below.
    emails_enabled: bool = False
    email_from: str = "My Blog <no-reply@example.com>"
    smtp_host: str = "localhost"
    smtp_port: int = 1025  # Mailpit's port. Real providers use 587.
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_starttls: bool = False  # encrypt the connection; True for real providers
    email_verification_expire_hours: int = 24

    # Flood protection: at most this many comments per user per minute.
    comments_per_minute: int = 5

    model_config = SettingsConfigDict(env_file=".env")


# One shared settings object, imported wherever it's needed.
settings = Settings()
