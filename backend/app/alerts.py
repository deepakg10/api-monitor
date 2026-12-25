"""Email alerts over SMTP."""

import logging
import smtplib
import ssl
from collections.abc import Callable
from email.message import EmailMessage

from .config import Settings

log = logging.getLogger(__name__)


def build_message(settings: Settings, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()  # rejects line breaks in headers, which prevents header injection
    message["Subject"] = subject
    message["From"] = settings.alert_from
    message["To"] = settings.alert_to
    message.set_content(body)
    return message


def send_alert(
    settings: Settings, subject: str, body: str, connect: Callable = smtplib.SMTP
) -> bool:
    """Returns whether the email was sent. Never raises, so checks carry on if email fails."""
    if not settings.alerts_enabled:
        return False
    try:
        with connect(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            if settings.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(build_message(settings, subject, body))
        return True
    except (OSError, smtplib.SMTPException, ValueError) as problem:
        log.error("Alert email could not be sent: %s", type(problem).__name__)
        return False
