import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import Settings
from app.core.logging import logger


def deliver_password_reset(settings: Settings, email: str, token: str) -> None:
    subject = "Reset your Operate AI password"
    link = f"{settings.frontend_origin}/reset-password#token={token}"
    deliver_email(
        settings, email, subject, f"{subject}\n\n{link}\n\nIgnore if you did not request this."
    )


def deliver_workspace_invitation(
    settings: Settings, email: str, organization: str, token: str
) -> None:
    link = f"{settings.frontend_origin}/workspaces/join#token={token}"
    deliver_email(
        settings,
        email,
        "Your Operate AI workspace invitation",
        f"You have been invited to join {organization}.\n\n{link}\n\nThis link expires in 7 days.",
    )


def deliver_email(settings: Settings, email: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = settings.smtp_sender
    message["To"] = email
    message["Subject"] = subject
    message.set_content(body)

    try:
        context = ssl.create_default_context()
        options = (settings.smtp_host, settings.smtp_port)
        connection = (
            smtplib.SMTP_SSL(*options, timeout=5, context=context)
            if settings.smtp_security == "tls"
            else smtplib.SMTP(*options, timeout=5)
        )
        with connection:
            if settings.smtp_security == "starttls":
                connection.starttls(context=context)
            if settings.smtp_username and settings.smtp_password:
                connection.login(settings.smtp_username, settings.smtp_password.get_secret_value())
            connection.send_message(message)
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        logger.warning("account_email_failed", extra={"exception_type": type(exc).__name__})
