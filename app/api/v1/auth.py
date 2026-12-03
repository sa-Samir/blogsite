"""Register, log in/out, refresh tokens, and verify email addresses.

Login flow:
1. POST /auth/login     -> access_token (short-lived) + refresh_token (long-lived)
2. Call the API with    Authorization: Bearer <access_token>
3. Before it expires (data.expires_in seconds), or after getting a 401:
   POST /auth/refresh with the refresh_token -> a NEW pair of tokens.
   Throw the old refresh token away: each one works only once.
4. POST /auth/logout with the refresh_token ends that session.

Email verification flow:
1. POST /auth/register creates the user (is_verified = False) and, AFTER
   responding, emails them a link containing a signed token.
2. They click it: GET /auth/verify-email?token=...  -> is_verified = True
3. Lost or expired link? Log in and POST /auth/resend-verification.
"""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import refresh_tokens
from app.config import settings
from app.database import get_db
from app.mailer import send_verification_email
from app.models import User
from app.responses import ok
from app.schemas import Envelope, LoginRequest, RefreshRequest, Token, UserCreate, UserRead
from app.security import (
    authenticate_user,
    create_access_token,
    create_email_verification_token,
    get_current_user,
    hash_password,
    read_email_verification_token,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def token_pair(db: Session, user: User) -> Token:
    """A fresh access token plus a refresh token. The caller must commit."""
    return Token(
        access_token=create_access_token(user.id),
        refresh_token=refresh_tokens.issue(db, user),
        expires_in=settings.access_token_expire_minutes * 60,
    )


def queue_verification_email(background_tasks: BackgroundTasks, user: User) -> None:
    """Schedule the email to be sent after the response goes out.

    We pass plain values (email, username, token), not the User object: the
    database session is closed by the time the background task runs.
    """
    token = create_email_verification_token(user.id, user.email)
    background_tasks.add_task(send_verification_email, user.email, user.username, token)


@router.post("/register", response_model=Envelope[UserRead], status_code=status.HTTP_201_CREATED)
def register(
    user_in: UserCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    email = user_in.email.lower()  # store emails in one consistent form

    existing = db.scalar(
        select(User).where(or_(User.username == user_in.username, User.email == email))
    )
    if existing is not None:
        # 409 Conflict: the request is fine, but clashes with existing data.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username or email is already registered",
        )

    user = User(
        username=user_in.username,
        email=email,
        hashed_password=hash_password(user_in.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    # Welcome + "confirm your email" message. The user gets their 201
    # immediately; even if sending fails, the account is already created.
    queue_verification_email(background_tasks, user)

    # response_model=Envelope[UserRead] means the hash is never sent back.
    return ok("Account created. Check your email to confirm your address.", user)


@router.post("/login", response_model=Envelope[Token])
def login(credentials: LoginRequest, db: Session = Depends(get_db)):
    """Log in with a username (or email) and password, sent as JSON:

        {"username": "alice", "password": "s3cret-pass"}

    Returns `data.access_token` (send it on later requests as the header
    `Authorization: Bearer <token>`; in /docs, paste it into the Authorize
    dialog) and `data.refresh_token` (keep it safe; use it with
    POST /auth/refresh to get new tokens without the password).
    """
    user = authenticate_user(db, credentials.username, credentials.password)
    if user is None:
        # Same message for "no such user" and "wrong password", so we don't
        # reveal which usernames exist.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    tokens = token_pair(db, user)  # a new refresh-token family = a new session
    db.commit()
    return ok("Logged in", tokens)


@router.post("/refresh", response_model=Envelope[Token])
def refresh(body: RefreshRequest, db: Session = Depends(get_db)):
    """Swap a refresh token for a new access token AND a new refresh token.

    The refresh token you send stops working. Store the new one. Sending an
    old one again counts as theft and logs out that whole session.
    """
    user, new_refresh_token = refresh_tokens.rotate(db, body.refresh_token)
    tokens = Token(
        access_token=create_access_token(user.id),
        refresh_token=new_refresh_token,
        expires_in=settings.access_token_expire_minutes * 60,
    )
    db.commit()
    return ok("Tokens refreshed", tokens)


@router.post("/logout", response_model=Envelope[None])
def logout(body: RefreshRequest, db: Session = Depends(get_db)):
    """End this session by cancelling its refresh token.

    No access token needed: having the refresh token is proof enough. Always
    succeeds, even for unknown tokens, so logging out twice is harmless.

    Note: an access token already handed out keeps working until it expires
    (at most ACCESS_TOKEN_EXPIRE_MINUTES). The app should simply delete it.
    """
    refresh_tokens.revoke(db, body.refresh_token)
    db.commit()
    return ok("Logged out")


@router.post("/logout-all", response_model=Envelope[None])
def logout_all(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Log out on every device: cancel all of the user's refresh tokens.

    Useful after a lost phone or a suspected stolen password.
    """
    refresh_tokens.revoke_all_for_user(db, current_user.id)
    db.commit()
    return ok("Logged out on all devices")


@router.get("/verify-email", response_model=Envelope[None])
def verify_email(
    token: str = Query(description="The token from the link in the email"),
    db: Session = Depends(get_db),
):
    """Confirm an email address. This is the link inside the email.

    It's a GET because links in emails can only do GETs. That's acceptable
    here because it's harmless to repeat: clicking twice, or an email app
    opening the link to scan it, just verifies an already-verified address.
    """
    invalid_link = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="This verification link is invalid or has expired",
    )

    data = read_email_verification_token(token)
    if data is None:
        raise invalid_link
    user_id, email = data

    user = db.get(User, user_id)
    # Email must still match: a link only proves ownership of the address
    # it was sent to.
    if user is None or user.email != email:
        raise invalid_link

    if user.is_verified:
        return ok("Your email is already verified")

    user.is_verified = True
    db.commit()
    return ok("Thanks! Your email is now verified")


@router.post(
    "/resend-verification",
    response_model=Envelope[None],
    status_code=status.HTTP_202_ACCEPTED,
)
def resend_verification(
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
):
    """Send a new verification email to the logged-in user.

    Requires login, so nobody can use this to flood someone else's inbox
    or to find out which email addresses have accounts.

    202 Accepted = "we'll do it", since the email is sent after responding.
    """
    if current_user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your email is already verified",
        )
    queue_verification_email(background_tasks, current_user)
    return ok(f"Verification email sent to {current_user.email}")
