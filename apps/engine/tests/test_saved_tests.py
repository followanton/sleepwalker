"""Creating, changing and deleting saved tests over the API and for the MCP server."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import engine_service
import saved_tests
from api_security import API_READ_SCOPES, SUPPORTED_API_SCOPES, generate_api_key, hash_api_key
from database import DatabaseError, DatabaseUnavailable
from saved_tests import InvalidSavedTest, changed_columns, new_row, public_test
from tests.fake_database import FakeDatabase

ACCOUNT = "00000000-0000-4000-8000-000000000001"
OTHER_ACCOUNT = "00000000-0000-4000-8000-000000000002"
KEY = "00000000-0000-4000-8000-0000000000a1"
TEST_ID = "00000000-0000-4000-8000-0000000000b1"
VISIBILITY = {"name": "Brand", "url": "https://example.com/", "test_type": "ai_citations", "brand_name": "Example", "prompts": ["best tents?"]}
CONTENT = {"name": "Homepage", "url": "https://example.com/", "test_type": "content_intelligence"}


def _new(**fields):
    return new_row({**VISIBILITY, **fields}, available_platforms=("perplexity", "openai"))


# The fields ----------------------------------------------------------------------


def test_a_new_test_gets_sensible_defaults():
    row = _new()
    assert row["ai_platforms"] == "openai,perplexity", "every platform with a provider key"
    assert "schedule" not in row and "alert_threshold" not in row, "nothing runs or alerts unless asked"
    assert _new(schedule="Weekly")["alert_threshold"] == 20
    assert _new(schedule="daily", alert_threshold=None)["alert_threshold"] is None
    assert _new(schedule="daily", alert_threshold=0)["alert_threshold"] is None
    assert new_row({**CONTENT, "schedule": "daily"}, available_platforms=())["alert_threshold"] == 55


def test_values_are_tidied():
    row = _new(
        name="  My \n\t check ", prompts=[" best  tents? ", "best tents?", "", "others?"], platforms=["ChatGPT", "google-gemini", "openai"],
        competitors=["Acme", " ", "Acme"], tags=["shop", "shop"], language="pt-BR", country="br", models={"ChatGPT": "GPT-6.1-Sol"},
    )
    assert row["name"] == "My check"
    assert row["prompts"] == ["best tents?", "others?"]
    assert row["ai_platforms"] == "openai,gemini"
    assert row["ai_models"] == {"openai": "gpt-6.1-sol"}
    assert (row["competitors"], row["tags"], row["language"], row["country"]) == (["Acme"], ["shop"], "pt-BR", "BR")


@pytest.mark.parametrize("fields,field", [
    ({"name": " "}, "name"),
    ({"name": "n" * 201}, "name"),
    ({"url": ""}, "url"),
    ({"url": "https://example.com/" + "a" * 2048}, "url"),
    ({"test_type": "technical_monitoring"}, "test_type"),
    ({"schedule": "hourly"}, "schedule"),
    ({"alert_threshold": 101}, "alert_threshold"),
    ({"alert_threshold": -1}, "alert_threshold"),
    ({"alert_threshold": True}, "alert_threshold"),
    ({"brand_name": ""}, "brand_name"),
    ({"prompts": []}, "prompts"),
    ({"prompts": ["p" * 501]}, "prompts"),
    ({"prompts": [f"p{n}" for n in range(101)]}, "prompts"),
    ({"platforms": ["altavista"]}, "platforms"),
    ({"models": {"openai": "not-a-model"}}, "models"),
    ({"models": {"openai": "gpt-6.1-sol", "chatgpt": "gpt-6.1-sol"}}, "models"),
    ({"platforms": ["perplexity"], "models": {"openai": "gpt-6.1-sol"}}, "models"),
    ({"competitors": [f"c{n}" for n in range(11)]}, "competitors"),
    ({"tags": ["t" * 41]}, "tags"),
    ({"tags": [f"t{n}" for n in range(21)]}, "tags"),
    ({"language": "english please"}, "language"),
    ({"country": "USA"}, "country"),
])
def test_unusable_values_name_the_field(fields, field):
    with pytest.raises(InvalidSavedTest) as refused:
        _new(**fields)
    assert refused.value.field == field


def test_visibility_fields_do_not_belong_to_content_tests():
    with pytest.raises(InvalidSavedTest) as refused:
        new_row({**CONTENT, "prompts": ["best tents?"]}, available_platforms=("openai",))
    assert refused.value.field == "prompts"
    # Empty values are fine: some clients send every field.
    row = new_row({**CONTENT, "prompts": [], "platforms": None, "brand_name": None, "models": {}}, available_platforms=())
    assert set(row) == {"name", "url", "test_type"}


def test_a_visibility_test_needs_a_platform():
    with pytest.raises(InvalidSavedTest) as refused:
        new_row(VISIBILITY, available_platforms=())
    assert refused.value.field == "platforms"


def test_changes_touch_only_the_given_fields_and_are_checked_together():
    current = {**_new(), "id": TEST_ID, "schedule": None, "alert_threshold": None}
    assert changed_columns(current, {"name": "New"}) == {"name": "New"}
    assert changed_columns(current, {}) == {}
    assert changed_columns(current, {"schedule": "daily"}) == {"schedule": "daily", "alert_threshold": 20}
    assert changed_columns({**current, "schedule": "daily"}, {"schedule": "weekly"}) == {"schedule": "weekly"}
    assert changed_columns({**current, "schedule": "daily"}, {"schedule": None}) == {"schedule": None}
    assert changed_columns(current, {"models": {}}) == {"ai_models": None}
    assert changed_columns(current, {"test_type": "ai_citations", "notify": False}) == {"notify": False}
    for fields, field in [
        ({"test_type": "content_intelligence"}, "test_type"),
        ({"prompts": []}, "prompts"),
        ({"platforms": []}, "platforms"),
        ({"name": None}, "name"),
        # The stored test asks OpenAI and Perplexity only.
        ({"models": {"grok": "grok-4.7"}}, "models"),
    ]:
        with pytest.raises(InvalidSavedTest) as refused:
            changed_columns(current, fields)
        assert refused.value.field == field


def test_the_public_form_lists_platforms_and_can_leave_prompts_out():
    shown = public_test({**_new(), "id": TEST_ID})
    assert shown["platforms"] == ["openai", "perplexity"] and shown["prompts"] == ["best tents?"]
    short = public_test({**_new(), "id": TEST_ID}, include_prompts=False)
    assert "prompts" not in short and short["prompt_count"] == 1
    content = public_test({**CONTENT, "id": TEST_ID})
    assert content["platforms"] == [] and content["ai_platforms"] is None


def test_every_listed_column_is_shown_or_translated():
    assert set(saved_tests.LIST_COLUMNS.split(",")) - set(public_test({})) == {"ai_models"}


# The routes ----------------------------------------------------------------------


@pytest.fixture
def api(monkeypatch):
    """The API over an in-memory database, with a key that may do everything."""

    raw_key = generate_api_key()
    db = FakeDatabase(
        profiles=[{"id": account, "email": None, "suspended_at": None, "suspended_reason": None} for account in (ACCOUNT, OTHER_ACCOUNT)],
        api_keys=[{
            "id": KEY, "user_id": ACCOUNT, "name": "Key", "key_hash": hash_api_key(raw_key), "scopes": list(SUPPORTED_API_SCOPES),
            "status": "active", "revoked_at": None, "expires_at": None,
        }],
    )
    monkeypatch.setattr(engine_service, "get_database", lambda: db)
    monkeypatch.setattr(engine_service, "_normalize_url", lambda url: url)
    monkeypatch.setattr(engine_service, "_configured_visibility_platforms", lambda: frozenset({"openai", "perplexity"}))
    api = SimpleNamespace(db=db, client=TestClient(engine_service.app))
    api.call = lambda method, path, **kwargs: api.client.request(
        method, path, headers={"Authorization": f"Bearer {raw_key}"}, **kwargs
    )
    return api


def _stored(api, **fields):
    row = {
        "id": TEST_ID, "user_id": ACCOUNT, "name": "Stored", "url": "https://example.com/", "test_type": "ai_citations",
        "brand_name": "Example", "prompts": ["best tents?"], "ai_platforms": "openai", "created_at": "2026-12-01T00:00:00+00:00", **fields,
    }
    api.db.tables.setdefault("tests", []).append(row)
    return row


def test_create_read_change_and_delete(api):
    created = api.call("POST", "/v1/tests", json={**VISIBILITY, "schedule": "daily"})
    assert created.status_code == 201
    test = created.json()["test"]
    [row] = api.db.tables["tests"]
    assert row["user_id"] == ACCOUNT and row["ai_platforms"] == "openai,perplexity" and row["alert_threshold"] == 20

    path = f"/v1/tests/{test['id']}"
    assert api.call("GET", path).json()["test"] == test
    changed = api.call("PATCH", path, json={"schedule": "off", "prompts": ["best tents?", "others?"]})
    assert changed.status_code == 200
    assert changed.json()["test"]["schedule"] is None and changed.json()["test"]["prompt_count"] == 2
    assert row["name"] == "Brand" and row["updated_at"]

    assert api.call("DELETE", path).json() == {"deleted": True, "test_id": test["id"]}
    assert api.db.tables["tests"] == []
    assert api.call("GET", path).status_code == 404


@pytest.mark.parametrize("method,body", [("GET", None), ("PATCH", {"name": "Mine now"}), ("DELETE", None)])
def test_another_accounts_test_does_not_exist(api, method, body):
    before = dict(_stored(api, user_id=OTHER_ACCOUNT))

    response = api.call(method, f"/v1/tests/{TEST_ID}", json=body)

    assert response.status_code == 404
    assert api.db.tables["tests"] == [before]


@pytest.mark.parametrize("method,path,body", [
    ("POST", "/v1/tests", VISIBILITY),
    ("PATCH", f"/v1/tests/{TEST_ID}", {"name": "New"}),
    ("DELETE", f"/v1/tests/{TEST_ID}", None),
])
def test_a_read_only_key_cannot_change_anything(api, method, path, body):
    api.db.tables["api_keys"][0]["scopes"] = list(API_READ_SCOPES)
    before = [dict(_stored(api))]

    assert api.call(method, path, json=body).status_code == 403
    assert api.db.tables["tests"] == before


def test_a_suspended_account_cannot_create_tests(api):
    api.db.tables["profiles"][0]["suspended_at"] = "2026-12-01T00:00:00+00:00"
    assert api.call("POST", "/v1/tests", json=VISIBILITY).status_code == 403
    assert api.db.tables.get("tests", []) == []


def test_refusals_say_what_is_wrong(api):
    def detail(method, path, body):
        response = api.call(method, path, json=body)
        assert response.status_code == 400, response.text
        return response.json()["detail"]

    assert detail("POST", "/v1/tests", {**VISIBILITY, "schedule": "hourly"}) == {
        "message": "schedule can be daily, weekly or off", "reason": "invalid_saved_test", "field": "schedule",
    }
    assert detail("POST", "/v1/tests", {**VISIBILITY, "platforms": ["grok"]})["platforms"] == ["grok"], "no provider key"
    _stored(api)
    assert detail("PATCH", f"/v1/tests/{TEST_ID}", {})["reason"] == "nothing_to_change"
    assert detail("PATCH", f"/v1/tests/{TEST_ID}", {"platforms": ["grok"]})["platforms"] == ["grok"]
    # A misspelled field is refused, not ignored.
    assert api.call("PATCH", f"/v1/tests/{TEST_ID}", json={"shedule": "daily"}).status_code == 422
    assert api.db.tables["tests"][0].get("schedule") is None


def test_private_addresses_are_refused_and_logged(api, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(engine_service, "get_database", lambda: api.db)
    _stored(api)
    for method, path, body in [
        ("POST", "/v1/tests", {**CONTENT, "url": "http://169.254.169.254/latest/meta-data/"}),
        ("PATCH", f"/v1/tests/{TEST_ID}", {"url": "http://127.0.0.1:8000/"}),
    ]:
        assert api.call(method, path, json=body).status_code == 400
    assert [event["event_type"] for event in api.db.tables["security_events"]] == ["unsafe_url_rejected"] * 2
    assert api.db.tables["tests"][0]["url"] == "https://example.com/"


class _Refusal(DatabaseError):
    """A refusal of one of the database's own rules."""

    def __init__(self, sqlstate, detail=None):
        super().__init__("refused")
        self.sqlstate = sqlstate
        self._detail = detail

    @property
    def diag(self):
        return SimpleNamespace(message_detail=self._detail)


def _refuse(monkeypatch, api, exception):
    real = api.db.table

    def table(name):
        query = real(name)
        if name == "tests":
            for action in ("insert", "delete"):
                monkeypatch.setattr(query, action, lambda *_a, **_k: _raising(query, exception), raising=False)
        return query

    monkeypatch.setattr(api.db, "table", table)


def _raising(query, exception):
    def execute():
        raise exception

    query.execute = execute
    return query


def test_the_limits_of_the_database_become_clear_answers(api, monkeypatch):
    _stored(api)
    _refuse(monkeypatch, api, _Refusal("P0001", "Each account can keep up to 100 saved tests."))
    full = api.call("POST", "/v1/tests", json=VISIBILITY)
    assert full.status_code == 409
    assert full.json()["detail"] == {
        "message": "Each account can keep up to 100 saved tests. Delete a saved test before adding another one.",
        "reason": "saved_test_limit",
    }

    _refuse(monkeypatch, api, _Refusal("55000"))
    running = api.call("DELETE", f"/v1/tests/{TEST_ID}")
    assert running.status_code == 409
    assert running.json()["detail"]["reason"] == "test_running"

    # Anything else is trouble with the database, not with the request.
    api.client = TestClient(engine_service.app, raise_server_exceptions=False)
    _refuse(monkeypatch, api, DatabaseUnavailable("connection to 10.1.2.3 failed"))
    unavailable = api.call("DELETE", f"/v1/tests/{TEST_ID}")
    assert unavailable.status_code == 503 and "10.1.2.3" not in unavailable.text
    _refuse(monkeypatch, api, _Refusal("23514"))
    assert api.call("DELETE", f"/v1/tests/{TEST_ID}").status_code == 500


def test_the_list_pages_through_the_newest_first(api):
    ids = [f"00000000-0000-4000-8000-{n:012d}" for n in range(1, 6)]
    for day, test_id in enumerate(ids, start=1):
        _stored(api, id=test_id, created_at=f"2026-12-0{day}T00:00:00+00:00", brand_name="Example" if day % 2 else "Other")
    _stored(api, id="00000000-0000-4000-8000-00000000ffff", user_id=OTHER_ACCOUNT)

    seen, cursor = [], ""
    while cursor is not None:
        page = api.call("GET", f"/v1/tests?limit=2&starting_after={cursor}").json()
        seen += [test["id"] for test in page["tests"]]
        assert all("prompts" not in test for test in page["tests"])
        cursor = page["next_starting_after"]
        assert page["has_more"] is (cursor is not None)
    assert seen == list(reversed(ids))
    assert [test["id"] for test in api.call("GET", "/v1/tests?brand_name=other").json()["tests"]] == [ids[3], ids[1]]
    assert api.call("GET", "/v1/tests?test_type=content_intelligence").json()["tests"] == []
    assert api.call("GET", "/v1/tests?test_type=technical_monitoring").status_code == 400


# Runs and results ----------------------------------------------------------------


def _answer(platform, *, in_body=False, in_citations=False, **fields):
    return {
        "platform": platform, "model": "a-model", "prompt": "best tents?", "response_text": "Some tents.", "error": None,
        "citations": ["https://example.com/tents"] if in_citations else [], "mentioned": in_body or in_citations,
        "body_mentions": {"brand_mentioned": in_body}, "citation_mentions": {"domain_mentioned": in_citations},
        "competitor_mentions": {}, **fields,
    }


def _stored_run(api, number, results=None, **fields):
    row = {
        "id": f"00000000-0000-4000-8000-0000000c{number:04d}", "test_id": TEST_ID, "user_id": ACCOUNT, "status": "completed",
        "explanation": "Done", "url": "https://example.com/", "overall_score": None, "overall_band": None,
        "ca_result": {"results": results} if results else None, "created_at": f"2026-12-{number:02d}T00:00:00+00:00", **fields,
    }
    api.db.tables.setdefault("runs", []).append(row)
    return row["id"]


def test_the_runs_of_a_test_are_listed_with_the_change_since_the_run_before(api):
    _stored(api)
    first = _stored_run(api, 1, [_answer("openai"), _answer("perplexity")])
    second = _stored_run(api, 2, [_answer("openai", in_body=True), _answer("perplexity")])
    third = _stored_run(api, 3, [_answer("openai", in_body=True), _answer("perplexity", in_citations=True)])
    _stored_run(api, 4, test_id="00000000-0000-4000-8000-00000000ffff")

    page = api.call("GET", f"/v1/tests/{TEST_ID}/runs?limit=2").json()

    assert page["test"]["id"] == TEST_ID and "prompts" not in page["test"]
    assert [(run["run_id"], run["mention_rate"], run["delta_mention_rate"]) for run in page["runs"]] == [(third, 100, 50), (second, 50, 50)]
    assert page["runs"][0]["platform_rates"] == {"openai": 100, "perplexity": 100}
    assert "response_text" not in str(page), "answers are only in the single run"
    # The last run of a page is compared with the first one of the next page.
    assert page["has_more"] is True and page["next_starting_after"] == second
    rest = api.call("GET", f"/v1/tests/{TEST_ID}/runs?limit=2&starting_after={second}").json()
    assert [(run["run_id"], run["delta_mention_rate"]) for run in rest["runs"]] == [(first, None)]
    assert rest["has_more"] is False and rest["next_starting_after"] is None
    assert api.call("GET", f"/v1/tests/{TEST_ID}/runs?starting_after=nope").status_code == 400


def test_one_run_comes_with_its_complete_result(api):
    _stored(api)
    results = [_answer("openai", in_body=True)]
    run_id = _stored_run(api, 1, results)

    body = api.call("GET", f"/v1/tests/{TEST_ID}/runs/{run_id}").json()

    assert body["run"] == {
        "run_id": run_id, "test_id": TEST_ID, "status": "completed", "created_at": "2026-12-01T00:00:00+00:00", "url": "https://example.com/",
        "explanation": "Done", "overall_score": None, "overall_band": None, "ca_result": {"results": results},
    }
    assert body["test"]["name"] == "Stored"


def test_runs_of_other_tests_and_accounts_do_not_exist(api):
    _stored(api)
    other_test = _stored_run(api, 1, test_id="00000000-0000-4000-8000-00000000ffff")
    other_account = _stored_run(api, 2, user_id=OTHER_ACCOUNT)
    for run_id in (other_test, other_account, "abc", TEST_ID):
        assert api.call("GET", f"/v1/tests/{TEST_ID}/runs/{run_id}").status_code == 404
    assert api.call("GET", f"/v1/tests/{TEST_ID}/runs").json()["runs"] == []

    api.db.tables["tests"][0]["user_id"] = OTHER_ACCOUNT
    assert api.call("GET", f"/v1/tests/{TEST_ID}/runs").status_code == 404
    assert api.call("GET", f"/v1/tests/{TEST_ID}/runs/{other_account}").status_code == 404


def test_reading_runs_needs_the_right_scope(api):
    _stored(api)
    run_id = _stored_run(api, 1)
    api.db.tables["api_keys"][0]["scopes"] = ["tests:read", "tests:write", "tests:run"]
    for path in (f"/v1/tests/{TEST_ID}/runs", f"/v1/tests/{TEST_ID}/runs/{run_id}"):
        assert api.call("GET", path).status_code == 403
        api.db.tables["api_keys"][0]["scopes"] = ["runs:read"]
        assert api.call("GET", path).status_code == 200
        api.db.tables["api_keys"][0]["scopes"] = ["tests:read"]


# The MCP server ------------------------------------------------------------------


def test_the_mcp_server_uses_the_same_rules(api):
    def call(path, **body):
        return api.client.post(
            f"/v1/internal/mcp/{path}", json={"user_id": ACCOUNT, "token_id": "t", **body},
            headers={"x-internal-mcp-secret": engine_service.ENGINE_INTERNAL_MCP_SECRET},
        )

    test = call("tests/create", test={**VISIBILITY, "schedule": "weekly"}).json()["test"]
    assert test["schedule"] == "weekly" and test["platforms"] == ["openai", "perplexity"]
    assert call("tests/create", test={**VISIBILITY, "prompts": []}).json()["detail"]["field"] == "prompts"
    changed = call(f"tests/{test['id']}/update", test={"schedule": None, "notify": False}).json()["test"]
    assert changed["schedule"] is None and changed["notify"] is False and changed["prompts"] == ["best tents?"]
    assert call(f"tests/{test['id']}/update", test={}).status_code == 400
    assert call(f"tests/{test['id']}/delete").json() == {"deleted": True, "test_id": test["id"]}
    assert call(f"tests/{test['id']}/delete").status_code == 404
    unsigned = api.client.post("/v1/internal/mcp/tests/create", json={"user_id": ACCOUNT, "token_id": "t", "test": VISIBILITY})
    assert unsigned.status_code == 401
