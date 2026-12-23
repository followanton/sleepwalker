"""
Saved tests  (saved_tests.py)

A saved test is a check Sleepwalker keeps. It runs on request and, with a schedule,
every day or every week. The API, the MCP server and the CLI create and change saved
tests with the same fields. This module checks those fields and translates between
them and the columns of the ``tests`` table.

Nothing here reads the database or the network. The caller checks that the URL is a
public address and stores the result.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Optional

from sleepwalker.ac_query import _parse_platforms
from sleepwalker.actions import (
    DEFAULT_ACTION_LIMITS,
    VISIBILITY_PLATFORM_ALIASES,
    VISIBILITY_PLATFORMS,
    sanitize_models_map,
)

AI_VISIBILITY = "ai_citations"
CONTENT_INTELLIGENCE = "content_intelligence"
TEST_TYPES = (AI_VISIBILITY, CONTENT_INTELLIGENCE)
SCHEDULES = ("daily", "weekly")

MAX_NAME_CHARS = 200
MAX_TAGS = 20
MAX_TAG_CHARS = 40

# An alert goes out when a scheduled run loses this many percentage points of
# mentions (AI Visibility) or its score falls below this value (Content
# Intelligence).
DEFAULT_ALERT_THRESHOLDS = {AI_VISIBILITY: 20, CONTENT_INTELLIGENCE: 55}

_VISIBILITY_ONLY = ("brand_name", "prompts", "platforms", "models", "competitors")
_LANGUAGE = re.compile(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,2}")
_COUNTRY = re.compile(r"[A-Za-z]{2}")
_SPACES = re.compile(r"\s+")

LIST_COLUMNS = (
    "id,name,url,test_type,schedule,status,last_run,brand_name,prompts,ai_platforms,"
    "ai_models,competitors,tags,language,country,alert_threshold,notify,created_at,updated_at"
)


class InvalidSavedTest(ValueError):
    """A field has a value Sleepwalker does not accept. The message is for the caller."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


def _text(field: str, value: Any, *, limit: int = MAX_NAME_CHARS) -> str:
    text = _SPACES.sub(" ", str(value if value is not None else "")).strip()
    if not text:
        raise InvalidSavedTest(field, f"{field} is required")
    if len(text) > limit:
        raise InvalidSavedTest(field, f"{field} can be at most {limit} characters long")
    return text


def _texts(field: str, values: Optional[Iterable[Any]], *, limit: int, count: int) -> list[str]:
    texts: list[str] = []
    for value in values or ():
        if str(value or "").strip():
            text = _text(field, value, limit=limit)
            if text not in texts:
                texts.append(text)
    if len(texts) > count:
        raise InvalidSavedTest(field, f"{field} can have at most {count} entries")
    return texts


def _platform(value: Any) -> str:
    name = _SPACES.sub(" ", str(value or "").replace("_", " ").replace("-", " ")).strip().lower()
    platform = VISIBILITY_PLATFORM_ALIASES.get(name, name)
    if platform not in VISIBILITY_PLATFORMS:
        raise InvalidSavedTest(
            "platforms", f"platforms can be: {', '.join(sorted(VISIBILITY_PLATFORMS))}"
        )
    return platform


def _platforms(values: Optional[Iterable[Any]]) -> list[str]:
    return list(dict.fromkeys(_platform(value) for value in values or () if str(value or "").strip()))


def _models(values: Optional[Mapping[Any, Any]]) -> dict[str, str]:
    models: dict[str, str] = {}
    for raw_platform, raw_model in (values or {}).items():
        platform, model = _platform(raw_platform), str(raw_model or "").strip().lower()
        if not model:
            continue
        if platform in models or not sanitize_models_map({platform: model}):
            raise InvalidSavedTest(
                "models",
                f"models has no usable entry for {platform}. The model catalog lists the ids: "
                "GET /v1/visibility/models",
            )
        models[platform] = model
    return models


def _schedule(value: Any) -> Optional[str]:
    schedule = str(value or "off").strip().lower()
    if schedule == "off":
        return None
    if schedule not in SCHEDULES:
        raise InvalidSavedTest("schedule", "schedule can be daily, weekly or off")
    return schedule


def _threshold(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
        raise InvalidSavedTest("alert_threshold", "alert_threshold can be from 1 to 100, or 0 for no alert")
    return value or None


def _market(field: str, value: Any, pattern: re.Pattern[str], example: str) -> str:
    text = str(value or "").strip()
    if not pattern.fullmatch(text):
        raise InvalidSavedTest(field, f"{field} must be a code such as {example}")
    return text


def _columns(test_type: str, fields: Mapping[str, Any]) -> dict[str, Any]:
    """The columns for the fields that are present, each one checked by itself."""

    if test_type != AI_VISIBILITY:
        for field in _VISIBILITY_ONLY:
            if fields.get(field):
                raise InvalidSavedTest(field, f"{field} only applies to tests of type {AI_VISIBILITY}")

    limits = DEFAULT_ACTION_LIMITS
    columns: dict[str, Any] = {}
    if "name" in fields:
        columns["name"] = _text("name", fields["name"])
    if "url" in fields:
        columns["url"] = _text("url", fields["url"], limit=2048)
    if "schedule" in fields:
        columns["schedule"] = _schedule(fields["schedule"])
    if "alert_threshold" in fields:
        columns["alert_threshold"] = _threshold(fields["alert_threshold"])
    if fields.get("notify") is not None:
        columns["notify"] = bool(fields["notify"])
    if fields.get("language") is not None:
        columns["language"] = _market("language", fields["language"], _LANGUAGE, "en or pt-BR")
    if fields.get("country") is not None:
        columns["country"] = _market("country", fields["country"], _COUNTRY, "US").upper()
    if "tags" in fields:
        columns["tags"] = _texts("tags", fields["tags"], limit=MAX_TAG_CHARS, count=MAX_TAGS)
    if test_type == AI_VISIBILITY:
        if "brand_name" in fields:
            columns["brand_name"] = _text("brand_name", fields["brand_name"])
        if "prompts" in fields:
            columns["prompts"] = _texts(
                "prompts", fields["prompts"], limit=limits.max_prompt_chars, count=limits.max_prompts
            )
        if "platforms" in fields:
            columns["ai_platforms"] = ",".join(_platforms(fields["platforms"]))
        if "models" in fields:
            columns["ai_models"] = _models(fields["models"]) or None
        if "competitors" in fields:
            columns["competitors"] = _texts(
                "competitors", fields["competitors"], limit=MAX_NAME_CHARS, count=limits.max_competitors
            )
    return columns


def _check_whole_test(row: Mapping[str, Any]) -> None:
    """Checks that need more than one field."""

    if row.get("test_type") != AI_VISIBILITY:
        return
    prompts = row.get("prompts") or []
    platforms = _parse_platforms(row.get("ai_platforms") or "")
    if not row.get("brand_name"):
        raise InvalidSavedTest("brand_name", f"brand_name is required for tests of type {AI_VISIBILITY}")
    if not prompts:
        raise InvalidSavedTest("prompts", f"prompts is required for tests of type {AI_VISIBILITY}")
    if not platforms:
        raise InvalidSavedTest("platforms", "platforms is required")
    for platform in row.get("ai_models") or {}:
        if platform not in platforms:
            raise InvalidSavedTest("models", f"models names {platform}, which is not one of the test's platforms")
    most = DEFAULT_ACTION_LIMITS.max_probes
    if len(prompts) * len(platforms) > most:
        raise InvalidSavedTest(
            "prompts",
            f"{len(prompts)} prompts on {len(platforms)} platforms make {len(prompts) * len(platforms)} "
            f"questions per run. The limit is {most}",
        )


def new_row(fields: Mapping[str, Any], *, available_platforms: Iterable[str]) -> dict[str, Any]:
    """The columns of a new saved test, or InvalidSavedTest.

    An AI Visibility test without ``platforms`` asks every platform this instance has
    a provider key for. A scheduled test without ``alert_threshold`` gets the usual one.
    """

    test_type = str(fields.get("test_type") or "").strip()
    if test_type not in TEST_TYPES:
        raise InvalidSavedTest("test_type", f"test_type can be {' or '.join(TEST_TYPES)}")
    given = {"name": fields.get("name"), "url": fields.get("url"), **fields}
    row = {"test_type": test_type, **_columns(test_type, given)}
    if test_type == AI_VISIBILITY and not row.get("ai_platforms"):
        row["ai_platforms"] = ",".join(sorted(available_platforms))
    if row.get("schedule") and "alert_threshold" not in row:
        row["alert_threshold"] = DEFAULT_ALERT_THRESHOLDS[test_type]
    _check_whole_test(row)
    return row


def changed_columns(current: Mapping[str, Any], fields: Mapping[str, Any]) -> dict[str, Any]:
    """The columns to update for the given fields, or InvalidSavedTest.

    ``current`` is the stored row. Fields that are not given stay as they are.
    """

    test_type = str(current.get("test_type") or "")
    if fields.get("test_type") not in (None, test_type):
        raise InvalidSavedTest("test_type", "test_type cannot be changed. Create a new saved test instead")
    columns = _columns(test_type, fields)
    starts_schedule = columns.get("schedule") and not current.get("schedule")
    if starts_schedule and "alert_threshold" not in columns and current.get("alert_threshold") is None:
        columns["alert_threshold"] = DEFAULT_ALERT_THRESHOLDS[test_type]
    _check_whole_test({**current, **columns})
    return columns


def public_test(row: Mapping[str, Any], *, include_prompts: bool = True) -> dict[str, Any]:
    """A saved test the way the API, the MCP server and the CLI show it.

    Lists leave the prompts out and give their number instead.
    """

    prompts = [prompt for prompt in row.get("prompts") or [] if isinstance(prompt, str)]
    visibility = row.get("test_type") == AI_VISIBILITY
    test = {
        "id": row.get("id"),
        "name": row.get("name"),
        "url": row.get("url"),
        "test_type": row.get("test_type"),
        "schedule": row.get("schedule"),
        "status": row.get("status"),
        "last_run": row.get("last_run"),
        "brand_name": row.get("brand_name"),
        "prompt_count": len(prompts),
        "prompts": prompts,
        "platforms": _parse_platforms(row.get("ai_platforms") or "") if visibility else [],
        "models": row.get("ai_models") or {},
        "competitors": row.get("competitors") or [],
        "tags": row.get("tags") or [],
        "language": row.get("language"),
        "country": row.get("country"),
        "alert_threshold": row.get("alert_threshold"),
        "notify": row.get("notify"),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        # The name of "platforms" before 0.2.0, kept for older clients.
        "ai_platforms": row.get("ai_platforms") if visibility else None,
    }
    if not include_prompts:
        del test["prompts"]
    return test


__all__ = [
    "AI_VISIBILITY",
    "CONTENT_INTELLIGENCE",
    "InvalidSavedTest",
    "LIST_COLUMNS",
    "SCHEDULES",
    "TEST_TYPES",
    "changed_columns",
    "new_row",
    "public_test",
]
