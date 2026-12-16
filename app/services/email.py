"""SMTP email notifications for AmarPay.

Sends payment alerts, review reminders, and receipts to the owner.
Configured via settings (smtp_host, smtp_port, smtp_user, smtp_password,
smtp_from, admin_email). Silently no-ops when no admin_email is set.
"""

from __future__ import annotations

import smtplib
from email.message import EmailMessage

from app.core.config import get_settings


def send_email(to: str, subject: str, body: str) -> None:
    """Send a plain-text email. No-ops when email is not configured."""

    settings = get_settings()
    if not settings.admin_email:
        return

    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
            if settings.smtp_user and settings.smtp_password:
                server.starttls()
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
    except (OSError, smtplib.SMTPException):
        # Email is best-effort; never block the payment flow on delivery failure.
        pass
