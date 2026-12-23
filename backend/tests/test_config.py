import logging

import httpx
import pytest
from pydantic import ValidationError

from app.config import DEV_KEY_HASH, Settings, get_settings
from app.main import create_app
from app.security import hash_key


@pytest.fixture
def no_env_file(monkeypatch, tmp_path, fresh_settings):
    """Run from an empty folder, so a developer's .env can't supply the settings."""
    monkeypatch.chdir(tmp_path)


def test_api_key_hashes_are_required(monkeypatch, no_env_file):
    """With no API_KEY_HASHES the app refuses to start, rather than accepting a default key."""
    monkeypatch.delenv("API_KEY_HASHES", raising=False)
    with pytest.raises(RuntimeError, match="API_KEY_HASHES"):
        get_settings()
    with pytest.raises(RuntimeError, match="API_KEY_HASHES"):
        create_app()


def test_empty_api_key_hashes_are_refused(monkeypatch, no_env_file):
    monkeypatch.setenv("API_KEY_HASHES", " , ")
    with pytest.raises(RuntimeError, match="at least one"):
        get_settings()


def test_a_key_instead_of_its_hash_is_refused():
    with pytest.raises(ValidationError, match="SHA-256"):
        Settings(api_key_hashes="dev-key")


def test_hashes_are_tidied():
    digest = hash_key("some-key")
    s = Settings(api_key_hashes=f" {digest.upper()} ,, {hash_key('other')} ")
    assert s.api_key_hash_set == {digest, hash_key("other")}


def test_cors_origins_setting():
    assert Settings(api_key_hashes=DEV_KEY_HASH).cors_origin_list == ["http://localhost:3000"]
    s = Settings(api_key_hashes=DEV_KEY_HASH, cors_origins="https://app.example.com, http://localhost:5173,")
    assert s.cors_origin_list == ["https://app.example.com", "http://localhost:5173"]


@pytest.mark.anyio
async def test_cors_allows_only_configured_origins(monkeypatch, goal_model, fresh_settings):
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    app = create_app(model=goal_model, create_tables=False)
    preflight = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "X-API-Key"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        ok = await c.options("/predictions", headers={"Origin": "https://app.example.com", **preflight})
        other = await c.options("/predictions", headers={"Origin": "http://localhost:3000", **preflight})
    assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == "https://app.example.com"
    assert "access-control-allow-origin" not in other.headers


@pytest.mark.anyio
async def test_dev_key_logs_a_warning(monkeypatch, goal_model, fresh_settings, caplog):
    monkeypatch.setenv("API_KEY_HASHES", DEV_KEY_HASH)
    app = create_app(model=goal_model, create_tables=False)
    with caplog.at_level(logging.WARNING, logger="match_api"):
        async with app.router.lifespan_context(app):
            pass
    assert any("dev-key" in r.getMessage() for r in caplog.records)
