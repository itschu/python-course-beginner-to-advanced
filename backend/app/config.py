"""Settings, read from environment variables (or a .env file) with pydantic-settings."""

import re
from functools import lru_cache

from pydantic import ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# SHA-256 of "dev-key", the development key in the README and .env.example. It's published, so the app
# only accepts it if you configure it yourself, and it logs a warning at startup when you do.
DEV_KEY_HASH = "7e9f8fd111802be56c379d597842e29b2cebd35ff2133d431a49fa556a18704e"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Match Predictions API"
    database_url: str = "sqlite:///./predictions.db"
    model_file: str = "models/match_model.joblib"
    # Required, with no default: startup fails if it's missing, so a deployment can never fall back to
    # accepting a key that's printed in the docs. Comma-separated SHA-256 hashes of valid API keys:
    #   python -m app.security my-secret-key
    api_key_hashes: str
    max_batch_size: int = 100
    # Comma-separated origins of the web pages allowed to call the API from a browser (CORS), e.g.
    # "https://app.example.com,http://localhost:3000". Not needed when the page and the API share an
    # origin, as they do on Vercel.
    cors_origins: str = "http://localhost:3000"
    # The path prefix the app is served under, e.g. "/match-api" behind the course site on Vercel.
    # Leave it empty when the API is served from the root, as it is locally and in Docker.
    root_path: str = ""

    @field_validator("api_key_hashes")
    @classmethod
    def check_key_hashes(cls, value: str) -> str:
        hashes = [h.strip().lower() for h in value.split(",") if h.strip()]
        if not hashes:
            raise ValueError("set at least one API key hash")
        if any(not re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes):
            raise ValueError(
                "each entry must be the 64-character SHA-256 hex digest of a key, not the key itself "
                "(make one with: python -m app.security <key>)"
            )
        return ",".join(hashes)

    @property
    def api_key_hash_set(self) -> set[str]:
        return set(self.api_key_hashes.split(","))

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        problems = "\n".join(f"  {'.'.join(map(str, e['loc'])).upper()}: {e['msg']}" for e in exc.errors())
        raise RuntimeError(
            "The API's configuration is incomplete or invalid:\n"
            f"{problems}\n"
            "Set these as environment variables, or in a .env file next to the app (copy .env.example for "
            "local development). API_KEY_HASHES is required: there is no default key."
        ) from None
