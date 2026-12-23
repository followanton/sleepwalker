#!/usr/bin/env python3
"""Run bounded AI Visibility and Content Intelligence worker batches.

This runner calls the engine's internal worker endpoints instead of importing
engine internals, so it holds no database or provider credentials. By default
it runs in a loop; set VISIBILITY_WORKER_ONCE=true (or pass --once) to process
one batch and exit, for example from cron.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, NoReturn, Optional
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from secret_policy import WeakSecretError, require_strong_secret


DEFAULT_ENGINE_INTERNAL_BASE_URL = "http://localhost:8000"
VISIBILITY_WORKER_PATH = "/v1/internal/visibility/probes/process"
CONTENT_WORKER_PATH = "/v1/internal/content-intelligence/runs/process"
DEFAULT_WORKER_URL = DEFAULT_ENGINE_INTERNAL_BASE_URL + VISIBILITY_WORKER_PATH
DEFAULT_CONTENT_WORKER_URL = DEFAULT_ENGINE_INTERNAL_BASE_URL + CONTENT_WORKER_PATH
DEFAULT_INTERVAL_SECONDS = 30
DEFAULT_TIMEOUT_SECONDS = 600

logger = logging.getLogger("sleepwalker-visibility-worker")


@dataclass(frozen=True)
class VisibilityWorkerConfig:
    worker_url: str
    worker_secret: str
    worker_id: str
    platform: Optional[str]
    limit: int
    lease_seconds: int
    max_attempts: int
    interval_seconds: int
    timeout_seconds: int
    once: bool
    content_worker_url: str = DEFAULT_CONTENT_WORKER_URL
    content_worker_enabled: bool = True
    content_limit: int = 2
    content_lease_seconds: int = 900
    content_timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS


class WorkerHTTPStatusError(RuntimeError):
    def __init__(self, code: int, body: str):
        self.code = code
        self.body = body
        super().__init__(f"worker endpoint failed with HTTP {code}: {body}")


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _bool_env(name: str, default: bool = False) -> bool:
    value = _env(name)
    if not value:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def _int_env(name: str, default: int, *, minimum: int, maximum: int) -> int:
    raw = _env(name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if value < minimum or value > maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def engine_internal_base_url() -> str:
    """Base URL of the engine as the worker reaches it (ENGINE_INTERNAL_BASE_URL)."""

    return _env("ENGINE_INTERNAL_BASE_URL", DEFAULT_ENGINE_INTERNAL_BASE_URL).rstrip("/")


def config_from_env(argv: Optional[list[str]] = None) -> VisibilityWorkerConfig:
    args = argv if argv is not None else sys.argv[1:]
    try:
        worker_secret = require_strong_secret("VISIBILITY_WORKER_SECRET")
    except WeakSecretError as exc:
        raise ValueError(str(exc)) from exc

    base_url = engine_internal_base_url()
    worker_id = _env("VISIBILITY_WORKER_ID")
    if not worker_id:
        worker_id = f"visibility-worker-{socket.gethostname()}-{os.getpid()}"

    once = _bool_env("VISIBILITY_WORKER_ONCE", False) or "--once" in args
    return VisibilityWorkerConfig(
        worker_url=_env("VISIBILITY_WORKER_URL", base_url + VISIBILITY_WORKER_PATH),
        worker_secret=worker_secret,
        worker_id=worker_id,
        platform=_env("VISIBILITY_WORKER_PLATFORM") or None,
        limit=_int_env("VISIBILITY_WORKER_LIMIT", 5, minimum=1, maximum=50),
        lease_seconds=_int_env("VISIBILITY_WORKER_LEASE_SECONDS", 300, minimum=30, maximum=1800),
        max_attempts=_int_env("VISIBILITY_WORKER_MAX_ATTEMPTS", 3, minimum=1, maximum=10),
        interval_seconds=_int_env(
            "VISIBILITY_WORKER_INTERVAL_SECONDS",
            DEFAULT_INTERVAL_SECONDS,
            minimum=1,
            maximum=3600,
        ),
        timeout_seconds=_int_env(
            "VISIBILITY_WORKER_TIMEOUT_SECONDS",
            DEFAULT_TIMEOUT_SECONDS,
            minimum=5,
            maximum=900,
        ),
        once=once,
        content_worker_url=_env("CONTENT_RUN_WORKER_URL", base_url + CONTENT_WORKER_PATH),
        content_worker_enabled=_bool_env("CONTENT_RUN_WORKER_ENABLED", True),
        content_limit=_int_env("CONTENT_RUN_WORKER_LIMIT", 2, minimum=1, maximum=20),
        content_lease_seconds=_int_env(
            "CONTENT_RUN_WORKER_LEASE_SECONDS",
            900,
            minimum=60,
            maximum=3600,
        ),
        content_timeout_seconds=_int_env(
            "CONTENT_RUN_WORKER_TIMEOUT_SECONDS",
            DEFAULT_TIMEOUT_SECONDS,
            minimum=5,
            maximum=900,
        ),
    )


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


# Requests carry the worker secret: they never go through a proxy from the
# environment, and a redirect is an error.
urlopen = build_opener(ProxyHandler({}), _NoRedirects).open


def _post_worker_payload(
    *,
    url: str,
    payload: dict[str, Any],
    worker_secret: str,
    timeout_seconds: int,
) -> dict[str, Any]:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-visibility-worker-secret": worker_secret,
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            body = response.read().decode("utf-8")
            parsed = json.loads(body)
            if not isinstance(parsed, dict):
                raise RuntimeError("worker endpoint returned a non-object JSON payload")
            return parsed
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise WorkerHTTPStatusError(exc.code, body) from exc
    except (TimeoutError, URLError) as exc:
        raise RuntimeError(f"worker endpoint request failed: {exc}") from exc
    except ValueError as exc:
        raise RuntimeError("worker endpoint returned invalid JSON") from exc


def run_visibility_worker_batch(config: VisibilityWorkerConfig) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "worker_id": config.worker_id,
        "limit": config.limit,
        "lease_seconds": config.lease_seconds,
        "max_attempts": config.max_attempts,
    }
    if config.platform:
        payload["platform"] = config.platform

    return _post_worker_payload(
        url=config.worker_url,
        payload=payload,
        worker_secret=config.worker_secret,
        timeout_seconds=config.timeout_seconds,
    )


def run_content_worker_batch(config: VisibilityWorkerConfig) -> dict[str, Any]:
    payload = {
        "worker_id": config.worker_id,
        "limit": config.content_limit,
        "lease_seconds": config.content_lease_seconds,
    }
    try:
        return _post_worker_payload(
            url=config.content_worker_url,
            payload=payload,
            worker_secret=config.worker_secret,
            timeout_seconds=config.content_timeout_seconds,
        )
    except WorkerHTTPStatusError as exc:
        if exc.code in {403, 404}:
            return {"skipped": True, "reason": f"http_{exc.code}", "detail": exc.body}
        raise


def _load_dotenv_file(env_path: Optional[str] = None, *, skip_under_pytest: bool = True) -> None:
    """Load apps/engine/.env the way the engine does.

    Only when the file exists, never overriding variables that are already
    set, and never during tests.
    """

    if skip_under_pytest and "pytest" in sys.modules:
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    path = env_path or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if os.path.isfile(path):
        load_dotenv(path, override=False)


def _configure_logging() -> None:
    # Compose passes LOG_LEVEL as an empty string when it is not set, so an
    # empty or unknown value falls back to INFO instead of stopping the worker.
    level = logging.getLevelName((os.environ.get("LOG_LEVEL") or "INFO").strip().upper())
    if not isinstance(level, int):
        level = logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _log_visibility_batch(summary: dict[str, Any]) -> None:
    logger.info(
        "worker batch claimed=%s completed=%s errored=%s refreshed_runs=%s",
        summary.get("claimed_count"),
        summary.get("completed_count"),
        summary.get("errored_count"),
        len(summary.get("refreshed_run_ids") or []),
    )


def _log_content_batch(summary: dict[str, Any]) -> None:
    if summary.get("skipped"):
        logger.info("content run worker skipped reason=%s", summary.get("reason"))
        return
    logger.info(
        "content run worker claimed=%s completed=%s errored=%s skipped=%s",
        summary.get("claimed_count"),
        summary.get("completed_count"),
        summary.get("errored_count"),
        summary.get("skipped_count"),
    )


# How to process one batch of a queue, and how to log it.
Queue = tuple[Callable[[VisibilityWorkerConfig], dict[str, Any]], Callable[[dict[str, Any]], None]]


def _run_batch(config: VisibilityWorkerConfig, queue: Queue) -> bool:
    """Process one batch. Returns whether that worked."""

    run, log = queue
    try:
        log(run(config))
    except Exception as exc:
        logger.exception("worker batch failed: %s", exc)
        return False
    return True


def _work(config: VisibilityWorkerConfig, queue: Queue) -> NoReturn:
    while True:
        _run_batch(config, queue)
        time.sleep(config.interval_seconds)


def main(argv: Optional[list[str]] = None) -> int:
    _load_dotenv_file()
    _configure_logging()
    try:
        config = config_from_env(argv)
    except ValueError as exc:
        logger.error("%s", exc)
        return 2

    logger.info(
        "visibility worker starting mode=%s url=%s content_url=%s worker_id=%s limit=%s content_limit=%s platform=%s",
        "once" if config.once else "loop",
        config.worker_url,
        config.content_worker_url if config.content_worker_enabled else "disabled",
        config.worker_id,
        config.limit,
        config.content_limit if config.content_worker_enabled else 0,
        config.platform or "any",
    )

    visibility: Queue = (run_visibility_worker_batch, _log_visibility_batch)
    content: Queue = (run_content_worker_batch, _log_content_batch)
    if config.once:
        queues = [visibility, content] if config.content_worker_enabled else [visibility]
        return 0 if all([_run_batch(config, queue) for queue in queues]) else 1

    # Each queue has its own thread, so slow work in one does not hold up the other.
    if config.content_worker_enabled:
        threading.Thread(target=_work, args=(config, content), daemon=True).start()
    _work(config, visibility)


if __name__ == "__main__":
    raise SystemExit(main())
