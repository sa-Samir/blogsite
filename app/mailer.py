"""Building and sending emails.

Flow:  build the message (templates)  ->  deliver()  ->  SMTP server or log

Everything here uses Python's standard library (smtplib, email) plus Jinja2
for the templates, so no extra packages are needed.
"""

import logging
import smtplib
from email.message import EmailMessage
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.config import API_V1_PATH, settings

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).parent / "templates" / "email"

# autoescape for .html: if a username contained "<script>", it would be shown
# as text instead of becoming part of the email's HTML.
templates = Environment(
    loader=FileSystemLoader(TEMPLATES_DIR),
    autoescape=select_autoescape(["html"]),
)


def render(template_name: str, **context) -> tuple[str, str]:
    """Render <name>.html and <name>.txt with the same values.

    Returns (html, text). Emails include both: some email apps only show
    plain text, and spam filters trust emails that have both versions.
    """
    context = {"app_name": settings.app_name, **context}
    html = templates.get_template(f"{template_name}.html").render(**context)
    text = templates.get_template(f"{template_name}.txt").render(**context)
    return html, text


def build_message(to: str, subject: str, html: str, text: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = settings.email_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)  # plain-text version first...
    msg.add_alternative(html, subtype="html")  # ...then HTML; apps pick the best
    return msg


def deliver(msg: EmailMessage) -> None:
    """Actually send the message, or just log it when emails are disabled.

    Tests replace this function with a fake that collects messages in a
    list (see tests/conftest.py), so tests never send real email.
    """
    if not settings.emails_enabled:
        logger.warning(
            "EMAILS_ENABLED=false, so this email was NOT sent:\n"
            "To: %s\nSubject: %s\n\n%s",
            msg["To"],
            msg["Subject"],
            msg.get_body(preferencelist=("plain",)).get_content(),
        )
        return

    # timeout: give up after 10s instead of hanging forever if the server
    # doesn't answer.
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
        if settings.smtp_starttls:
            smtp.starttls()  # encrypt before sending the password
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password or "")
        smtp.send_message(msg)


def send_verification_email(to: str, username: str, token: str) -> None:
    """The welcome email, which also asks the user to confirm their address.

    Runs as a background task AFTER the register response has been sent, so
    it must never raise: a broken mail server shouldn't break anything else.
    Failures are logged so you can see them in the server output.
    """
    link = f"{settings.app_base_url}{API_V1_PATH}/auth/verify-email?token={token}"
    try:
        html, text = render(
            "verify_email",
            username=username,
            link=link,
            expire_hours=settings.email_verification_expire_hours,
        )
        subject = f"Welcome to {settings.app_name}! Please confirm your email"
        deliver(build_message(to, subject, html, text))
    except Exception:
        logger.exception("Could not send verification email to %s", to)
