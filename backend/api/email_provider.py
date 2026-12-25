from __future__ import annotations

import smtplib
from email.message import EmailMessage

from backend.api.settings import ApiSettings


class EmailDeliveryUnavailable(RuntimeError):
    pass


def send_password_reset_email(
    settings: ApiSettings,
    *,
    recipient: str,
    reset_token: str,
) -> bool:
    if not settings.smtp_host or not settings.smtp_from:
        raise EmailDeliveryUnavailable("SMTP is not configured")
    message = EmailMessage()
    message["Subject"] = "SAFER password reset"
    message["From"] = settings.smtp_from
    message["To"] = recipient
    message.set_content(
        "A password reset was requested for your SAFER account.\n\n"
        f"Use this reset token through the SAFER password reset page:\n{reset_token}\n\n"
        "If you did not request this, ignore this email."
    )
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=8) as server:
            if settings.smtp_use_tls:
                server.starttls()
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(message)
        return True
    except (smtplib.SMTPException, OSError, TimeoutError) as exc:
        raise EmailDeliveryUnavailable("SMTP delivery failed") from exc
