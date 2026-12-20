"""Centralized app settings. Reads from environment variables, with a
backend/.env file loaded automatically in development (see .env.example).

UPDATE: each provider's API key field now accepts a comma-separated LIST
of keys (e.g. GOOGLE_API_KEY=key1,key2,key3), not just one. This is
separate from provider-level fallback (OpenAI -> Anthropic -> Google) --
it's fallback BETWEEN MULTIPLE KEYS FOR THE SAME PROVIDER, for exactly the
"my friends gave me their free Gemini keys too" situation. A single key
with no comma still works exactly as before -- this is fully backward
compatible."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent


def _parse_key_list(raw: str) -> list[str]:
    return [k.strip() for k in raw.split(",") if k.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    # -- AI vision providers --
    # Each of these can now be ONE key ("sk-abc123") or SEVERAL, comma
    # separated ("sk-abc123,sk-def456,sk-ghi789") -- e.g. one key per
    # friend who's lending you their free quota. If the first key hits a
    # rate limit/quota error, the provider automatically retries with the
    # next key before giving up and falling back to the next PROVIDER.
    openai_api_key: str = ""
    openai_vision_model: str = "gpt-5.2"

    anthropic_api_key: str = ""
    anthropic_vision_model: str = "claude-sonnet-5"

    google_api_key: str = ""
    google_vision_model: str = "gemini-3.5-flash"

    vision_provider_priority: str = "openai,anthropic,google"

    # Second AI call that reviews extracted pins against the datasheet text (Step 5).
    # Costs one extra request per part; set AI_SELF_CHECK=false to save free-tier quota.
    ai_self_check: bool = True

    # Step 11: add hints learned from your earlier corrections to the extraction prompt (LEARNING_HINTS=false turns it off;
    # corrections are still recorded and exportable).
    learning_hints: bool = True

    # Step 13: accounts. OFF by default so the single-user expo setup works unchanged. AUTH_ENABLED=true turns on
    # login, teams, review/publish and the audit log. The first account registered becomes the admin.
    auth_enabled: bool = False
    registration_open: bool = True  # REGISTRATION_OPEN=false: only an admin can add users (after the first account)
    session_days: int = 14
    review_four_eyes: bool = True  # REVIEW_FOUR_EYES=false lets the person who submitted a part also approve it
    cookie_secure: bool = False  # set COOKIE_SECURE=true when served over https

    @property
    def vision_provider_priority_list(self) -> list[str]:
        return [p.strip() for p in self.vision_provider_priority.split(",") if p.strip()]

    @property
    def openai_api_keys_list(self) -> list[str]:
        return _parse_key_list(self.openai_api_key)

    @property
    def anthropic_api_keys_list(self) -> list[str]:
        return _parse_key_list(self.anthropic_api_key)

    @property
    def google_api_keys_list(self) -> list[str]:
        return _parse_key_list(self.google_api_key)

    # -- Storage --
    database_url: str = f"sqlite:///{BACKEND_DIR / 'kicad_symbol_ai.db'}"
    uploads_dir: str = str(PROJECT_ROOT / "uploads")
    outputs_dir: str = str(PROJECT_ROOT / "outputs")

    max_pdf_size_mb: int = 25
    max_image_size_mb: int = 10
    max_images_per_project: int = 3
    min_images_per_project: int = 2

    frontend_origin: str = "http://localhost:3000"

    app_name: str = "KiCad Symbol AI"
    debug: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
