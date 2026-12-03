"""An API key without scopes is read-only, never a key with every scope."""

import pytest
from fastapi.testclient import TestClient

import engine_service
from api_security import API_READ_SCOPES, normalize_api_scopes, validate_api_key
from tests.test_engine_service import _FakeSupabaseClient

READ_ONLY = ["runs:read", "tests:read"]


@pytest.mark.parametrize("stored", [None, [], [""], ["  "]])
def test_empty_scope_lists_mean_read_only(stored):
    assert normalize_api_scopes(stored) == API_READ_SCOPES == tuple(READ_ONLY)


def _stored_key(scopes):
    raw_key = engine_service.generate_api_key()
    fake_db = _FakeSupabaseClient([], api_keys=[{
        "id": "api-key-empty",
        "user_id": "user-api",
        "name": "Cleared scopes",
        "key_hash": engine_service.hash_api_key(raw_key),
        "scopes": scopes,
        "status": "active",
        "revoked_at": None,
        "expires_at": None,
    }])
    return raw_key, fake_db


@pytest.mark.parametrize("scopes", [[], None])
def test_a_stored_key_without_scopes_cannot_start_actions(monkeypatch, scopes):
    raw_key, fake_db = _stored_key(scopes)
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)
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


def test_creating_a_key_with_an_empty_scope_list_makes_a_read_only_key(monkeypatch):
    monkeypatch.setattr(engine_service, "SUPABASE_URL", "https://project.supabase.co", raising=False)
    monkeypatch.setattr(engine_service, "_validate_supabase_jwt",
                        lambda token: {"sub": "user-api", "email": "api@example.com", "role": "authenticated"})
    fake_db = _FakeSupabaseClient([], profiles=[{
        "id": "user-api", "email": "api@example.com", "suspended_at": None, "suspended_reason": None,
    }])
    monkeypatch.setattr(engine_service, "_get_supabase_client", lambda: fake_db)

    resp = TestClient(engine_service.app).post(
        "/v1/api/keys",
        headers={"Authorization": "Bearer valid-token"},
        json={"name": "Reports", "scopes": []},
    )

    assert resp.status_code == 200
    assert fake_db.api_keys[0]["scopes"] == READ_ONLY
    assert resp.json()["key_record"]["scopes"] == READ_ONLY
