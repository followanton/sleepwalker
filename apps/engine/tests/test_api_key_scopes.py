"""An API key without scopes is read-only, never a key with every scope."""

import pytest
from fastapi.testclient import TestClient

import engine_service
from api_security import API_READ_SCOPES, generate_api_key, hash_api_key, normalize_api_scopes, validate_api_key
from tests.test_engine_service import _FakeDatabase

READ_ONLY = ["runs:read", "tests:read"]


@pytest.mark.parametrize("stored", [None, [], [""], ["  "]])
def test_empty_scope_lists_mean_read_only(stored):
    assert normalize_api_scopes(stored) == API_READ_SCOPES == tuple(READ_ONLY)


def _stored_key(scopes):
    raw_key = generate_api_key()
    fake_db = _FakeDatabase([], api_keys=[{
        "id": "api-key-empty",
        "user_id": "user-api",
        "name": "Cleared scopes",
        "key_hash": hash_api_key(raw_key),
        "scopes": scopes,
        "status": "active",
        "revoked_at": None,
        "expires_at": None,
    }])
    return raw_key, fake_db


@pytest.mark.parametrize("scopes", [[], None])
def test_a_stored_key_without_scopes_cannot_start_actions(monkeypatch, scopes):
    raw_key, fake_db = _stored_key(scopes)
    monkeypatch.setattr(engine_service, "get_database", lambda: fake_db)
    serialize = []
    monkeypatch.setattr(engine_service, "_serialize_page_content_for_user", lambda *a, **kw: serialize.append(1))

    record = validate_api_key(fake_db, raw_key)
    assert list(record.scopes) == READ_ONLY

    resp = TestClient(engine_service.app).post(
        "/v1/pages/content/serialize",
        headers={"Authorization": f"Bearer {raw_key}"},
        json={"url": "https://www.example.com"},
    )
    assert resp.status_code == 403
    assert serialize == []
