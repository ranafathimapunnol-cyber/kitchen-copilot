"""SMTP failures are told apart (6 Dec 2026): a blocked IP address, a
refused login and an unreachable server each get their own safe message
and kind. Fake SMTP objects only; nothing connects or sends."""

import smtplib
import socket
import ssl

import pytest
from pydantic import SecretStr

from app.core import email as email_core
from app.core.config import settings

from tests.test_operational_authority import client, db, grant, world  # noqa: F401


def classify(exc):
    err = email_core._safe_error(exc)
    return err.kind, str(err), err.retryable


def test_each_failure_has_its_own_kind_and_safe_message():
    kind, text, retry = classify(smtplib.SMTPAuthenticationError(525, b"5.7.1 Unauthorized IP address 203.0.113.9"))
    assert kind == "AUTH_IP_BLOCKED" and "IP address is not authorised" in text and "525" in text and not retry
    assert "203.0.113.9" not in text and "Unauthorized" not in text          # server text never echoed
    kind, text, retry = classify(smtplib.SMTPAuthenticationError(535, b"5.7.8 credentials for user@x rejected"))
    assert kind == "AUTH_REJECTED" and "check the SMTP login and SMTP key" in text and not retry
    assert "user@x" not in text and "rejected" not in text
    for exc in (smtplib.SMTPServerDisconnected("Connection unexpectedly closed: timed out"), socket.timeout("timed out"),
                ConnectionRefusedError(61, "refused"), smtplib.SMTPConnectError(421, b"busy")):
        kind, text, retry = classify(exc)
        assert kind == "NETWORK" and "Could not reach the mail server" in text and retry, exc
    assert classify(ssl.SSLError("bad handshake"))[0] == "TLS"
    assert classify(smtplib.SMTPSenderRefused(553, b"no", "from@x"))[0] == "SENDER_REFUSED"
    assert classify(smtplib.SMTPRecipientsRefused({"a@x": (550, b"no")}))[0] == "RECIPIENT_REFUSED"
    assert classify(smtplib.SMTPDataError(451, b"later"))[0] == "SMTP"
    assert email_core.EmailNotConfiguredError("x").kind == "NOT_CONFIGURED"


class BlockedIP:
    """Answers like Brevo when the sending IP is not on the authorised list."""

    def __init__(self, host, port, timeout):
        self.sent = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context):
        pass

    def login(self, username, password):
        raise smtplib.SMTPAuthenticationError(525, b"5.7.1 Unauthorized IP address")

    def send_message(self, message):  # never reached
        self.sent = True
        return {}

    def noop(self):
        return 250, b"ok"


def test_blocked_ip_is_reported_by_send_and_by_the_connection_check(monkeypatch, client, world):
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.test")
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@example.test")
    monkeypatch.setattr(settings, "SMTP_USERNAME", "login@example.test")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", SecretStr("xsmtpsib-not-a-real-key"))
    monkeypatch.setattr(email_core.smtplib, "SMTP", BlockedIP)
    with pytest.raises(email_core.EmailDeliveryError) as raised:
        email_core.send_email("someone@example.test", "S", "B")
    assert raised.value.kind == "AUTH_IP_BLOCKED" and raised.value.__cause__ is None
    assert "xsmtpsib" not in str(raised.value) and "login@example.test" not in str(raised.value)
    # The Admin's connection check answers 200 with the kind, not a 5xx.
    from tests.test_operational_authority import act_as

    act_as(client, world.a.admin)
    got = client.post("/api/automation/smtp/test-connection")
    assert got.status_code == 200
    body = got.json()
    assert body["ok"] is False and body["error_kind"] == "AUTH_IP_BLOCKED" and "xsmtpsib" not in str(body)
