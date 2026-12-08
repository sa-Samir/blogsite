# Blog API

A small blog backend built with FastAPI, SQLAlchemy 2.x and Alembic.
Users register, log in with a JWT token, and write posts. Posts can be
drafts (only the author sees them) or published (public).

## First-time setup

```bash
cd blog
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Then put a real secret in .env. Generate one with:
python -c "import secrets; print(secrets.token_hex(32))"

alembic upgrade head        # creates blog.db with all tables
```

## Run it

```bash
source .venv/bin/activate
fastapi dev app/main.py
```

Open http://127.0.0.1:8000/docs. Register with `POST /api/v1/auth/register`, then
log in with `POST /api/v1/auth/login` and copy `data.access_token` from the response.
Click **Authorize** 🔒, paste the token (without `Bearer `), and try the post
endpoints. Access tokens expire after 30 minutes; get a new one with
`POST /api/v1/auth/refresh` (see *Login and tokens* below) or log in again.

## Run the tests

```bash
pytest -v
```

Tests use a throwaway in-memory database, so your `blog.db` is never touched.

## Changing the database (migrations)

Never edit the database by hand, and don't rely on `create_all`. Instead:

1. Edit `app/models.py` (for example, add a column).
2. Generate a migration:
   ```bash
   alembic revision --autogenerate -m "add summary to posts"
   ```
3. **Read the new file in `alembic/versions/`.** Autogenerate is a helper,
   not magic. It can't detect renames (it sees "drop + add"), so fix those by hand.
4. Apply it: `alembic upgrade head`
5. Run `pytest`. `tests/test_migrations.py` fails if models and migrations disagree.

Other useful commands: `alembic current` (which version the DB is on),
`alembic history`, `alembic downgrade -1` (undo the last migration).

**Adding a NOT NULL column to a table that already has rows?** The migration
needs a value for the existing rows: give it a `server_default`, or add the
column as nullable, fill it in, then make it NOT NULL.

## Deploying (Render)

**Use PostgreSQL in production, not SQLite.** Render wipes a web service's
disk on every deploy and restart, so a SQLite file (and all its data)
disappears each time. A Render PostgreSQL database lives separately and keeps
its data.

1. In Render: **New → PostgreSQL**. Create it in the same region as the web service.
2. Copy its **Internal Database URL**.
3. In the web service → **Environment**, set:
   - `DATABASE_URL`: the URL from step 2 (`postgresql://...` is fine; the app
     switches it to the psycopg driver automatically)
   - `SECRET_KEY`: a new random value
   - `APP_BASE_URL`: the service's URL, e.g. `https://your-api.onrender.com`
   - `CORS_ORIGINS`: your frontend's URL(s), comma-separated, no trailing slash
4. **Start Command:**
   ```bash
   alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT
   ```
   `alembic upgrade head` only applies migrations the database hasn't had
   yet. It's safe to run on every start and never deletes data.

Locally you can keep using SQLite: just leave `DATABASE_URL` as it is in `.env`.

## API overview

All endpoints live under **`/api/v1`** (e.g. `POST /api/v1/auth/login`).
`GET /api` lists the available versions. Paths in the table below are
relative to `/api/v1`.

| Method | Path | Auth | Notes |
|---|---|---|---|
| POST | `/auth/register` | — | JSON: `username`, `email`, `password` |
| POST | `/auth/login` | — | JSON: `username` (or email), `password` → access + refresh token |
| POST | `/auth/refresh` | — | JSON: `refresh_token` → a new access + refresh token |
| POST | `/auth/logout` | — | JSON: `refresh_token`; ends that session |
| POST | `/auth/logout-all` | ✅ | Ends every session of the logged-in user |
| GET | `/auth/verify-email?token=` | — | The link in the verification email |
| POST | `/auth/resend-verification` | ✅ | Email a new verification link |
| GET | `/users/me` | ✅ | The logged-in user (includes `is_verified`) |
| PATCH | `/users/me` | ✅ | Edit your profile: `display_name`, `bio`, `avatar_url` |
| GET | `/users/me/posts` | ✅ | Your posts, including drafts (paginated) |
| GET | `/users/me/bookmarks` | ✅ | Posts you bookmarked, newest saved first (paginated) |
| GET | `/users/{username}` | — | Public profile, with `post_count` (no email) |
| GET | `/posts` | optional | Published posts. `?skip=&limit=&author=&tag=&q=&sort=` |
| GET | `/tags` | — | Tags on published posts, most used first. `?limit=` |
| PUT / DELETE | `/posts/{id}/like` | ✅ | Like / unlike → `{liked, like_count}` |
| PUT / DELETE | `/posts/{id}/bookmark` | ✅ | Bookmark / remove → `{bookmarked}` |
| GET | `/posts/{slug}` | optional | Drafts return 404 unless you're the author |
| POST | `/posts` | ✅ | You become the author; slug is generated from the title |
| PATCH | `/posts/{id}` | ✅ author | Send only the fields to change |
| DELETE | `/posts/{id}` | ✅ author | Returns 200 with `"data": null` |
| GET | `/posts/{post_id}/comments` | — | Top-level comments, oldest first, each with `reply_count` (paginated) |
| GET | `/comments/{id}/replies` | — | Replies to one comment, oldest first (paginated) |
| POST | `/posts/{post_id}/comments` | ✅ verified | JSON: `content`, optional `parent_id` to reply |
| PATCH | `/comments/{id}` | ✅ comment author | JSON: `content` |
| DELETE | `/comments/{id}` | ✅ comment or post author | Soft-deletes if it has replies |

**Versioning:** breaking changes (renaming or removing a field, changing a
response shape) go into a new version, `/api/v2`, while `/api/v1` keeps
working until clients have moved. New endpoints and new optional fields can be
added to the current version. See `app/api/__init__.py` for how to add a version.

**Successful responses** always have the same shape:

```json
{
  "message": "Post created",
  "data": { "id": "3f2b8c1e-...", "title": "Hello", "...": "..." }
}
```

`data` is the result: an object, a page of results, or `null` when there's
nothing to return (e.g. after deleting). In endpoints, `return ok("Post created", post)`
(from `app/responses.py`) and set `response_model=Envelope[PostRead]`.

List endpoints put a page inside `data`:
`{"message": "Posts", "data": {"items": [...], "total": N, "skip": 0, "limit": 10}}`.

**Errors** always have the same shape (handled in `app/errors.py`):

```json
{
  "message": "Request validation failed",
  "error": {
    "code": "validation_error",
    "details": [
      {"field": "title", "location": "body", "message": "String should have at least 1 character"}
    ]
  }
}
```

`message` is for people; `code` is for code to check. Codes: `bad_request`,
`unauthorized`, `forbidden`, `not_found`, `method_not_allowed`, `conflict`,
`validation_error`, `too_many_requests`, `internal_error`. `details` is empty except for validation
errors. In endpoints, just `raise HTTPException(...)` as usual; the handlers
reshape it.

**Slugs:** generated from the title (`"Hello, World!"` → `hello-world`,
duplicates become `hello-world-2`). Renaming a *draft* updates its slug;
once *published*, the slug never changes, so shared links keep working.

**Posts are Markdown.** `content` is stored and returned exactly as written.
The frontend renders it, with a sanitising renderer. Each post also has
`excerpt` (plain text, about 200 chars) and `reading_time_minutes` for post cards
(`app/markdown_text.py`).

**Profiles:** `display_name`, `bio` and `avatar_url` (a link to an image hosted
elsewhere, until uploads exist). Authors on posts include `display_name` and
`avatar_url`. Emails are never public. The usernames `me`, `admin` and `api` are reserved.

**Tags, search, sorting** (`GET /posts`, all combinable):
- `tag=python`: tags are lowercase-with-hyphens; `"#Web Dev"` becomes `web-dev`.
  At most 5 per post. `PATCH` with `tags` replaces them all.
- `q=fastapi tips`: every word must appear in the title, content or a tag
  (case-insensitive; works on SQLite and Postgres).
- `sort=newest` (default) | `oldest` | `popular` (likes) | `discussed` (comments).

**Likes and bookmarks:** `PUT` to add, `DELETE` to remove. Both are idempotent:
repeating one just returns the current state. Posts carry `like_count`,
plus `liked_by_me` and `bookmarked_by_me`, which are only ever true when you
send a token. Bookmarks are private.

**Comments:**
- **Where:** only on published posts. Drafts and missing posts give 404.
- **Who can write:** only users with a verified email. Unverified users get 403.
- **Replies:** one level deep. Replying to a reply attaches to the same top-level comment.
- **Deleting:** a comment with replies is *soft-deleted*. It stays as
  `{"deleted": true, "content": null, "author": null}` so its replies keep
  their place, and its text is wiped from the database.
- **Flood limit:** 5 comments per user per minute. Over that, the API returns 429 with
  `Retry-After: 60`. Change it with `COMMENTS_PER_MINUTE`.
- **Counts:** posts include `comment_count`, which counts comments plus replies, not deleted ones.

## Login and tokens

`POST /api/v1/auth/login` returns two tokens in `data`:

| Token | Lifetime | Used for |
|---|---|---|
| `access_token` | 30 min (`ACCESS_TOKEN_EXPIRE_MINUTES`) | Every request: `Authorization: Bearer <access_token>` |
| `refresh_token` | 30 days (`REFRESH_TOKEN_EXPIRE_DAYS`) | Only `POST /api/v1/auth/refresh`, to get new tokens without the password |

How a client should use them:

1. Save both after login.
2. When a request returns `401` (or just before `expires_in` seconds pass),
   call `POST /api/v1/auth/refresh` with the refresh token, save the **new pair**,
   and retry. If refreshing also fails with `401`, send the user to the login screen.
3. On logout, call `POST /api/v1/auth/logout` with the refresh token and delete both.

**Each refresh token works once.** Refreshing returns a new one and cancels
the old one. If an already-used refresh token is sent again, someone may have
copied it, so every token from that login is cancelled and the user must log in
again. Other devices stay logged in.

Refresh tokens are random strings stored in the `refresh_tokens` table as
SHA-256 hashes (see `app/refresh_tokens.py`). Access tokens are JWTs, so they
can't be cancelled: after logout, an access token keeps working until it
expires, which is why it's kept short.

## Emails (welcome + email verification)

After registering, users get a welcome email with a link that confirms
their address (`is_verified` becomes `true`). Links expire after 24 hours;
logged-in users can request a new one with `POST /api/v1/auth/resend-verification`.

Emails are sent *after* the response (FastAPI `BackgroundTasks`), so a slow
or broken mail server never slows down or breaks registration.

**By default (`EMAILS_ENABLED=false`) emails are only printed to the server
log.** Copy the link from the terminal running the server.

To see real emails locally, use [Mailpit](https://mailpit.axllent.org/), which
catches every email so nothing reaches a real inbox:

```bash
brew install mailpit
mailpit                    # leave it running in its own terminal
```

Then set `EMAILS_ENABLED=true` in `.env` (the default SMTP settings already
point at Mailpit), restart the server, register, and open http://localhost:8025.

For production, use a transactional email provider (Resend, Postmark, Amazon
SES...): put its SMTP host, port `587`, `SMTP_STARTTLS=true` and its
username/password in `.env`, and send from a domain you own with SPF, DKIM
and DMARC set up (your provider walks you through it).

Templates live in `app/templates/email/`. Each email has an `.html` and a
`.txt` version. Tests never send real email: `tests/conftest.py` swaps the
sender for a list called `outbox`.

## Project layout

```
app/
  main.py         app setup, routers
  config.py       settings from .env
  database.py     engine, sessions, Base (with constraint naming rules)
  models.py       User, Post, Comment, Tag, PostLike, Bookmark tables
  schemas.py      request/response shapes (Pydantic)
  security.py     password hashing, JWT access tokens, get_current_user
  refresh_tokens.py  issue / rotate / revoke refresh tokens
  slugs.py        title -> unique slug
  markdown_text.py  Markdown -> plain-text excerpt, reading time
  post_flags.py   liked_by_me / bookmarked_by_me for the current user
  pagination.py   skip/limit + total count
  responses.py    ok(): the {"message", "data"} shape for successes
  errors.py       the {"message", "error"} shape for every error response
  mailer.py       build + send emails (SMTP, or log when disabled)
  templates/email/  email templates (.html + .txt)
  api/            all endpoints, by version (GET /api lists versions)
    v1/           auth, users, posts, comments, tags, reactions (likes &
                  bookmarks)  -> served at /api/v1/...
alembic/          migrations (versions/ holds one file per change)
tests/
```
