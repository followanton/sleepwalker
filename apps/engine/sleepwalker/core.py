"""Static page extraction entry point.

process_url fetches one public page with a plain HTTP(S) request (no
browser), extracts SEO and content signals from the HTML and, when given a
run directory, writes the result files there.
"""

import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional, TextIO
from urllib.parse import urlsplit

from .helpers import MAX_RUN_FILE_BYTES
from .runner.run_url import run_url as _run_url
from .url_safety import UnsafeURL, validate_public_http_url
from .version import get_engine_version

SUPPORTED_EXTRACTION_MODES = ("ssr_only",)

_SAFE_SEGMENT_RE = re.compile(r"[^A-Za-z0-9._-]+")


def default_referer() -> Optional[str]:
    """Referer for page fetches from SLEEPWALKER_REFERER. Unset sends no Referer."""
    value = (os.environ.get("SLEEPWALKER_REFERER") or "").strip()
    return value or None


def _safe_path_segment(value: str, fallback: str) -> str:
    """One directory name made only of letters, digits, dot, dash and underscore."""
    cleaned = _SAFE_SEGMENT_RE.sub("_", str(value or "")).strip("._")[:128]
    return cleaned or fallback


def create_proper_run_dir(
    base_url: str, run_dir: Optional[str], test_id: Optional[str] = None
) -> Optional[str]:
    """Create run_dir/default/<host>/<timestamp>[_<test_id>] and return it."""
    if not run_dir:
        return None

    try:
        domain = urlsplit(base_url).netloc.split(":")[0]
    except Exception:
        domain = ""
    folder_domain = _safe_path_segment(domain, "unknown")

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    safe_test_id = _safe_path_segment(test_id, "") if test_id else ""
    dir_name = f"{timestamp}_{safe_test_id}" if safe_test_id else timestamp

    full_run_dir = os.path.join(run_dir, "default", folder_domain, dir_name)
    os.makedirs(full_run_dir, exist_ok=True)
    return full_run_dir


def _resolve_run_dir(
    base_url: str, run_dir: Optional[str], test_id: Optional[str]
) -> Optional[str]:
    if not run_dir:
        return None
    # A caller may pass a directory that already has the
    # .../default/<host>/<timestamp[_test_id]> layout; use it as is.
    path_parts = run_dir.split(os.sep)
    if (
        len(path_parts) >= 3
        and path_parts[-3] == "default"
        and len(path_parts[-1]) >= 15
        and "_" in path_parts[-1]
    ):
        return run_dir
    return create_proper_run_dir(base_url, run_dir, test_id)


class _RunFileTooLarge(Exception):
    pass


class _LimitedWriter:
    """Passes text on to a file until the file would get too large."""

    def __init__(self, file: TextIO, max_bytes: int):
        self._file = file
        self._room = max_bytes

    def write(self, text: str) -> None:
        self._room -= len(text) if text.isascii() else len(text.encode("utf-8", "replace"))
        if self._room < 0:
            raise _RunFileTooLarge
        self._file.write(text)


def _write_json_file(path: str, data: Any) -> None:
    """Write data as JSON, or a short note when the file would be too large."""

    def open_file() -> TextIO:
        return open(path, "w", encoding="utf-8", errors="replace")

    try:
        with open_file() as f:
            writer = _LimitedWriter(f, MAX_RUN_FILE_BYTES)
            json.dump(data, writer, indent=2, ensure_ascii=False, default=str)
    except (_RunFileTooLarge, RecursionError):
        note = f"Not saved: larger than {MAX_RUN_FILE_BYTES} bytes or nested too deep."
        with open_file() as f:
            json.dump({"omitted": note}, f, indent=2)


def save_structured_results(result: Dict[str, Any], run_dir: str) -> None:
    """Save results in the legacy file layout using the structure model."""
    from .structure_model import LegacyStructureModel, StructureConverter

    legacy_result = StructureConverter.convert_current_to_legacy(result)
    legacy_combined = LegacyStructureModel.create_combined_output([legacy_result])

    _write_json_file(os.path.join(run_dir, "combined_results.json"), legacy_combined)

    if "ssr" in legacy_result:
        ssr_only_result = {
            "requested_url": legacy_result["requested_url"],
            "redirects": legacy_result.get("redirects", {}),
            "run_data": legacy_result.get("run_data", {}),
            "ssr": legacy_result["ssr"],
        }
        _write_json_file(
            os.path.join(run_dir, "results_ssr.json"), {"ssr_results": [ssr_only_result]}
        )

    if "headers" in legacy_result:
        headers_only_result = {
            "requested_url": legacy_result["requested_url"],
            "headers": legacy_result["headers"],
        }
        _write_json_file(
            os.path.join(run_dir, "results_headers.json"),
            {"headers_results": [headers_only_result]},
        )

    summary = result.get("summary", {})
    facts_entry = {
        "url": result.get("requested_url", ""),
        "timestamp": summary.get("generated_at_iso", ""),
        "has_ssr": summary.get("has_ssr", False),
        "has_csr": summary.get("has_csr", False),
        "errors": summary.get("errors", 0),
        "warns": summary.get("warns", 0),
    }
    with open(os.path.join(run_dir, "facts.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps(facts_entry, ensure_ascii=False) + "\n")

    expectations_entry = {
        "url": result.get("requested_url", ""),
        "timestamp": summary.get("generated_at_iso", ""),
        "expectation_results": result.get("expectation_results", []),
        "total_violations": len(result.get("expectation_results", [])),
    }
    with open(os.path.join(run_dir, "expectations.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps(expectations_entry, ensure_ascii=False) + "\n")


def create_run_metadata(
    base_url: str, start_time: float, end_time: float, extraction_mode: str
) -> Dict[str, Any]:
    """Create the run_metadata.json content for one extraction."""
    return {
        "run_id": str(uuid.uuid4()),
        "started_at": int(start_time),
        "ended_at": int(end_time),
        "url": base_url,
        "extraction_mode": extraction_mode,
        "engine_version": get_engine_version(),
    }


def _validate_url(url: str) -> str:
    """Validate and normalize URL input."""
    try:
        return validate_public_http_url(url)
    except UnsafeURL as e:
        raise ValueError(f"Unsafe or unsupported URL: {e}") from e


def process_url(
    base_url: str,
    rules: Optional[Dict[str, Any]] = None,
    debug_html_flag: bool = False,
    extraction_mode: str = "ssr_only",
    ssr_profile: str = "viewsource",
    referer: Optional[str] = None,
    run_dir: Optional[str] = None,
    test_id: Optional[str] = None,
    allow_browser: bool = False,
    resource_policy: str = "full",
    csr_timeout_ms: int = 40000,
    csr_wait_ms: int = 800,
    handshake: bool = True,
) -> Dict[str, Any]:
    """Fetch one public page statically and extract its signals.

    extraction_mode must be "ssr_only": the page is fetched with one plain
    HTTP(S) request and parsed as served. There is no browser rendering, so
    allow_browser=True is rejected. resource_policy, csr_timeout_ms,
    csr_wait_ms and handshake are accepted for compatibility and ignored.

    referer defaults to SLEEPWALKER_REFERER (no Referer header when unset).
    With run_dir, the result files are written below it; debug_html_flag
    also saves the fetched HTML there.
    """
    base_url = _validate_url(base_url)
    if extraction_mode not in SUPPORTED_EXTRACTION_MODES:
        raise ValueError(
            f"Invalid extraction_mode: {extraction_mode}. "
            f"Must be one of: {list(SUPPORTED_EXTRACTION_MODES)}"
        )
    if allow_browser:
        raise ValueError("Browser rendering is not supported; pages are fetched statically")
    if referer is None:
        referer = default_referer()

    start_time = time.time()
    full_run_dir = _resolve_run_dir(base_url, run_dir, test_id)

    result = _run_url(
        base_url,
        rules or {},
        debug_html_flag,
        ssr_profile=ssr_profile,
        referer=referer,
        run_dir=full_run_dir,
    )

    if full_run_dir:
        try:
            try:
                save_structured_results(result, full_run_dir)
            except Exception:
                # Continue even if writing the result files fails
                pass
            metadata = create_run_metadata(
                base_url, start_time, time.time(), extraction_mode
            )
            with open(
                os.path.join(full_run_dir, "run_metadata.json"), "w", encoding="utf-8"
            ) as f:
                json.dump(metadata, f, indent=2, ensure_ascii=False)
            result["run_dir"] = full_run_dir
            result["artifacts_saved"] = True
        except Exception as e:
            result["artifacts_error"] = str(e)
            result["artifacts_saved"] = False

    result["extraction_mode"] = extraction_mode
    result["extraction_time_seconds"] = f"{time.time() - start_time:.2f}s"
    return result
