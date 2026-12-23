"""Email alerts for scheduled test results, sent over SMTP.

Alerts are skipped when SMTP_HOST is not set. They are plain text and only say
what happened, in numbers: text from web pages or AI models never goes into an
email. The only address in it is the one of the saved test, as plain text.
"""

from __future__ import annotations

import logging
import os
import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Dict, Optional

logger = logging.getLogger("sleepwalker.notifications")

DEFAULT_SMTP_PORT = 587
SMTP_TIMEOUT_SECONDS = 10
_SUBJECT_MAX_CHARS = 200
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]+")

_TEST_TYPE_LABELS = {
    "content_intelligence": "Content Intelligence",
    "ai_citations": "AI Visibility",
}


@dataclass(frozen=True)
class SmtpSettings:
    host: str
    port: int
    username: str
    password: str
    sender: str
    starttls: bool
    use_ssl: bool


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def smtp_config_problem() -> Optional[str]:
    """Explain why the SMTP settings cannot work, or return None.

    Unset SMTP_HOST is fine: email alerts are simply off.
    """

    if not _env("SMTP_HOST"):
        return None
    port_raw = _env("SMTP_PORT")
    if port_raw:
        try:
            port = int(port_raw)
        except ValueError:
            return "SMTP_PORT must be a number"
        if not 0 < port < 65536:
            return "SMTP_PORT must be between 1 and 65535"
    sender = _env("SMTP_FROM")
    if not sender:
        return "SMTP_FROM is required when SMTP_HOST is set"
    if _CONTROL_CHARACTERS.search(sender):
        return "SMTP_FROM must be a single line"
    return None


def smtp_settings() -> Optional[SmtpSettings]:
    """Current SMTP settings, or None when email alerts are off or misconfigured."""

    if not _env("SMTP_HOST") or smtp_config_problem():
        return None
    port_raw = _env("SMTP_PORT")
    return SmtpSettings(
        host=_env("SMTP_HOST"),
        port=int(port_raw) if port_raw else DEFAULT_SMTP_PORT,
        username=_env("SMTP_USERNAME"),
        password=os.environ.get("SMTP_PASSWORD") or "",
        sender=_env("SMTP_FROM"),
        starttls=_env_bool("SMTP_STARTTLS", True),
        use_ssl=_env_bool("SMTP_SSL", False),
    )


def _status_label(status: str) -> str:
    """A run status in words. AI Visibility alerts use the mention rate, such as "40%"."""

    text = " ".join((status or "").replace("_", " ").split())
    return text[:1].upper() + text[1:] if text else "Unknown"


def _one_line(value: Any, limit: int) -> str:
    """Collapse control characters and whitespace so a value fits on one line."""

    text = _CONTROL_CHARACTERS.sub(" ", str(value or ""))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def _alert_text(*, name: str, url: str, type_label: str, status_label: str, event: str, test_id: str) -> str:
    return (
        f"{event}\n"
        "\n"
        f"Test:   {name}\n"
        f"Page:   {url}\n"
        f"Type:   {type_label}\n"
        f"Result: {status_label}\n"
        f"ID:     {test_id}\n"
        "\n"
        "To see the details, ask your MCP client for the latest results of this test,\n"
        f"or run: sleepwalker tests results {test_id}\n"
        "\n"
        "You get this email because the test runs on a schedule with alerts on.\n"
        f"To stop them, run: sleepwalker tests update {test_id} --no-notify\n"
    )


def _deliver(settings: SmtpSettings, message: EmailMessage) -> None:
    context = ssl.create_default_context()
    if settings.use_ssl:
        with smtplib.SMTP_SSL(
            settings.host,
            settings.port,
            timeout=SMTP_TIMEOUT_SECONDS,
            context=context,
        ) as client:
            if settings.username:
                client.login(settings.username, settings.password)
            client.send_message(message)
        return

    with smtplib.SMTP(settings.host, settings.port, timeout=SMTP_TIMEOUT_SECONDS) as client:
        if settings.starttls:
            client.starttls(context=context)
        if settings.username:
            client.login(settings.username, settings.password)
        client.send_message(message)


def send_email_notification(
    to_email: str,
    test_name: str,
    test_url: str,
    status: str,
    explanation: str,
    test_type: str = "content_intelligence",
    test_id: Optional[str] = None,
) -> bool:
    """Send one test alert email. Returns True when the SMTP server accepted it.

    ``explanation`` is written by Sleepwalker itself, never by an AI model.
    """

    if test_type not in _TEST_TYPE_LABELS:
        return False
    settings = smtp_settings()
    if settings is None:
        logger.info("SMTP is not configured; skipping email alert for test %s", test_id)
        return False
    recipient = (to_email or "").strip()
    if not recipient or _CONTROL_CHARACTERS.search(recipient):
        logger.warning("No usable recipient address; skipping email alert for test %s", test_id)
        return False

    name = _one_line(test_name, 200) or "Untitled test"
    type_label = _TEST_TYPE_LABELS[test_type]
    status_label = _status_label(status)
    message = EmailMessage()
    message["From"] = settings.sender
    message["To"] = recipient
    message["Subject"] = _one_line(
        f"Sleepwalker alert: {name} ({type_label}: {status_label})", _SUBJECT_MAX_CHARS
    )
    message.set_content(_alert_text(
        name=name,
        url=_one_line(test_url, 2048),
        type_label=type_label,
        status_label=status_label,
        event=_one_line(explanation, 500),
        test_id=str(test_id or ""),
    ))

    try:
        _deliver(settings, message)
    except (smtplib.SMTPException, OSError, ValueError) as exc:
        logger.error("Email alert for test %s failed: %s", test_id, exc)
        return False
    logger.info("Email alert sent for test %s", test_id)
    return True


def notify_test_result(
    user_profile: Dict[str, Any],
    test: Dict[str, Any],
    status: str,
    explanation: str,
) -> Dict[str, bool]:
    """Send the alert of a test result, unless the test or the account has alerts off.

    The caller decides when to notify (for example, a score below the test's
    threshold). Returns whether the email was sent.
    """

    result = {"email_sent": False}
    if not test.get("notify", True):
        logger.debug("Alerts are off for test %s", test.get("id"))
        return result
    if test.get("test_type") not in _TEST_TYPE_LABELS:
        return result

    if user_profile.get("notify_email", True) and user_profile.get("email"):
        result["email_sent"] = send_email_notification(
            to_email=user_profile["email"],
            test_name=test.get("name", ""),
            test_url=test.get("url", ""),
            status=status,
            explanation=explanation,
            test_type=test["test_type"],
            test_id=test.get("id"),
        )
    return result
