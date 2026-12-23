"""Provider keys never reach the log, also not through a traceback or the web server's own log."""

import io
import logging

import pytest

import engine_service
from log_masking import mask_keys_in_logs

KEY = "configured-provider-key-not-real-123"


@pytest.fixture
def logs(monkeypatch):
    """The output of every logger that has a handler of its own."""

    monkeypatch.setenv("XAI_API_KEY", KEY)
    output = {}
    for name in ("", "uvicorn", "uvicorn.access"):
        output[name] = io.StringIO()
        handler = logging.StreamHandler(output[name])
        handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        monkeypatch.setattr(logging.getLogger(name), "handlers", [handler])
        monkeypatch.setattr(logging.getLogger(name), "propagate", False)
    return output


def _provider_call():
    raise RuntimeError(f"401 for https://api.example/v1?key={KEY} Authorization: Bearer sk-proj-AbCdEfGhIjKlMnOp1234")


@pytest.mark.parametrize("name", ["", "uvicorn", "uvicorn.access"])
def test_keys_are_masked_in_messages_and_tracebacks(logs, name):
    mask_keys_in_logs()
    mask_keys_in_logs()  # a second call changes nothing

    logger = logging.getLogger(name)
    logger.warning("called with %s", KEY)
    try:
        _provider_call()
    except RuntimeError:
        logger.exception("A provider call failed")

    text = logs[name].getvalue()
    assert "WARNING called with [redacted]" in text
    assert "ERROR A provider call failed" in text and "Traceback" in text and "RuntimeError: 401 for" in text
    assert "key=[redacted] Authorization: Bearer [redacted]" in text
    assert KEY not in text and "sk-proj" not in text


def test_the_engine_masks_its_log(logs, monkeypatch):
    monkeypatch.delenv("SW_LOG_FILE", raising=False)
    engine_service._configure_logging()
    logging.getLogger("uvicorn.access").error("%s", KEY)
    assert logs["uvicorn.access"].getvalue() == "ERROR [redacted]\n"
