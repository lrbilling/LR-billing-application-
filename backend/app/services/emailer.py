"""
Unified SMTP email service for Atithi Desk (L. R RESIDENCY).

All outbound email (connection test, plain-text test email, manual Send to Admin,
explicitly approved Send to Auditor, and APScheduler admin alerts) routes through
this module.

Never logs, returns, or exposes SMTP_PASSWORD.
"""

from __future__ import annotations

from dataclasses import dataclass
from email.message import EmailMessage
import logging
import smtplib
import socket
import ssl
from typing import Optional

import certifi

from app.config import ENV_FILE_PATH, settings

logger = logging.getLogger(__name__)


class EmailServiceError(RuntimeError):
    """Structured error with a safe user-facing message and HTTP status hint."""

    def __init__(self, message: str, *, code: str = "send_failed", http_status: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.http_status = http_status


@dataclass(frozen=True)
class SmtpStatus:
    configured: bool
    env_file: str
    host: str
    port: int
    use_tls: bool
    sender: str
    admin_recipient: str
    auditor_recipient: str
    report_recipient: str
    password_loaded: bool
    password_length: int
    missing_fields: list[str]

    def to_dict(self) -> dict[str, object]:
        return {
            "configured": self.configured,
            "envFile": self.env_file,
            "host": self.host,
            "port": self.port,
            "useTls": self.use_tls,
            "sender": self.sender,
            "adminRecipient": self.admin_recipient,
            "auditorRecipient": self.auditor_recipient,
            "reportRecipient": self.report_recipient,
            "passwordLoaded": self.password_loaded,
            "passwordLength": self.password_length,
            "missingFields": self.missing_fields,
        }


def get_smtp_status() -> SmtpStatus:
    host = settings.clean_smtp_host
    user = settings.clean_smtp_user
    pw = settings.clean_smtp_password
    missing = list(settings.smtp_missing_fields)
    if not settings.clean_report_email_to and not settings._clean(settings.admin_email_to) and not settings._clean(settings.auditor_email_to):
        missing.append("REPORT_EMAIL_TO")
    return SmtpStatus(
        configured=(len(missing) == 0),
        env_file=str(ENV_FILE_PATH),
        host=host,
        port=settings.smtp_port,
        use_tls=settings.smtp_use_tls,
        sender=settings.clean_smtp_from,
        admin_recipient=settings.resolved_admin_email,
        auditor_recipient=settings.resolved_auditor_email,
        report_recipient=settings.clean_report_email_to,
        password_loaded=bool(pw),
        password_length=len(pw),
        missing_fields=missing,
    )


def _split_recipients(raw: str) -> list[str]:
    return [part.strip() for part in raw.split(",") if part.strip()]


def _validate_base_config(*, require_auth: bool = True, require_recipient: Optional[str] = None) -> None:
    missing: list[str] = []
    if not settings.clean_smtp_host:
        missing.append("SMTP_HOST")
    if require_auth:
        if not settings.clean_smtp_user:
            missing.append("SMTP_USER")
        if not settings.clean_smtp_password:
            missing.append("SMTP_PASSWORD")
    if require_recipient is not None and not _split_recipients(require_recipient):
        missing.append("REPORT_EMAIL_TO")

    if missing:
        joined = ", ".join(missing)
        raise EmailServiceError(
            f"SMTP email is not configured. Missing {joined} in {ENV_FILE_PATH}.",
            code="not_configured",
            http_status=400,
        )


def _translate_smtp_exception(exc: Exception, *, host: str, port: int) -> EmailServiceError:
    if isinstance(exc, EmailServiceError):
        return exc
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return EmailServiceError(
            "SMTP authentication failed. Verify SMTP_USER and ensure SMTP_PASSWORD is a valid "
            "16-character Google App Password (with 2-Step Verification enabled).",
            code="auth_failed",
            http_status=502,
        )
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return EmailServiceError(
            f"SMTP connection to {host}:{port} timed out. Check network connectivity, firewall rules, "
            "and confirm port 587 is reachable.",
            code="timeout",
            http_status=504,
        )
    if isinstance(exc, (socket.gaierror, ConnectionRefusedError, OSError)):
        return EmailServiceError(
            f"Could not connect to SMTP server {host}:{port} ({exc.__class__.__name__}). "
            "Verify SMTP_HOST, SMTP_PORT, and internet access.",
            code="connection_failed",
            http_status=502,
        )
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return EmailServiceError(
            "The SMTP server rejected the recipient email address. Check REPORT_EMAIL_TO / target email.",
            code="send_failed",
            http_status=502,
        )
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return EmailServiceError(
            "The SMTP server rejected the sender address. Check SMTP_FROM and SMTP_USER.",
            code="send_failed",
            http_status=502,
        )
    if isinstance(exc, smtplib.SMTPException):
        return EmailServiceError(
            f"SMTP email submission failed: {exc}",
            code="send_failed",
            http_status=502,
        )
    return EmailServiceError(
        f"Unexpected email delivery error: {exc}",
        code="send_failed",
        http_status=502,
    )


def _open_authenticated_smtp(*, require_auth: bool = True) -> smtplib.SMTP:
    host = settings.clean_smtp_host
    port = settings.smtp_port
    timeout = max(5, int(settings.smtp_timeout_seconds))
    user = settings.clean_smtp_user
    password = settings.clean_smtp_password

    smtp: Optional[smtplib.SMTP] = None
    try:
        smtp = smtplib.SMTP(host, port, timeout=timeout)
        smtp.ehlo()
        if settings.smtp_use_tls:
            context = ssl.create_default_context(cafile=certifi.where())
            smtp.starttls(context=context)
            smtp.ehlo()
        if require_auth or (user and password):
            smtp.login(user, password)
        return smtp
    except Exception as exc:
        if smtp is not None:
            try:
                smtp.quit()
            except Exception:
                pass
        raise _translate_smtp_exception(exc, host=host, port=port) from exc


def verify_smtp_connection() -> dict[str, object]:
    """
    Verifies SMTP TCP connection, STARTTLS handshake, and authentication login
    without sending any email message.
    """
    _validate_base_config(require_auth=True, require_recipient=None)
    host = settings.clean_smtp_host
    port = settings.smtp_port
    smtp = _open_authenticated_smtp(require_auth=True)
    try:
        smtp.noop()
    finally:
        try:
            smtp.quit()
        except Exception:
            pass

    logger.info("SMTP connection test succeeded for %s:%s (TLS=%s).", host, port, settings.smtp_use_tls)
    return {
        "ok": True,
        "host": host,
        "port": port,
        "useTls": settings.smtp_use_tls,
        "sender": settings.clean_smtp_from,
        "message": f"Connected and authenticated to {host}:{port} successfully.",
    }


def send_email(
    *,
    recipient: str,
    subject: str,
    body: str,
    attachment_bytes: Optional[bytes] = None,
    attachment_filename: Optional[str] = None,
    attachment_subtype: str = "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    attachments: Optional[list[tuple[str, bytes]]] = None,
) -> dict[str, object]:
    """Sends a single email (optionally with one or more attachments) via unified SMTP settings."""
    _validate_base_config(require_auth=True, require_recipient=recipient)
    recipients = _split_recipients(recipient)
    sender = settings.clean_smtp_from
    if not sender:
        raise EmailServiceError(
            f"SMTP email is not configured. Missing SMTP_FROM / SMTP_USER in {ENV_FILE_PATH}.",
            code="not_configured",
            http_status=400,
        )

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content(body)

    attached_count = 0
    if attachments:
        for fname, content in attachments:
            if fname and content is not None:
                msg.add_attachment(
                    content,
                    maintype="application",
                    subtype=attachment_subtype,
                    filename=fname,
                )
                attached_count += 1
    elif attachment_bytes is not None and attachment_filename:
        msg.add_attachment(
            attachment_bytes,
            maintype="application",
            subtype=attachment_subtype,
            filename=attachment_filename,
        )
        attached_count = 1

    host = settings.clean_smtp_host
    port = settings.smtp_port
    smtp = _open_authenticated_smtp(require_auth=True)
    try:
        smtp.send_message(msg)
    except Exception as exc:
        raise _translate_smtp_exception(exc, host=host, port=port) from exc
    finally:
        try:
            smtp.quit()
        except Exception:
            pass

    logger.info("Email sent via %s:%s to %d recipient(s).", host, port, len(recipients))
    return {
        "ok": True,
        "recipients": recipients,
        "subject": subject,
        "hasAttachment": attached_count > 0,
        "attachmentCount": attached_count,
    }


def send_test_email(recipient: Optional[str] = None) -> dict[str, object]:
    """
    Sends a simple plain-text test email WITHOUT any confidential billing attachments.
    """
    target = (recipient or "").strip() or settings.clean_report_email_to or settings.resolved_admin_email
    _validate_base_config(require_auth=True, require_recipient=target)
    body = (
        "This is a test email from Atithi Desk (L. R RESIDENCY).\n\n"
        "Your SMTP email configuration is working correctly.\n"
        "No billing data or confidential attachments are included in this message."
    )
    res = send_email(
        recipient=target,
        subject="Atithi Desk — Test Email Connection",
        body=body,
    )
    return {
        **res,
        "recipient": ", ".join(res["recipients"]),
        "message": f"Test email sent successfully to {', '.join(res['recipients'])} (no attachments).",
    }
