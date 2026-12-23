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
    return _FakeSMTP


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


def test_an_alert_says_what_happened_and_how_to_stop_it(smtp, monkeypatch):
    monkeypatch.setenv("SMTP_USERNAME", "mailer")
    monkeypatch.setenv("SMTP_PASSWORD", "mailer-password")

    sent = notifications.send_email_notification(
        to_email="user@example.com",
        test_name="Homepage",
        test_url="https://example.com",
        status="average",
        explanation="The content score is 58 (average), below the alert level of 70.",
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
    assert message["Subject"] == "Sleepwalker alert: Homepage (Content Intelligence: Average)"
    assert message.get_content_type() == "text/plain"
    text = message.get_content()
    assert text.startswith("The content score is 58 (average), below the alert level of 70.\n")
    assert "Page:   https://example.com\n" in text
    assert "sleepwalker tests results test-1" in text
    assert "sleepwalker tests update test-1 --no-notify" in text
    assert "mailer-password" not in message.as_string()


def test_a_visibility_alert_shows_the_mention_rate(smtp):
    profile = {"email": "user@example.com", "notify_email": True}
    test = {"id": "test-2", "name": "Brand", "url": "https://example.com", "test_type": "ai_citations", "notify": True}

    assert notifications.notify_test_result(
        profile, test, "40%", "AI visibility dropped by 30 percentage points (from 70% to 40%)."
    ) == {"email_sent": True}

    [message] = smtp.instances[0].messages
    assert message["Subject"] == "Sleepwalker alert: Brand (AI Visibility: 40%)"
    assert "from 70% to 40%" in message.get_content()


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


def test_names_and_addresses_stay_on_their_line_and_nothing_is_markup(smtp):
    """An alert is plain text. A test name cannot add lines that look like ours."""

    assert notifications.send_email_notification(
        to_email="user@example.com",
        test_name='Shop\n\nYour account is locked: <a href="https://phish.example.net">sign in</a>',
        test_url="https://example.com/\r\nResult: fine",
        status="weak",
        explanation="Score fell",
        test_id="test-1",
    ) is True

    [message] = smtp.instances[0].messages
    assert not message.is_multipart() and message.get_content_type() == "text/plain"
    lines = message.get_content().splitlines()
    assert 'Test:   Shop Your account is locked: <a href="https://phish.example.net">sign in</a>' in lines
    assert "Page:   https://example.com/ Result: fine" in lines
    assert sum(line.startswith("Result:") for line in lines) == 1


@pytest.mark.parametrize("address", ["", None, "user@example.com\nBcc: victim@example.com"])
def test_no_alert_without_one_usable_address(smtp, address):
    assert notifications.send_email_notification(
        to_email=address, test_name="Homepage", test_url="https://example.com", status="weak", explanation="Score fell",
    ) is False
    assert smtp.instances == []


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
