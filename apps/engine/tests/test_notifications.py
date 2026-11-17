import pytest

import notifications


class _FakeSMTP:
    """Records what would be sent instead of opening a connection."""

    instances = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.context = context
        self.started_tls = False
        self.logins = []
        self.messages = []
        _FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def starttls(self, context=None):
        self.started_tls = True

    def login(self, username, password):
        self.logins.append((username, password))

    def send_message(self, message):
        self.messages.append(message)


@pytest.fixture
def smtp(monkeypatch):
    _FakeSMTP.instances = []
    monkeypatch.setattr(notifications.smtplib, "SMTP", _FakeSMTP)
    monkeypatch.setattr(notifications.smtplib, "SMTP_SSL", _FakeSMTP)
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_FROM", "Sleepwalker alerts <alerts@example.com>")
    monkeypatch.setenv("PUBLIC_APP_URL", "https://console.example.com")
    return _FakeSMTP


def _html_part(message):
    return message.get_body(preferencelist=("html",)).get_content()


def _text_part(message):
    return message.get_body(preferencelist=("plain",)).get_content()


def test_alerts_are_skipped_without_smtp_host(monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.setattr(notifications.smtplib, "SMTP", lambda *a, **kw: pytest.fail("no SMTP without SMTP_HOST"))

    assert notifications.smtp_config_problem() is None
    assert notifications.send_email_notification(
        to_email="user@example.com",
        test_name="Homepage CI",
        test_url="https://example.com",
        status="weak",
        explanation="Score fell",
    ) is False


@pytest.mark.parametrize("env,problem", [
    ({"SMTP_HOST": "smtp.example.com"}, "SMTP_FROM is required when SMTP_HOST is set"),
    ({"SMTP_HOST": "smtp.example.com", "SMTP_FROM": "a@example.com", "SMTP_PORT": "abc"}, "SMTP_PORT must be a number"),
    ({"SMTP_HOST": "smtp.example.com", "SMTP_FROM": "a@example.com", "SMTP_PORT": "70000"}, "SMTP_PORT must be between 1 and 65535"),
])
def test_smtp_config_problems_are_reported(monkeypatch, env, problem):
    for name in ("SMTP_HOST", "SMTP_FROM", "SMTP_PORT"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    assert notifications.smtp_config_problem() == problem
    assert notifications.smtp_settings() is None


def test_send_email_notification_uses_starttls_and_warning_style(smtp, monkeypatch):
    monkeypatch.setenv("SMTP_USERNAME", "mailer")
    monkeypatch.setenv("SMTP_PASSWORD", "mailer-password")

    sent = notifications.send_email_notification(
        to_email="user@example.com",
        test_name="Homepage CI",
        test_url="https://example.com",
        status="average",
        explanation="Content Intelligence is Average.",
        test_id="test-1",
    )

    assert sent is True
    [client] = smtp.instances
    assert (client.host, client.port) == ("smtp.example.com", 587)
    assert client.started_tls is True
    assert client.logins == [("mailer", "mailer-password")]
    [message] = client.messages
    assert message["To"] == "user@example.com"
    assert message["From"] == "Sleepwalker alerts <alerts@example.com>"
    assert message["Subject"] == "Sleepwalker alert: Homepage CI (Content Intelligence Average)"
    html_body = _html_part(message)
    assert "background-color: #d97706" in html_body
    assert ">Average<" in html_body
    assert "Content Intelligence is Average." in _text_part(message)


def test_ssl_mode_and_plain_relay_settings(smtp, monkeypatch):
    monkeypatch.setenv("SMTP_SSL", "true")
    monkeypatch.setenv("SMTP_PORT", "465")

    assert notifications.send_email_notification(
        to_email="user@example.com",
        test_name="Homepage CI",
        test_url="https://example.com",
        status="weak",
        explanation="Score fell",
    ) is True
    [client] = smtp.instances
    assert client.port == 465
    assert client.context is not None
    assert client.logins == []

    smtp.instances.clear()
    monkeypatch.setenv("SMTP_SSL", "false")
    monkeypatch.setenv("SMTP_STARTTLS", "false")
    monkeypatch.setenv("SMTP_PORT", "54325")
    assert notifications.send_email_notification(
        to_email="user@example.com",
        test_name="Homepage CI",
        test_url="https://example.com",
        status="weak",
        explanation="Score fell",
    ) is True
    [client] = smtp.instances
    assert client.started_tls is False


def test_alert_escapes_user_and_ai_values_and_links_only_to_the_console(smtp):
    """Test names, URLs and AI explanations cannot inject markup or links."""

    sent = notifications.send_email_notification(
        to_email="user@example.com",
        test_name='<a href="https://phish.example.net">Verify your account</a>',
        test_url='https://example.com/"><script>alert(1)</script>',
        status="weak",
        explanation='<img src=x onerror=alert(1)> Visit <a href="https://phish.example.net">here</a>',
    )

    assert sent is True
    [message] = smtp.instances[0].messages
    html_body = _html_part(message)
    assert "<script" not in html_body
    assert "<img" not in html_body
    assert "&lt;a href=&quot;https://phish.example.net&quot;&gt;" in html_body
    assert "&lt;script&gt;" in html_body
    hrefs = {part.split('"', 1)[0] for part in html_body.split('href="')[1:]}
    assert hrefs == {"https://console.example.com"}


def test_subject_cannot_carry_extra_headers(smtp):
    sent = notifications.send_email_notification(
        to_email="user@example.com",
        test_name="Homepage\r\nBcc: victim@example.com\nX-Injected: 1",
        test_url="https://example.com",
        status="weak",
        explanation="Score fell",
    )

    assert sent is True
    [message] = smtp.instances[0].messages
    assert message["Bcc"] is None
    assert message["X-Injected"] is None
    assert "\n" not in message["Subject"] and "\r" not in message["Subject"]


def test_public_app_url_falls_back_for_non_http_values(monkeypatch):
    monkeypatch.setenv("PUBLIC_APP_URL", "javascript:alert(1)")
    assert notifications.public_app_url() == "http://localhost:3000"
    monkeypatch.delenv("PUBLIC_APP_URL")
    assert notifications.public_app_url() == "http://localhost:3000"
    monkeypatch.setenv("PUBLIC_APP_URL", "https://console.example.com/")
    assert notifications.public_app_url() == "https://console.example.com"


def test_smtp_failure_returns_false(smtp, monkeypatch):
    class _Refusing(_FakeSMTP):
        def send_message(self, message):
            raise notifications.smtplib.SMTPRecipientsRefused({"user@example.com": (550, b"no")})

    monkeypatch.setattr(notifications.smtplib, "SMTP", _Refusing)

    assert notifications.send_email_notification(
        to_email="user@example.com",
        test_name="Homepage CI",
        test_url="https://example.com",
        status="weak",
        explanation="Score fell",
    ) is False
