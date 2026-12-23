"""Request fields that the engine and the local mode check in the same way."""

from __future__ import annotations

from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, BeforeValidator, Field
from pydantic_core import PydanticCustomError

from sleepwalker.ca_utils import known_country, known_language


def _language(value: str) -> str:
    code = known_language(value) if value.strip() else "en"
    if code is None:
        raise PydanticCustomError("language_code", "use a language code such as en or pt-BR")
    return code


def _country(value: str) -> str:
    code = known_country(value) if value.strip() else "US"
    if code is None:
        raise PydanticCustomError("country_code", "use a two-letter country code such as US or NL")
    return code


def _without_control_characters(value: str) -> str:
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise PydanticCustomError("control_characters", "must not contain control characters")
    return value


# A wrong value is refused. Falling back to English or the US without a word
# would test the wrong market.
Language = Annotated[str, Field(max_length=20), AfterValidator(_language)]
Country = Annotated[str, Field(max_length=20), AfterValidator(_country)]
IdempotencyKey = Annotated[str, Field(max_length=160), AfterValidator(_without_control_characters)]
# The status filter of the run lists. An empty value means no filter.
RunStatusFilter = Annotated[
    Optional[Literal["queued", "running", "completed", "partially_completed", "failed", "cancelled"]],
    BeforeValidator(lambda value: value or None),
]
