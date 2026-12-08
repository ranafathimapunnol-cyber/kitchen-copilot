"""Outgoing email over SMTP.

The application's only email path. Uses the standard library, so no new
dependency. Errors raised from here carry a short, safe description: never
the SMTP password, never the message body (which may contain a link).
"""

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from app.core.config import settings

logger = logging.getLogger(__name__)


class EmailDeliveryError(Exception):
    """The email was not delivered. The message is safe to log.
    `retryable` is False when trying again cannot help (not configured,
    refused recipient, rejected login). `kind` says which part failed:
    AUTH_IP_BLOCKED, AUTH_REJECTED, NETWORK, TLS, SENDER_REFUSED,
    RECIPIENT_REFUSED, NOT_CONFIGURED or SMTP."""

    retryable = True
    kind = "SMTP"


class EmailNotConfiguredError(EmailDeliveryError):
    """SMTP_HOST or EMAIL_FROM is not set."""

    retryable = False
    kind = "NOT_CONFIGURED"


# SMTP failures that a later attempt cannot fix.
PERMANENT_SMTP_ERRORS = (smtplib.SMTPAuthenticationError, smtplib.SMTPRecipientsRefused,
                         smtplib.SMTPSenderRefused, smtplib.SMTPNotSupportedError)


def is_email_configured() -> bool:
    return bool(settings.SMTP_HOST and settings.EMAIL_FROM)


def settings_summary() -> dict:
    """What the Admin may see of the email settings: never the password
    or the username."""
    security = "SSL/TLS" if settings.SMTP_SSL else "STARTTLS" if settings.SMTP_STARTTLS else "None"
    return {"configured": is_email_configured(), "host": settings.SMTP_HOST, "port": settings.SMTP_PORT,
            "security": security, "authentication": bool(settings.SMTP_USERNAME and settings.SMTP_PASSWORD),
            "from_email": settings.EMAIL_FROM, "from_name": settings.EMAIL_FROM_NAME,
            "timeout_seconds": settings.SMTP_TIMEOUT_SECONDS}


def build_message(
    to_address: str,
    subject: str,
    text_body: str,
    html_body: str | None = None,
    attachments: list[tuple[str, str, bytes]] | None = None,
) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr(
        (settings.EMAIL_FROM_NAME, settings.EMAIL_FROM or "")
    )
    message["To"] = to_address
    message["Subject"] = subject

    domain = (settings.EMAIL_FROM or "localhost").rpartition("@")[2]
    message["Message-ID"] = make_msgid(domain=domain or None)

    message.set_content(text_body)

    if html_body:
        message.add_alternative(html_body, subtype="html")

    for filename, content_type, content in attachments or []:
        maintype, _, subtype = content_type.partition("/")
        message.add_attachment(content, maintype=maintype, subtype=subtype or "octet-stream", filename=filename)

    return message


def _open_server() -> smtplib.SMTP:
    context = ssl.create_default_context()
    if settings.SMTP_SSL:
        server = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=settings.SMTP_TIMEOUT_SECONDS,
                                  context=context)
    else:
        server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=settings.SMTP_TIMEOUT_SECONDS)
    return server, context


def _smtp_code(exc: Exception) -> int | None:
    code = getattr(exc, "smtp_code", None)
    return code if isinstance(code, int) else None


def _classify(exc: Exception) -> tuple[str, str]:
    """(kind, safe message) for an SMTP failure, so a refused login, a
    blocked IP address and an unreachable server read differently (and
    differently from a web server or API error). Messages use fixed wording
    and at most the numeric SMTP code: the server's own text can echo
    account details, so it is only inspected, never stored or logged."""
    name, code = type(exc).__name__, _smtp_code(exc)
    shown = f"{name} {code}" if code else name
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        reply = getattr(exc, "smtp_error", b"") or b""
        reply = reply.decode(errors="replace") if isinstance(reply, bytes) else str(reply)
        if code == 525 or "unauthorized ip" in reply.lower() or "unauthorised ip" in reply.lower():
            return ("AUTH_IP_BLOCKED", "SMTP login refused: this server's IP address is not authorised at the "
                                       f"mail provider. Add it to the provider's authorised IP list ({shown}).")
        return ("AUTH_REJECTED", f"SMTP login refused: check the SMTP login and SMTP key ({shown}).")
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return ("RECIPIENT_REFUSED", f"The mail server refused the recipient ({shown}).")
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return ("SENDER_REFUSED", f"The mail server refused the sender address (EMAIL_FROM) ({shown}).")
    if isinstance(exc, (smtplib.SMTPNotSupportedError, ssl.SSLError)):
        return ("TLS", f"Could not set up a secure connection with the mail server ({shown}).")
    # smtplib's exceptions are OSErrors too: only real socket errors count.
    if isinstance(exc, (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError)) or (
            isinstance(exc, OSError) and not isinstance(exc, smtplib.SMTPException)):
        return ("NETWORK", "Could not reach the mail server or the connection was dropped; "
                           f"this is usually temporary ({shown}).")
    return ("SMTP", f"SMTP delivery failed ({shown}).")


def _safe_error(exc: Exception) -> EmailDeliveryError:
    # Fixed wording plus the exception class and numeric code only. Callers
    # raise it "from None", so the server's text never reaches the logs.
    kind, message = _classify(exc)
    error = EmailDeliveryError(message)
    error.kind = kind
    error.retryable = not isinstance(exc, PERMANENT_SMTP_ERRORS)
    return error


def send_email(
    to_address: str,
    subject: str,
    text_body: str,
    html_body: str | None = None,
    attachments: list[tuple[str, str, bytes]] | None = None,
) -> None:
    """Sends one email or raises EmailDeliveryError. Never reports success
    for a message the server did not accept. `attachments` are (file name,
    content type, bytes)."""
    if not is_email_configured():
        raise EmailNotConfiguredError("Email is not configured.")

    message = build_message(to_address, subject, text_body, html_body, attachments)

    try:
        server, context = _open_server()
        with server:
            if not settings.SMTP_SSL and settings.SMTP_STARTTLS:
                server.starttls(context=context)

            if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                server.login(
                    settings.SMTP_USERNAME,
                    settings.SMTP_PASSWORD.get_secret_value(),
                )

            refused = server.send_message(message)

        if refused:
            error = EmailDeliveryError("The mail server refused the recipient.")
            error.retryable = False
            raise error

    except EmailDeliveryError:
        raise
    except (smtplib.SMTPException, OSError) as exc:
        raise _safe_error(exc) from None


def check_connection() -> None:
    """Connects, negotiates TLS and logs in, without sending anything.
    Raises EmailDeliveryError with a safe reason. Only the configured
    server is ever contacted."""
    if not is_email_configured():
        raise EmailNotConfiguredError("Email is not configured.")
    try:
        server, context = _open_server()
        with server:
            if not settings.SMTP_SSL and settings.SMTP_STARTTLS:
                server.starttls(context=context)
            if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD.get_secret_value())
            code, _reply = server.noop()
            if code != 250:
                raise EmailDeliveryError(f"The mail server answered {code} to a check.")
    except EmailDeliveryError:
        raise
    except (smtplib.SMTPException, OSError) as exc:
        raise _safe_error(exc) from None
