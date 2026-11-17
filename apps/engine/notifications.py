"""Email alerts for scheduled test results, sent over SMTP.

Alerts are skipped when SMTP_HOST is not set. Every value that comes from a
user or from an AI model is HTML-escaped, and the only links in a message
point at PUBLIC_APP_URL.
"""

from __future__ import annotations

import html
import logging
import os
import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Dict, Optional

logger = logging.getLogger("sleepwalker.notifications")

DEFAULT_PUBLIC_APP_URL = "http://localhost:3000"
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


def public_app_url() -> str:
    """Console URL used for links in alert emails (PUBLIC_APP_URL)."""

    url = _env("PUBLIC_APP_URL", DEFAULT_PUBLIC_APP_URL).rstrip("/")
    if not url.lower().startswith(("http://", "https://")):
        return DEFAULT_PUBLIC_APP_URL
    return url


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


def _status_metadata(status: str) -> Dict[str, str]:
    """Map internal statuses to user-facing labels and severity colors."""
    normalized = (status or "").strip().lower()

    # AI Visibility alerts use the current mention rate as the status, e.g. "40%".
    if normalized.endswith("%"):
        try:
            pct_value = int(normalized.rstrip("%"))
            if pct_value >= 70:
                color = "#16a34a"  # Green
            elif pct_value >= 40:
                color = "#d97706"  # Amber
            else:
                color = "#dc2626"  # Red
        except ValueError:
            color = "#dc2626"
        return {"label": status.strip(), "color": color}

    label_map = {
        "pass": "Pass",
        "fail": "Fail",
        "completed": "Completed",
        "strong": "Strong",
        "good": "Good",
        "average": "Average",
        "weak": "Weak",
        "critical": "Critical",
        "denied": "Denied",
        "site_error": "Site error",
        "drop": "Visibility drop",
    }
    label = label_map.get(normalized, normalized.replace("_", " ").capitalize() or "Unknown")

    if normalized == "average":
        return {"label": label, "color": "#d97706"}
    if normalized in {"fail", "weak", "critical", "denied", "site_error", "drop"}:
        return {"label": label, "color": "#dc2626"}
    return {"label": label, "color": "#16a34a"}


def _one_line(value: Any, limit: int) -> str:
    """Collapse control characters and whitespace so a value fits on one line."""

    text = _CONTROL_CHARACTERS.sub(" ", str(value or ""))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def _alert_subject(test_name: str, test_type_label: str, status_label: str) -> str:
    return _one_line(
        f"Sleepwalker alert: {test_name} ({test_type_label} {status_label})",
        _SUBJECT_MAX_CHARS,
    )


def _alert_html(
    *,
    test_name: str,
    test_url: str,
    test_type_label: str,
    status_label: str,
    status_color: str,
    explanation: str,
    app_url: str,
) -> str:
    """Render the alert. All dynamic values are escaped; only app_url is a link."""

    esc = html.escape
    label_style = "margin: 12px 0 2px 0; font-size: 11px; color: #71717a; text-transform: uppercase;"
    value_style = "margin: 0; font-size: 14px; color: #3f3f46; word-break: break-word;"
    return f"""
<div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 560px; margin: 0 auto; padding: 24px;">
  <p style="margin: 0 0 20px 0; font-size: 16px; font-weight: 600; color: #18181b;">Sleepwalker</p>
  <div style="background-color: {esc(status_color)}; padding: 6px 14px; border-radius: 20px; display: inline-block; margin-bottom: 12px;">
    <span style="font-size: 13px; font-weight: 600; color: #ffffff;">{esc(status_label)}</span>
  </div>
  <h1 style="margin: 0 0 20px 0; font-size: 20px; font-weight: 600; color: #18181b;">{esc(test_name)}</h1>
  <div style="background: #fafafa; border: 1px solid #e5e5e5; border-radius: 8px; padding: 16px; margin-bottom: 20px;">
    <p style="{label_style} margin-top: 0;">Monitored URL</p>
    <p style="{value_style}">{esc(test_url)}</p>
    <p style="{label_style}">Test type</p>
    <p style="{value_style}">{esc(test_type_label)}</p>
    <p style="{label_style}">Event</p>
    <p style="{value_style}">{esc(explanation)}</p>
  </div>
  <a href="{esc(app_url, quote=True)}" style="display: inline-block; background: #18181b; color: #fff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 500;">Open Sleepwalker</a>
  <p style="margin: 24px 0 0 0; color: #a1a1aa; font-size: 12px;">
    Manage notifications in your <a href="{esc(app_url, quote=True)}" style="color: #a1a1aa;">account settings</a>.
  </p>
</div>
"""


def _alert_text(
    *,
    test_name: str,
    test_url: str,
    test_type_label: str,
    status_label: str,
    explanation: str,
    app_url: str,
) -> str:
    return (
        f"{status_label}: {test_name}\n\n"
        f"Monitored URL: {test_url}\n"
        f"Test type: {test_type_label}\n"
        f"Event: {explanation}\n\n"
        f"Open Sleepwalker: {app_url}\n"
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
    """Send one test alert email. Returns True when the SMTP server accepted it."""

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

    meta = _status_metadata(status)
    test_type_label = _TEST_TYPE_LABELS[test_type]
    app_url = public_app_url()
    name = _one_line(test_name, 300) or "Untitled test"
    url = _one_line(test_url, 2048)
    event = str(explanation or "")

    message = EmailMessage()
    message["From"] = settings.sender
    message["To"] = recipient
    message["Subject"] = _alert_subject(name, test_type_label, meta["label"])
    message.set_content(_alert_text(
        test_name=name,
        test_url=url,
        test_type_label=test_type_label,
        status_label=meta["label"],
        explanation=event,
        app_url=app_url,
    ))
    message.add_alternative(
        _alert_html(
            test_name=name,
            test_url=url,
            test_type_label=test_type_label,
            status_label=meta["label"],
            status_color=meta["color"],
            explanation=event,
            app_url=app_url,
        ),
        subtype="html",
    )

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
    """Send notifications for a test result based on user and test preferences.

    The caller decides when to notify (for example, a score that drops below
    the selected alert band). Returns whether the email was sent. Retired test
    types never notify.
    """
    result = {"email_sent": False}

    # Per-test mute check
    if not test.get("notify", True):
        logger.debug("Notifications muted for test %s", test.get("id"))
        return result

    test_type = test.get("test_type")
    if test_type not in _TEST_TYPE_LABELS:
        return result

    if user_profile.get("notify_email", True) and user_profile.get("email"):
        result["email_sent"] = send_email_notification(
            to_email=user_profile["email"],
            test_name=test.get("name", "Unknown test"),
            test_url=test.get("url", ""),
            status=status,
            explanation=explanation,
            test_type=test_type,
            test_id=test.get("id"),
        )

    return result
