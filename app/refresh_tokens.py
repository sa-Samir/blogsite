"""Refresh tokens: stay logged in without re-entering the password.

Why two kinds of token?
- The ACCESS token (a JWT) is sent with every request. It's checked without
  touching the database, which is fast, but it can't be cancelled before
  it expires. So it's kept short (ACCESS_TOKEN_EXPIRE_MINUTES).
- The REFRESH token is long-lived (REFRESH_TOKEN_EXPIRE_DAYS) and only ever
  sent to POST /api/v1/auth/refresh to get a new access token. It IS stored in the
  database, so it can be cancelled: that's what logout does.

Rotation and reuse detection:
- Each refresh token works ONCE. Using it revokes it and returns a new one.
- If a token that was already used shows up again, two parties have a copy
  of it: the real user and probably an attacker. We can't tell which is
  which, so we revoke the whole family (every token descended from that
  login). Both are logged out, and the real user just logs in again.

The token the client gets is a random string (not a JWT): there's nothing
to read inside it. It only means something together with our database.
"""

import hashlib
import secrets
import uuid
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.models import RefreshToken, User, as_utc, utc_now


def _hash(raw_token: str) -> str:
    """SHA-256 of the token, which is what we store.

    A plain fast hash is fine here (unlike passwords, which need a slow
    hash like Argon2): the token is 256 random bits, so there's nothing to
    guess. Hashing only stops a stolen database copy from being usable.
    """
    return hashlib.sha256(raw_token.encode()).hexdigest()


def issue(db: Session, user: User, family_id: uuid.UUID | None = None) -> str:
    """Create a refresh token for `user` and return it (the only time the
    raw value exists on our side).

    family_id=None starts a new family (a new login). Rotation passes the
    old token's family so the chain stays linked.
    """
    raw_token = secrets.token_urlsafe(32)  # 32 random bytes ≈ 43 characters
    db.add(
        RefreshToken(
            user_id=user.id,
            family_id=family_id or uuid.uuid4(),
            token_hash=_hash(raw_token),
            expires_at=utc_now() + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    return raw_token


def _invalid() -> HTTPException:
    # One message for every failure (unknown, expired, revoked), so a client
    # can't learn which tokens exist or were used.
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired refresh token. Please log in again.",
    )


def rotate(db: Session, raw_token: str) -> tuple[User, str]:
    """Use a refresh token: revoke it, issue its replacement.

    Returns (user, new_raw_token). Raises a 401 if the token can't be used.
    The caller must commit.
    """
    token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _hash(raw_token)))
    if token is None:
        raise _invalid()

    if token.revoked_at is not None:
        # Reuse of a spent token: lock the whole family. Commit right away,
        # because we're about to raise, and raising skips the caller's commit.
        revoke_family(db, token.family_id)
        db.commit()
        raise _invalid()

    if as_utc(token.expires_at) <= utc_now():
        raise _invalid()

    token.revoked_at = utc_now()
    return token.user, issue(db, token.user, family_id=token.family_id)


def revoke(db: Session, raw_token: str) -> None:
    """Logout: cancel one refresh token. Unknown tokens are ignored, so
    logging out twice is fine. The caller must commit."""
    token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _hash(raw_token)))
    if token is not None and token.revoked_at is None:
        token.revoked_at = utc_now()


def revoke_family(db: Session, family_id: uuid.UUID) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utc_now())
    )


def revoke_all_for_user(db: Session, user_id: uuid.UUID) -> None:
    """"Log out everywhere": cancel every refresh token the user has."""
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utc_now())
    )
