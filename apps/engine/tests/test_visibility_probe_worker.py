import json
import threading
from urllib.error import HTTPError

import pytest

import visibility_probe_worker
from tests.conftest import TEST_SHARED_SECRETS

WORKER_SECRET = TEST_SHARED_SECRETS["VISIBILITY_WORKER_SECRET"]


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")

    def close(self):
        pass


def test_config_from_env_requires_secret(monkeypatch):
    monkeypatch.delenv("VISIBILITY_WORKER_SECRET", raising=False)

    with pytest.raises(ValueError, match="VISIBILITY_WORKER_SECRET is not set"):
        visibility_probe_worker.config_from_env(["--once"])


@pytest.mark.parametrize("weak", [
    "secret",
    "short-but-not-32-characters",
    "replace-with-a-long-random-secret-value-here",
    "a" * 40,
])
def test_config_from_env_refuses_weak_secrets(monkeypatch, weak):
    monkeypatch.setenv("VISIBILITY_WORKER_SECRET", weak)

    with pytest.raises(ValueError, match="VISIBILITY_WORKER_SECRET"):
        visibility_probe_worker.config_from_env(["--once"])


def test_config_defaults_to_local_engine_and_loop_mode(monkeypatch):
    monkeypatch.setenv("VISIBILITY_WORKER_SECRET", WORKER_SECRET)
    for name in ("ENGINE_INTERNAL_BASE_URL", "VISIBILITY_WORKER_URL", "CONTENT_RUN_WORKER_URL", "VISIBILITY_WORKER_ONCE"):
        monkeypatch.delenv(name, raising=False)

    config = visibility_probe_worker.config_from_env([])

    assert config.once is False
    assert config.worker_url == "http://localhost:8000/v1/internal/visibility/probes/process"
    assert config.content_worker_url == "http://localhost:8000/v1/internal/content-intelligence/runs/process"
    assert (config.timeout_seconds, config.content_timeout_seconds) == (600, 600)

    monkeypatch.setenv("ENGINE_INTERNAL_BASE_URL", "http://engine:8000/")
    config = visibility_probe_worker.config_from_env([])
    assert config.worker_url == "http://engine:8000/v1/internal/visibility/probes/process"
    assert config.content_worker_url == "http://engine:8000/v1/internal/content-intelligence/runs/process"
    assert visibility_probe_worker.DEFAULT_WORKER_URL.startswith("http://localhost:8000/")
    assert visibility_probe_worker.DEFAULT_CONTENT_WORKER_URL.startswith("http://localhost:8000/")


def test_dotenv_file_fills_unset_values_only(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"VISIBILITY_WORKER_SECRET={WORKER_SECRET}\n"
        "ENGINE_INTERNAL_BASE_URL=http://from-dotenv:8000\n"
        "VISIBILITY_WORKER_LIMIT=9\n"
    )
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    monkeypatch.delenv("VISIBILITY_WORKER_SECRET", raising=False)
    monkeypatch.delenv("VISIBILITY_WORKER_LIMIT", raising=False)
    monkeypatch.setenv("ENGINE_INTERNAL_BASE_URL", "http://already-set:8000")

    # Under pytest the worker never reads .env files.
    visibility_probe_worker._load_dotenv_file(str(env_file))
    assert "VISIBILITY_WORKER_SECRET" not in visibility_probe_worker.os.environ

    visibility_probe_worker._load_dotenv_file(str(env_file), skip_under_pytest=False)
    try:
        config = visibility_probe_worker.config_from_env(["--once"])
        assert config.worker_secret == WORKER_SECRET
        assert config.limit == 9
        assert config.worker_url == "http://already-set:8000/v1/internal/visibility/probes/process"
    finally:
        for name in ("VISIBILITY_WORKER_SECRET", "VISIBILITY_WORKER_LIMIT"):
            visibility_probe_worker.os.environ.pop(name, None)

    # A missing file is fine.
    visibility_probe_worker._load_dotenv_file(str(tmp_path / "missing.env"), skip_under_pytest=False)


def test_config_from_env_parses_bounded_values(monkeypatch):
    monkeypatch.setenv("VISIBILITY_WORKER_SECRET", WORKER_SECRET)
    monkeypatch.setenv("VISIBILITY_WORKER_URL", "https://engine.example.test/process")
    monkeypatch.setenv("VISIBILITY_WORKER_ID", "worker-1")
    monkeypatch.setenv("VISIBILITY_WORKER_PLATFORM", "openai")
    monkeypatch.setenv("VISIBILITY_WORKER_LIMIT", "7")
    monkeypatch.setenv("VISIBILITY_WORKER_LEASE_SECONDS", "120")
    monkeypatch.setenv("VISIBILITY_WORKER_MAX_ATTEMPTS", "4")
    monkeypatch.setenv("VISIBILITY_WORKER_INTERVAL_SECONDS", "15")
    monkeypatch.setenv("VISIBILITY_WORKER_TIMEOUT_SECONDS", "30")
    monkeypatch.setenv("CONTENT_RUN_WORKER_URL", "https://engine.example.test/content")
    monkeypatch.setenv("CONTENT_RUN_WORKER_ENABLED", "true")
    monkeypatch.setenv("CONTENT_RUN_WORKER_LIMIT", "3")
    monkeypatch.setenv("CONTENT_RUN_WORKER_LEASE_SECONDS", "600")
    monkeypatch.setenv("CONTENT_RUN_WORKER_TIMEOUT_SECONDS", "300")

    config = visibility_probe_worker.config_from_env(["--once"])

    assert config.worker_url == "https://engine.example.test/process"
    assert config.worker_secret == WORKER_SECRET
    assert config.worker_id == "worker-1"
    assert config.platform == "openai"
    assert config.limit == 7
    assert config.lease_seconds == 120
    assert config.max_attempts == 4
    assert config.interval_seconds == 15
    assert config.timeout_seconds == 30
    assert config.once is True
    assert config.content_worker_url == "https://engine.example.test/content"
    assert config.content_worker_enabled is True
    assert config.content_limit == 3
    assert config.content_lease_seconds == 600
    assert config.content_timeout_seconds == 300

    for invalid in ['0', '51', 'not-an-integer']:
        monkeypatch.setenv('VISIBILITY_WORKER_LIMIT', invalid)
        with pytest.raises(ValueError, match='VISIBILITY_WORKER_LIMIT'):
            visibility_probe_worker.config_from_env(['--once'])
    for boundary in [1, 50]:
        monkeypatch.setenv('VISIBILITY_WORKER_LIMIT', str(boundary))
        assert visibility_probe_worker.config_from_env(['--once']).limit == boundary


def test_each_queue_posts_the_expected_payload(monkeypatch):
    captured = []

    def fake_urlopen(request, timeout):
        captured.append({
            "url": request.full_url,
            "timeout": timeout,
            "headers": dict(request.header_items()),
            "body": json.loads(request.data.decode("utf-8")),
            "method": request.get_method(),
        })
        if request.full_url.endswith("/content"):
            return FakeResponse(
                {
                    "claimed_count": 1,
                    "completed_count": 1,
                    "errored_count": 0,
                    "skipped_count": 0,
                    "completed_run_ids": ["ci-run-1"],
                    "errored_run_ids": [],
                }
            )
        return FakeResponse(
            {
                "claimed_count": 1,
                "completed_count": 1,
                "errored_count": 0,
                "completion_error_count": 0,
                "compatibility_error_count": 0,
                "completed_probe_ids": ["probe-1"],
                "refreshed_run_ids": ["run-1"],
            }
        )

    monkeypatch.setattr(visibility_probe_worker, "urlopen", fake_urlopen)
    config = visibility_probe_worker.VisibilityWorkerConfig(
        worker_url="https://engine.example.test/process",
        worker_secret=WORKER_SECRET,
        worker_id="worker-1",
        platform="perplexity",
        limit=3,
        lease_seconds=90,
        max_attempts=2,
        interval_seconds=10,
        timeout_seconds=20,
        once=True,
        content_worker_url="https://engine.example.test/content",
        content_limit=2,
        content_lease_seconds=600,
        content_timeout_seconds=300,
    )

    visibility = visibility_probe_worker.run_visibility_worker_batch(config)
    content = visibility_probe_worker.run_content_worker_batch(config)

    assert captured == [
        {
            "url": "https://engine.example.test/process",
            "timeout": 20,
            "headers": {
                "Content-type": "application/json",
                "X-visibility-worker-secret": WORKER_SECRET,
            },
            "body": {
                "worker_id": "worker-1",
                "limit": 3,
                "lease_seconds": 90,
                "max_attempts": 2,
                "platform": "perplexity",
            },
            "method": "POST",
        },
        {
            "url": "https://engine.example.test/content",
            "timeout": 300,
            "headers": {
                "Content-type": "application/json",
                "X-visibility-worker-secret": WORKER_SECRET,
            },
            "body": {
                "worker_id": "worker-1",
                "limit": 2,
                "lease_seconds": 600,
            },
            "method": "POST",
        },
    ]
    assert visibility["completed_probe_ids"] == ["probe-1"]
    assert visibility["refreshed_run_ids"] == ["run-1"]
    assert content["completed_run_ids"] == ["ci-run-1"]


@pytest.mark.parametrize("enabled", ["true", "false"])
@pytest.mark.parametrize("failing", [None, "process", "content"])
def test_one_round_works_on_both_queues_even_when_one_fails(monkeypatch, caplog, failing, enabled):
    asked = []

    def fake_urlopen(request, timeout):
        queue = request.full_url.rsplit("/", 1)[1]
        asked.append(queue)
        if queue == failing:
            raise TimeoutError("timed out")
        return FakeResponse({"claimed_count": 1})

    monkeypatch.setattr(visibility_probe_worker, "urlopen", fake_urlopen)
    monkeypatch.setenv("VISIBILITY_WORKER_SECRET", WORKER_SECRET)
    monkeypatch.setenv("VISIBILITY_WORKER_URL", "http://engine.test/process")
    monkeypatch.setenv("CONTENT_RUN_WORKER_URL", "http://engine.test/content")
    monkeypatch.setenv("CONTENT_RUN_WORKER_ENABLED", enabled)

    expected = ["process", "content"] if enabled == "true" else ["process"]
    assert visibility_probe_worker.main(["--once"]) == (1 if failing in expected else 0)
    assert asked == expected
    assert caplog.text.count("worker batch failed: worker endpoint request failed: timed out") == (failing in expected)


def test_a_slow_queue_does_not_hold_up_the_other_one(monkeypatch):
    content_rounds = threading.Event()
    rounds = []

    def fake_urlopen(request, timeout):
        if request.full_url.endswith("/content"):
            rounds.append(1)
            if len(rounds) == 3:
                content_rounds.set()
            return FakeResponse({"claimed_count": 1})
        # This batch takes longer than three rounds of the other queue.
        assert content_rounds.wait(10)
        raise SystemExit

    monkeypatch.setattr(visibility_probe_worker, "urlopen", fake_urlopen)
    monkeypatch.setattr(visibility_probe_worker.time, "sleep", lambda seconds: content_rounds.wait(0.01))
    monkeypatch.setenv("VISIBILITY_WORKER_SECRET", WORKER_SECRET)
    monkeypatch.setenv("VISIBILITY_WORKER_URL", "http://engine.test/process")
    monkeypatch.setenv("CONTENT_RUN_WORKER_URL", "http://engine.test/content")

    with pytest.raises(SystemExit):
        visibility_probe_worker.main([])


def test_an_http_error_names_the_status_and_the_answer(monkeypatch):
    def fake_urlopen(request, timeout):
        raise HTTPError(
            url=request.full_url,
            code=401,
            msg="Unauthorized",
            hdrs={},
            fp=FakeResponse({"detail": "Invalid visibility worker secret"}),
        )

    monkeypatch.setattr(visibility_probe_worker, "urlopen", fake_urlopen)
    config = visibility_probe_worker.VisibilityWorkerConfig(
        worker_url="https://engine.example.test/process",
        worker_secret=WORKER_SECRET,
        worker_id="worker-1",
        platform=None,
        limit=1,
        lease_seconds=300,
        max_attempts=3,
        interval_seconds=10,
        timeout_seconds=20,
        once=True,
    )

    with pytest.raises(RuntimeError, match="worker endpoint failed with HTTP 401"):
        visibility_probe_worker.run_visibility_worker_batch(config)


@pytest.mark.parametrize("value", ["", "   ", "verbose", "debug", "WARNING"])
def test_worker_starts_with_an_empty_or_unknown_log_level(monkeypatch, value):
    # Docker Compose passes LOG_LEVEL as an empty string when it is not set.
    import logging

    monkeypatch.setenv("LOG_LEVEL", value)
    root = logging.getLogger()
    saved = (root.level, list(root.handlers))
    try:
        for handler in list(root.handlers):
            root.removeHandler(handler)
        visibility_probe_worker._configure_logging()
        expected = {"debug": logging.DEBUG, "WARNING": logging.WARNING}.get(value, logging.INFO)
        assert root.level == expected
    finally:
        for handler in list(root.handlers):
            root.removeHandler(handler)
        root.setLevel(saved[0])
        for handler in saved[1]:
            root.addHandler(handler)
