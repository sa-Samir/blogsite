import re
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import jwt
import pytest

from app import mailer
from app.config import settings
from app.security import create_email_verification_token

USER = {"username": "alice", "email": "alice@example.com", "password": "s3cret-pass"}


def register(client, **overrides):
    return client.post("/api/v1/auth/register", json={**USER, **overrides})


def auth_headers(client, username="alice", password="s3cret-pass"):
    token = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    return {"Authorization": f"Bearer {token.json()['data']['access_token']}"}


def text_body(msg) -> str:
    return msg.get_body(preferencelist=("plain",)).get_content()


def html_body(msg) -> str:
    return msg.get_body(preferencelist=("html",)).get_content()


def token_from(msg) -> str:
    """Pull the token out of the link in an email, like a user clicking it."""
    return re.search(r"/api/v1/auth/verify-email\?token=(\S+)", text_body(msg)).group(1)


def is_verified(client) -> bool:
    return client.get("/api/v1/users/me", headers=auth_headers(client)).json()["data"]["is_verified"]


# ---------- the email sent on registration ----------


def test_register_sends_one_welcome_email(client, outbox):
    register(client)

    assert len(outbox) == 1
    msg = outbox[0]
    assert msg["To"] == "alice@example.com"
    assert msg["From"] == settings.email_from
    assert "Welcome" in msg["Subject"]
    assert "Hi alice" in text_body(msg)
    # Both versions contain the same link.
    link = f"{settings.app_base_url}/api/v1/auth/verify-email?token={token_from(msg)}"
    assert link in text_body(msg)
    assert link in html_body(msg)


def test_failed_registration_sends_no_email(client, outbox):
    register(client)
    outbox.clear()
    assert register(client).status_code == 409  # duplicate
    assert register(client, username="x").status_code == 422  # invalid
    assert outbox == []


def test_registration_still_works_if_email_fails(client, monkeypatch):
    def broken_mail_server(msg):
        raise ConnectionRefusedError("mail server is down")

    monkeypatch.setattr("app.mailer.deliver", broken_mail_server)
    resp = register(client)
    assert resp.status_code == 201  # the account exists anyway
    assert auth_headers(client)  # and the user can log in


# ---------- clicking the link ----------


def test_link_verifies_the_user(client, outbox):
    register(client)
    assert is_verified(client) is False

    resp = client.get("/api/v1/auth/verify-email", params={"token": token_from(outbox[0])})
    assert resp.status_code == 200
    assert resp.json() == {"message": "Thanks! Your email is now verified", "data": None}
    assert is_verified(client) is True


def test_clicking_twice_is_fine(client, outbox):
    register(client)
    token = token_from(outbox[0])
    client.get("/api/v1/auth/verify-email", params={"token": token})

    resp = client.get("/api/v1/auth/verify-email", params={"token": token})
    assert resp.status_code == 200
    assert resp.json()["message"] == "Your email is already verified"


@pytest.mark.parametrize("bad_token", ["garbage", "", "a.b.c"])
def test_bad_token_is_400(client, bad_token):
    resp = client.get("/api/v1/auth/verify-email", params={"token": bad_token})
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "bad_request"


def test_missing_token_is_422(client):
    assert client.get("/api/v1/auth/verify-email").status_code == 422


def test_expired_token_is_400(client, outbox):
    user_id = register(client).json()["data"]["id"]
    expired = jwt.encode(
        {"sub": user_id, "email": USER["email"], "type": "verify_email",
         "exp": datetime.now(UTC) - timedelta(minutes=1)},
        settings.secret_key, algorithm=settings.algorithm,
    )
    assert client.get("/api/v1/auth/verify-email", params={"token": expired}).status_code == 400
    assert is_verified(client) is False


def test_token_for_a_different_email_is_400(client):
    # e.g. the user changed their email after this link was sent
    user_id = register(client).json()["data"]["id"]
    token = create_email_verification_token(user_id, "old-address@example.com")
    assert client.get("/api/v1/auth/verify-email", params={"token": token}).status_code == 400


# ---------- tokens can't be swapped ----------


def test_login_token_cannot_verify_email(client):
    register(client)
    login_token = auth_headers(client)["Authorization"].removeprefix("Bearer ")
    assert client.get("/api/v1/auth/verify-email", params={"token": login_token}).status_code == 400
    assert is_verified(client) is False


def test_verification_token_cannot_log_you_in(client, outbox):
    register(client)
    headers = {"Authorization": f"Bearer {token_from(outbox[0])}"}
    assert client.get("/api/v1/users/me", headers=headers).status_code == 401


# ---------- resending ----------


def test_resend_requires_login(client):
    assert client.post("/api/v1/auth/resend-verification").status_code == 401


def test_resend_sends_a_new_working_link(client, outbox):
    register(client)
    outbox.clear()

    resp = client.post("/api/v1/auth/resend-verification", headers=auth_headers(client))
    assert resp.status_code == 202
    assert len(outbox) == 1 and outbox[0]["To"] == "alice@example.com"

    client.get("/api/v1/auth/verify-email", params={"token": token_from(outbox[0])})
    assert is_verified(client) is True


def test_resend_when_already_verified_is_409(client, outbox):
    register(client)
    client.get("/api/v1/auth/verify-email", params={"token": token_from(outbox[0])})
    outbox.clear()

    resp = client.post("/api/v1/auth/resend-verification", headers=auth_headers(client))
    assert resp.status_code == 409
    assert outbox == []


# ---------- the mailer itself ----------


def test_html_escapes_user_values():
    html, text = mailer.render("verify_email", username="<script>x</script>", link="L", expire_hours=1)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "<script>x</script>" in text  # plain text needs no escaping


@pytest.fixture
def real_deliver(monkeypatch):
    """Undo the autouse outbox fixture, and fake smtplib.SMTP instead, so we
    can test deliver() itself without a mail server."""
    monkeypatch.setattr("app.mailer.deliver", REAL_DELIVER)
    smtp_class = MagicMock()
    monkeypatch.setattr("app.mailer.smtplib.SMTP", smtp_class)
    # `with smtplib.SMTP(...) as smtp:` gives us this object:
    return smtp_class, smtp_class.return_value.__enter__.return_value


REAL_DELIVER = mailer.deliver  # saved before any test replaces it


def sample_message():
    return mailer.build_message("bob@example.com", "Hi", "<p>Hi</p>", "Hi")


def test_deliver_only_logs_when_disabled(real_deliver, monkeypatch, caplog):
    smtp_class, _ = real_deliver
    monkeypatch.setattr(settings, "emails_enabled", False)

    mailer.deliver(sample_message())

    smtp_class.assert_not_called()
    assert "NOT sent" in caplog.text and "bob@example.com" in caplog.text


def test_deliver_uses_smtp_when_enabled(real_deliver, monkeypatch):
    smtp_class, smtp = real_deliver
    for name, value in {
        "emails_enabled": True, "smtp_host": "smtp.example.com", "smtp_port": 587,
        "smtp_starttls": True, "smtp_user": "user", "smtp_password": "pw",
    }.items():
        monkeypatch.setattr(settings, name, value)

    msg = sample_message()
    mailer.deliver(msg)

    smtp_class.assert_called_once_with("smtp.example.com", 587, timeout=10)
    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with("user", "pw")
    smtp.send_message.assert_called_once_with(msg)


def test_deliver_skips_login_for_mailpit(real_deliver, monkeypatch):
    _, smtp = real_deliver
    monkeypatch.setattr(settings, "emails_enabled", True)
    monkeypatch.setattr(settings, "smtp_starttls", False)
    monkeypatch.setattr(settings, "smtp_user", "")  # empty in .env = no login

    mailer.deliver(sample_message())

    smtp.starttls.assert_not_called()
    smtp.login.assert_not_called()
    smtp.send_message.assert_called_once()
