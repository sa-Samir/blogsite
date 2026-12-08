# Frontend handoff: React app for the Blog API

Everything a React frontend needs to know about this backend, as of branch
`feature/profiles-tags-likes`: auth, posts (Markdown, tags, search, likes,
bookmarks), author profiles, comments, CORS and PostgreSQL in production.

The backend's own docs are the source of truth when in doubt:
- Interactive docs: http://127.0.0.1:8000/docs
- Machine-readable spec: http://127.0.0.1:8000/openapi.json
- Backend README: `README.md` in the repo root

---

## 1. Running the backend

The backend lives in the repo root (`app/`, `alembic/`, `tests/`). From there:

```bash
source .venv/bin/activate
alembic upgrade head          # first time, and after new migrations
fastapi dev app/main.py       # serves http://127.0.0.1:8000, reloads on save
pytest                        # 192 tests, all passing at handoff
```

**Locally vs deployed:**

| | Local | Deployed (Render) |
|---|---|---|
| Database | SQLite file `blog.db` | PostgreSQL (`DATABASE_URL`) |
| Migrations | run `alembic upgrade head` yourself | run automatically on every deploy |
| Frontend origin allowed by CORS | whatever `CORS_ORIGINS` in `.env` lists | `https://blogsite-fe.onrender.com` (set in Render's environment) |

`.env`, `.venv/` and `blog.db` are git-ignored, so they exist only in the main
checkout (`/Users/samirkhadka/Development/Python/blog`), not in fresh clones
or git worktrees. Run the backend from the main checkout. The owner usually
already has it running on port 8000.

**Email in development:** `EMAILS_ENABLED=false`, so verification emails are
printed in the backend's terminal instead of sent. The verification link is
in that output.

---

## 2. Talking to the API

### Base URL and versioning

- Every endpoint is under **`/api/v1`**, e.g. `POST /api/v1/auth/login`.
- `GET /api` returns the available versions: `{"versions": ["v1"], "current": "v1"}`.
- Requests with a body send **JSON** (`Content-Type: application/json`), including login.

### Configure the API base URL

Don't hard-code the backend address. Read it from a Vite env variable, and
build every request URL from it:

```ts
// .env.development:  VITE_API_URL=http://127.0.0.1:8000
// .env.production:   VITE_API_URL=https://<your-backend>.onrender.com
const API = `${import.meta.env.VITE_API_URL}/api/v1`;
```

### CORS

The backend allows cross-origin requests **only from the origins listed in
its `CORS_ORIGINS` setting** (comma-separated, e.g.
`CORS_ORIGINS=http://localhost:5173,https://blogsite-fe.onrender.com`). What
it allows:

- **Methods:** `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`
- **Request headers:** `Authorization`, `Content-Type`
- **No credentials (cookies).** Tokens go in the `Authorization` header, so
  don't set `credentials: "include"` on `fetch` (or `withCredentials` in axios);
  the browser would then reject the response.

Error responses, including 500s, also carry the CORS headers. So a **"CORS
error" in the console usually means the origin isn't in `CORS_ORIGINS`**.
Check that it matches exactly: scheme, host and port, with no trailing `/`.
It doesn't mean the request failed on the server.

**Local development:** either add `http://localhost:5173` to `CORS_ORIGINS`
in the backend's `.env` and restart it, or skip CORS entirely with a Vite
proxy (then set `VITE_API_URL` to an empty string and call relative URLs):

```ts
// vite.config.ts
server: {
  proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: true } },
},
```

**New deployed frontend URL** (e.g. a custom domain)? Add it to
`CORS_ORIGINS` in the backend service's Environment on Render and redeploy.

### Every response has one of two shapes

**Success** (2xx):

```json
{ "message": "Post created", "data": { ... } }
```

`data` is the result: an object, a page, or `null` (e.g. after delete/logout).

**Error** (4xx/5xx):

```json
{
  "message": "Request validation failed",
  "error": {
    "code": "validation_error",
    "details": [
      { "field": "title", "location": "body", "message": "String should have at least 1 character" }
    ]
  }
}
```

- `message`: human-readable, safe to show to the user.
- `error.code`: stable value for code to branch on: `bad_request`, `unauthorized`,
  `forbidden`, `not_found`, `method_not_allowed`, `conflict`, `validation_error`,
  `too_many_requests`, `internal_error`.
- `error.details`: always an array. For `422` it has one entry per invalid field.
  Map `field` onto form inputs (`location` is `body`, `query` or `path`).
  `field` is `null` when the whole body is missing or invalid.

So one fetch wrapper can handle everything: on 2xx return `body.data`; otherwise
throw an error object carrying `status`, `message`, `code` and `details`.

### Status codes and what they mean here

| Status | Meaning | Frontend should |
|---|---|---|
| 200 / 201 / 202 | Success | Use `data` |
| 400 | Bad request (e.g. invalid/expired verification link) | Show `message` |
| 401 | Not logged in, or the access token is missing/expired/invalid | Try a refresh once (see §3); if that fails, go to login |
| 403 | Logged in but not allowed (e.g. editing someone else's post) | Show `message` |
| 404 | Not found, **including drafts you don't own** | Show a not-found page |
| 409 | Conflict (username/email taken, already verified) | Show `message` on the form |
| 422 | Validation error | Show `details` next to the fields |
| 429 | Too many requests (commenting faster than 5/minute) | Show `message`; retry after `Retry-After` seconds |
| 500 | Server bug | Generic "something went wrong" |

### Data conventions

- **IDs are UUID strings** (e.g. `"3f2b8c1e-6a4d-4e0b-9a77-2c1d5e8f9b10"`). Don't parse them as numbers.
- **Timestamps** are ISO 8601 in **UTC**. The deployed API (PostgreSQL) marks
  them as UTC (`"2026-12-03T05:56:38.283349Z"`), but a local backend on
  SQLite sends them **without a suffix** (`"2026-12-03T05:56:38.283349"`),
  which `new Date(str)` would read as local time. Handle both with one helper:
  append `"Z"` when there's no `Z` or `+hh:mm` offset, then format for the
  user's locale.
- **Post `content` is Markdown.** Render it with a Markdown renderer that
  **does not allow raw HTML**, e.g. `react-markdown` (raw HTML is off by
  default; don't add `rehype-raw`). Add `rehype-sanitize` as a second safety net, and
  `remark-gfm` for tables and checklists. Use `excerpt` (plain text) on post
  cards instead of rendering the whole post.
- **Everything else is plain text:** post titles, comments, bios, display names.
  Render as text, never with `dangerouslySetInnerHTML`; keep line breaks with
  `white-space: pre-wrap`.
- **`avatar_url`** is any `http(s)` link, or `null`. Show a fallback
  (initials) when it's null or fails to load.

---

## 3. Authentication

### Tokens

`POST /api/v1/auth/login` returns two tokens in `data`:

| Token | Lifetime | Sent where |
|---|---|---|
| `access_token` | 30 min (`expires_in: 1800` seconds) | Every authenticated request: `Authorization: Bearer <access_token>` |
| `refresh_token` | 30 days | **Only** to `POST /api/v1/auth/refresh` and `POST /api/v1/auth/logout` |

The access token is a JWT; the refresh token is an opaque random string.

### The refresh flow (important details)

1. On a `401` from any authenticated call, call `POST /auth/refresh` with
   `{"refresh_token": "..."}`.
2. Success returns a **new access token and a new refresh token**. Save both
   and retry the original request **once**.
3. **Each refresh token works only once (rotation).** Sending an already-used
   refresh token is treated as theft: the server revokes that whole login
   session, and the user must log in again.
4. Therefore **only one refresh may be in flight at a time.** If several
   requests get a `401` together, they must all wait on the same refresh
   promise ("single-flight"), not each start their own. Also consider
   cross-tab coordination (e.g. a `BroadcastChannel` or `storage` event) if
   the app may be open in several tabs.
5. If refresh returns `401`, clear tokens and go to the login page.
6. Optional: refresh proactively shortly before `expires_in` runs out.

### Logout

- `POST /api/v1/auth/logout` with `{"refresh_token"}`. No access token needed.
  It always succeeds, even if the token is unknown. Then delete both tokens locally.
- `POST /api/v1/auth/logout-all` (needs access token) ends every session of
  the user on all devices.
- After logout the old access token keeps working until it expires (at most
  30 min), so the frontend must delete it.

### Where to store tokens

The API returns tokens in JSON (no cookies yet). Options:

- **Access token in memory** (React state/context), and the **refresh token in
  `localStorage`** so a reload can restore the session via `/auth/refresh`.
  Simple, but an XSS bug could read the refresh token.
- More secure, needs backend work: the backend sets the refresh token as an
  `HttpOnly; Secure; SameSite` cookie. Not implemented; would be a separate
  backend change.

Never put tokens in URLs.

### "Who am I?"

Login doesn't return the user. After login, and on every app start when a
refresh token exists, call `GET /api/v1/users/me`, which returns
`id, username, email, is_verified, created_at`. Use `is_verified: false` to show
a "please confirm your email" banner with a "resend" button.

---

## 4. Endpoint reference

All paths below are relative to `/api/v1`. 🔒 = needs `Authorization: Bearer`.
"optional" = works without a token, but behaves differently with one.

### Auth

| Method | Path | Auth | Body | `data` on success |
|---|---|---|---|---|
| POST | `/auth/register` | — | `{username, email, password}` | `UserRead` (201). Also sends the verification email |
| POST | `/auth/login` | — | `{username, password}`; `username` may be the email | `Token` |
| POST | `/auth/refresh` | — | `{refresh_token}` | new `Token` |
| POST | `/auth/logout` | — | `{refresh_token}` | `null` |
| POST | `/auth/logout-all` | 🔒 | — | `null` |
| GET | `/auth/verify-email?token=…` | — | — | `null` (message says verified / already verified). 400 if invalid/expired |
| POST | `/auth/resend-verification` | 🔒 | — | `null` (202). 409 if already verified |

### Users and profiles

| Method | Path | Auth | `data` |
|---|---|---|---|
| GET | `/users/me` | 🔒 | `UserRead` (private: includes email) |
| PATCH | `/users/me` | 🔒 | Body: any of `{display_name, bio, avatar_url}`; `null` clears a field. Returns `UserRead` |
| GET | `/users/me/posts?skip=&limit=` | 🔒 | `Page<PostRead>`: the user's posts **including drafts** |
| GET | `/users/me/bookmarks?skip=&limit=` | 🔒 | `Page<PostRead>`: bookmarked posts, newest saved first |
| GET | `/users/{username}` | — | `ProfileRead` (public: no email). 404 if unknown |

A user's posts are `GET /posts?author={username}`.

### Posts

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/posts?skip=&limit=&author=&tag=&q=&sort=` | optional | Published posts only. `Page<PostRead>`. See below for the filters |
| GET | `/posts/{slug}` | optional | Published posts for everyone; drafts only for their author (others get 404) |
| POST | `/posts` | 🔒 | `{title, content, is_published?, tags?}`, 201. Slug generated from title. Author = current user |
| PATCH | `/posts/{post_id}` | 🔒 author | Send only changed fields. `tags` **replaces** all tags (`[]` removes them). 403 if not the author |
| DELETE | `/posts/{post_id}` | 🔒 author | 200, `data: null` |

**Send the token on GET requests too, when logged in.** Lists and single posts
then fill in `liked_by_me` / `bookmarked_by_me`; without a token they're
always `false`.

**Filters on `GET /posts`** (all optional, combinable):

| Param | Meaning |
|---|---|
| `author` | Username |
| `tag` | One tag, e.g. `python` (a leading `#` and capitals are ignored) |
| `q` | Search, 2–100 chars. Every word must appear in the title, content or a tag (case-insensitive) |
| `sort` | `newest` (default), `oldest`, `popular` (most likes), `discussed` (most comments) |

Keep the filters in the page URL (`/?tag=python&sort=popular`) so results are
shareable and the back button works. Debounce the search box (~300 ms).

### Tags

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/tags?limit=` | — | `TagRead[]` (a plain array, not a page): tags used on published posts, most used first. `limit` 1–100, default 20 |

Tag rules: 1–30 chars, lowercase letters, digits, single hyphens. The server
normalises input (`"#Web Dev"` → `"web-dev"`, duplicates removed), max 5 per
post. Normalise in the tag input too, so users see what will be saved.

### Likes and bookmarks

| Method | Path | Auth | `data` |
|---|---|---|---|
| PUT | `/posts/{post_id}/like` | 🔒 | `{liked: true, like_count}` |
| DELETE | `/posts/{post_id}/like` | 🔒 | `{liked: false, like_count}` |
| PUT | `/posts/{post_id}/bookmark` | 🔒 | `{bookmarked: true}` |
| DELETE | `/posts/{post_id}/bookmark` | 🔒 | `{bookmarked: false}` |

- **Idempotent:** repeating a PUT or DELETE is harmless and returns the
  current state, so double-clicks can't break the count.
- **Optimistic UI:** flip the heart immediately, then replace the state with the
  response (it has the real `like_count`). Roll back on error.
- Liking or bookmarking needs a **published** post (404 otherwise). Removing
  always works, even if the author has since unpublished the post.
- Bookmarks are private. Unpublished posts drop out of `/users/me/bookmarks`.
- Logged-out user clicks ❤️ or 🔖? Send them to login, then back.

**Reading uses the slug; changing uses the id.** Slugs follow the title while
a post is a draft and freeze once it's published, so after editing a draft's
title, re-read `slug` from the response before navigating.

### Comments

| Method | Path | Auth | Notes |
|---|---|---|---|
| GET | `/posts/{post_id}/comments?skip=&limit=` | — | Top-level comments, **oldest first**. `Page<CommentRead>` |
| GET | `/comments/{comment_id}/replies?skip=&limit=` | — | Replies to a top-level comment, oldest first. `Page<CommentRead>` |
| POST | `/posts/{post_id}/comments` | 🔒 verified | `{content, parent_id?}`, 201. 403 if the email isn't verified; 429 if over 5/minute |
| PATCH | `/comments/{comment_id}` | 🔒 comment author | `{content}`. Sets `edited: true` |
| DELETE | `/comments/{comment_id}` | 🔒 comment author **or post author** | 200, `data: null` |

- **Posts are addressed by `id`** here (not slug); you have it from `PostRead`.
- **Only published posts** have comments; drafts and unknown ids return 404.
- **Replies are one level deep.** To reply to a reply, send its id as
  `parent_id`; the server attaches the new reply to the top-level comment.
  Show replies collapsed with "View N replies" (`reply_count`) and load them
  from `/comments/{id}/replies`.
- **Deleted comments with replies** come back as `deleted: true`,
  `content: null`, `author: null`. Render "[deleted]" and keep the replies.
- Show "(edited)" when `edited` is true. Show the reply/comment box only when
  logged in **and** `is_verified`; otherwise prompt to verify.
- After posting or deleting, refetch the list (or adjust it locally) and the
  post's `comment_count`.

### Pagination

`skip` (≥ 0, default 0) and `limit` (1–100, default 10). Responses:
`{ items: [...], total, skip, limit }`, which is enough for "page X of Y" or
"load more" (`skip + items.length < total`).

### Shapes (TypeScript)

```ts
type Envelope<T> = { message: string; data: T };
type ApiError = {
  message: string;
  error: { code: string; details: { field: string | null; location: string | null; message: string }[] };
};

type UserRead = {                                            // private: /users/me only
  id: string; username: string; email: string; is_verified: boolean; created_at: string;
  display_name: string | null; bio: string | null; avatar_url: string | null;
};
type ProfileRead = {                                         // public: no email
  id: string; username: string; display_name: string | null; bio: string | null;
  avatar_url: string | null; created_at: string; post_count: number; // published posts
};
type AuthorRead = { id: string; username: string; display_name: string | null; avatar_url: string | null };
type PostRead = {
  id: string; slug: string; title: string;
  content: string;              // Markdown
  excerpt: string;              // plain text, ~200 chars, for cards
  reading_time_minutes: number;
  is_published: boolean; created_at: string; updated_at: string; author: AuthorRead;
  tags: string[];
  comment_count: number;        // comments + replies, excluding deleted
  like_count: number;
  liked_by_me: boolean;         // false when no token is sent
  bookmarked_by_me: boolean;
};
type TagRead = { name: string; post_count: number };
type LikeState = { liked: boolean; like_count: number };
type BookmarkState = { bookmarked: boolean };
type CommentRead = {
  id: string; post_id: string;
  parent_id: string | null;      // null = top-level
  content: string | null;        // null when deleted
  author: AuthorRead | null;     // null when deleted
  created_at: string; edited: boolean; deleted: boolean;
  reply_count: number;           // always 0 for replies
};
type Page<T> = { items: T[]; total: number; skip: number; limit: number };
type Token = { access_token: string; refresh_token: string; token_type: "bearer"; expires_in: number };
```

These can also be generated from the spec instead of written by hand:
`npx openapi-typescript http://127.0.0.1:8000/openapi.json -o src/api/schema.d.ts`.

### Validation rules (mirror them in forms, but the server is the authority)

| Field | Rule |
|---|---|
| username (register) | 3–50 chars, letters/digits/underscore only (`^[A-Za-z0-9_]+$`); not `me`, `admin` or `api` |
| email | valid email; stored lowercase |
| password (register) | 8–128 chars |
| username / password (login) | non-empty |
| post title | 1–200 chars |
| post content | non-empty (Markdown) |
| post tags | max 5; each 1–30 chars of `a-z`, `0-9`, single `-` (server normalises) |
| display_name | 1–50 chars, or `null` |
| bio | max 500 chars, or `null` |
| avatar_url | an `http(s)` URL, max 500 chars, or `null` |
| search `q` | 2–100 chars |
| comment content | 1–2000 chars |

---

## 5. Suggested pages

| Route | Page | Data |
|---|---|---|
| `/` | Home: post cards (excerpt, tags, reading time, ❤️ count, 💬 count), sort tabs, popular tags sidebar | `GET /posts?sort=`, `GET /tags` |
| `/search?q=` | Search results (same cards) | `GET /posts?q=` |
| `/tags/:name` | Posts with one tag | `GET /posts?tag=` |
| `/posts/:slug` | Read a post: rendered Markdown, author card, like and bookmark buttons, comments | `GET /posts/{slug}` (send the token if logged in, for drafts and `liked_by_me`) |
| `/u/:username` | Author profile: avatar, name, bio, post count, their posts | `GET /users/{username}`, `GET /posts?author=` |
| `/bookmarks` 🔒 | Saved posts | `GET /users/me/bookmarks` |
| `/login`, `/register` | Auth forms with field-level errors from `details` | `/auth/login`, `/auth/register` |
| `/verify-email?token=` | Calls the verify endpoint and shows the result | `GET /auth/verify-email` |
| `/dashboard` 🔒 | My posts incl. drafts; edit/delete/publish | `GET /users/me/posts` |
| `/new`, `/posts/:id/edit` 🔒 | Post editor: title, Markdown content with a preview tab, tag input, published toggle | `POST /posts`, `PATCH /posts/{id}` |
| `/settings` 🔒 | Edit profile (name, bio, avatar URL), account info, resend verification, log out everywhere | `PATCH /users/me`, `/auth/resend-verification`, `/auth/logout-all` |

Global UI: header with login state; "verify your email" banner when
`is_verified` is false; protected routes redirect to `/login` and return after login.

**Verification link caveat:** the email link currently points at the **API**
(`{APP_BASE_URL}/api/v1/auth/verify-email?token=…`, e.g.
`http://127.0.0.1:8000/...` locally), which shows JSON.
Once the frontend has a `/verify-email` page, change the backend to point the
email link at the frontend instead (the link is built in `app/mailer.py` from
`APP_BASE_URL` + `API_V1_PATH`; it would need a separate `FRONTEND_URL` setting).

---

## 6. Known gaps / coming soon

- Unverified users can do everything verified users can, **except comment**.
- Rate limiting exists only for comments. No password reset or image uploads yet
  (avatars are links to images hosted elsewhere).
- No follows or notifications yet.
- The verification email links to the API, not a frontend page (see §5).
- A local SQLite backend sends timestamps without a timezone suffix (see §2).
- Refresh tokens are returned in JSON, not as an `HttpOnly` cookie (see §3).

---

## 7. Suggested frontend stack

A sensible default for this API. Adjust if the owner prefers otherwise.

- **Vite + React + TypeScript**
- **React Router** for pages and protected routes
- **TanStack Query** for fetching, caching and invalidation (e.g. invalidate the
  posts list after create/edit/delete)
- A small **`fetch` wrapper** (`src/api/client.ts`) that adds the bearer token,
  unwraps `data`, turns error bodies into a typed error, and handles the
  single-flight refresh on 401
- **React Hook Form** (optional) with server `details` mapped onto fields
- **Vitest + React Testing Library**, with **MSW** to mock the API in tests
- Styling: any. Plain CSS modules or Tailwind are both fine.

Location: a `frontend/` folder at the repo root keeps the frontend and backend
in one repo and branch.
