"""Password hashing, login tokens (JWT), and the "who is logged in?" dependency.

How login works:
1. The user sends username + password to POST /api/v1/auth/login.
2. We check the password against the stored hash.
3. If it matches, we hand back a signed token (a JWT) that says "user 5".
4. The client sends that token on later requests in a header:
       Authorization: Bearer <token>
5. get_current_user() checks the signature and expiry, then loads the user.
Because the token is signed with SECRET_KEY, nobody can forge or edit one.
"""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User

# Argon2: a modern, deliberately slow hash, so stolen hashes are hard to crack.
password_hash = PasswordHash.recommended()

# Reads the `Authorization: Bearer <token>` header, and adds the "paste a
# token" box to the /docs Authorize dialog.
#
# (FastAPI's OAuth2PasswordBearer would add a username/password form there
# instead, but that form expects the login endpoint to return `access_token` at the
# top level. Ours returns it inside {"message", "data"}, so it couldn't work.)
bearer_scheme = HTTPBearer(
    auto_error=False,
    description="Paste data.access_token from POST /api/v1/auth/login (without 'Bearer ').",
)
# auto_error=False: return None instead of raising a 401 when no token is
# sent. We decide below whether a missing token is an error.


def get_token(
    bearer: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str | None:
    """The token from the Authorization header, or None if there isn't one."""
    return bearer.credentials if bearer is not None else None

# Token types (see create_access_token for why tokens carry a type).
ACCESS_TOKEN_TYPE = "access"
VERIFY_EMAIL_TOKEN_TYPE = "verify_email"

# Used when a username doesn't exist, so a wrong username takes as long to
# reject as a wrong password. Otherwise attackers could time the responses
# to discover which usernames exist.
DUMMY_HASH = password_hash.hash("dummy-password-for-timing")


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hash.verify(password, hashed)


def authenticate_user(db: Session, username_or_email: str, password: str) -> User | None:
    """Return the user if the credentials are right, otherwise None."""
    login = username_or_email.strip()
    user = db.scalar(
        select(User).where(or_(User.username == login, User.email == login.lower()))
    )
    if user is None:
        verify_password(password, DUMMY_HASH)  # waste the same time; see above
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


def create_access_token(user_id: uuid.UUID) -> str:
    expire = datetime.now(UTC) + timedelta(minutes=settings.access_token_expire_minutes)
    # "sub" (subject) = who the token is about. JWT wants it as a string,
    # e.g. "3f2b8c1e-6a4d-4e0b-9a77-2c1d5e8f9b10".
    # "type" says what this token is FOR. Login tokens and email-verification
    # tokens are signed with the same key, so without it a verification link
    # (which sits in someone's inbox for a day) would also work as a login.
    payload = {"sub": str(user_id), "type": ACCESS_TOKEN_TYPE, "exp": expire}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def create_email_verification_token(user_id: uuid.UUID, email: str) -> str:
    """Token for the link in the verification email.

    It includes the email address, so if the user later changes their email,
    old links stop working: they only prove ownership of the address they
    were sent to.
    """
    expire = datetime.now(UTC) + timedelta(hours=settings.email_verification_expire_hours)
    payload = {"sub": str(user_id), "email": email, "type": VERIFY_EMAIL_TOKEN_TYPE, "exp": expire}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def read_email_verification_token(token: str) -> tuple[uuid.UUID, str] | None:
    """Return (user_id, email) from a valid verification token, else None.

    None covers every way a token can be bad: wrong signature, expired,
    not a verification token, or garbage.
    """
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        if payload.get("type") != VERIFY_EMAIL_TOKEN_TYPE:
            return None
        return uuid.UUID(payload["sub"]), payload["email"]
    except (jwt.InvalidTokenError, KeyError, ValueError):
        return None


def get_current_user(
    token: str | None = Depends(get_token), db: Session = Depends(get_db)
) -> User:
    """Dependency for protected endpoints: returns the logged-in user or a 401.

    Use it like:  current_user: User = Depends(get_current_user)
    """
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return _user_from_token(token, db)


def get_current_user_optional(
    token: str | None = Depends(get_token), db: Session = Depends(get_db)
) -> User | None:
    """Like get_current_user, but for endpoints anyone may call.

    - No token sent      -> None (an anonymous visitor)
    - Valid token        -> the User
    - Bad/expired token  -> still a 401, so a client with a broken login
                            finds out instead of silently being treated
                            as anonymous.
    """
    if token is None:
        return None
    return _user_from_token(token, db)


def _user_from_token(token: str, db: Session) -> User:
    """Shared logic: check a token and load its user, or raise a 401."""
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        # decode() checks the signature AND the expiry time for us.
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        if payload.get("type") != ACCESS_TOKEN_TYPE:
            raise ValueError("not a login token")  # e.g. a verification token
        user_id = uuid.UUID(payload["sub"])  # ValueError if not a valid UUID
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise credentials_error

    user = db.get(User, user_id)
    if user is None:  # e.g. the account was deleted after the token was issued
        raise credentials_error
    return user
