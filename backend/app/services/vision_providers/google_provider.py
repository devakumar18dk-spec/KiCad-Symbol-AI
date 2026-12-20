"""Google Gemini vision provider -- google-genai SDK, with forced JSON
output via response_mime_type.

UPDATE: now tries every configured API key in order before giving up.
If key #1 hits a rate limit / quota error, key #2 (e.g. a friend's key)
is tried automatically, and so on. Only after every key fails does this
provider report failure to the fallback manager (which would then try
the next PROVIDER, if one is configured)."""

from __future__ import annotations

import logging

from app.config import get_settings
from app.services.vision_providers.base import (
    VisionProvider,
    VisionProviderAuthError,
    VisionProviderError,
    VisionProviderQuotaError,
    VisionProviderResponseError,
    VisionProviderTimeoutError,
    try_keys,
)
from app.services.vision_providers.parsing import parse_json_text, parse_pins_payload, read_image_bytes
from app.services.vision_providers.prompts import SYSTEM_PROMPT, build_user_prompt

logger = logging.getLogger(__name__)


class GoogleVisionProvider(VisionProvider):
    name = "google"
    display_name = "Google Gemini"

    def is_configured(self) -> bool:
        return bool(get_settings().google_api_keys_list)

    def extract(self, image_path: str, part_number: str, context_text: str = "", hints: str = ""):
        keys = get_settings().google_api_keys_list
        if not keys:
            raise VisionProviderAuthError("GOOGLE_API_KEY is not set")

        last_error: VisionProviderError | None = None
        for index, api_key in enumerate(keys):
            try:
                return self._extract_with_key(api_key, image_path, part_number, context_text, hints)
            except VisionProviderError as exc:
                logger.warning(
                    "Google key #%d/%d failed (%s) -- trying next key",
                    index + 1, len(keys), exc,
                )
                last_error = exc
                continue

        raise last_error or VisionProviderError("All configured Google API keys failed")

    def _extract_with_key(self, api_key: str, image_path: str, part_number: str, context_text: str, hints: str = ""):
        settings = get_settings()
        try:
            from google import genai
            from google.genai import errors as genai_errors
            from google.genai import types
        except ImportError as exc:
            raise VisionProviderError(
                "google-genai package is not installed (pip install google-genai)"
            ) from exc

        image_bytes, mime_type = read_image_bytes(image_path)
        client = genai.Client(api_key=api_key)

        try:
            response = client.models.generate_content(
                model=settings.google_vision_model,
                contents=[
                    types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                    build_user_prompt(part_number, context_text, hints),
                ],
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    temperature=0.1,
                    max_output_tokens=4096,
                ),
            )
        except genai_errors.APIError as exc:
            code = getattr(exc, "code", None)
            if code in (401, 403):
                raise VisionProviderAuthError(str(exc)) from exc
            if code == 429:
                raise VisionProviderQuotaError(str(exc)) from exc
            if code in (408, 504):
                raise VisionProviderTimeoutError(str(exc)) from exc
            raise VisionProviderError(str(exc)) from exc
        except Exception as exc:
            raise VisionProviderError(f"Unexpected Gemini error: {exc}") from exc

        text = getattr(response, "text", None) or ""
        try:
            data = parse_json_text(text)
            return parse_pins_payload(data, source="vision")
        except ValueError as exc:
            raise VisionProviderResponseError(str(exc)) from exc

    def complete_text(self, system: str, user: str) -> str:
        keys = get_settings().google_api_keys_list
        if not keys:
            raise VisionProviderAuthError("GOOGLE_API_KEY is not set")
        return try_keys(keys, "Google", lambda k: self._text_with_key(k, system, user))

    def _text_with_key(self, api_key: str, system: str, user: str) -> str:
        try:
            from google import genai
            from google.genai import errors as genai_errors
            from google.genai import types
        except ImportError as exc:
            raise VisionProviderError("google-genai package is not installed (pip install google-genai)") from exc
        client = genai.Client(api_key=api_key)
        try:
            response = client.models.generate_content(
                model=get_settings().google_vision_model,
                contents=[user],
                config=types.GenerateContentConfig(
                    system_instruction=system, response_mime_type="application/json", temperature=0.0, max_output_tokens=4096,
                ),
            )
        except genai_errors.APIError as exc:
            code = getattr(exc, "code", None)
            if code in (401, 403):
                raise VisionProviderAuthError(str(exc)) from exc
            if code == 429:
                raise VisionProviderQuotaError(str(exc)) from exc
            if code in (408, 504):
                raise VisionProviderTimeoutError(str(exc)) from exc
            raise VisionProviderError(str(exc)) from exc
        except Exception as exc:
            raise VisionProviderError(f"Unexpected Gemini error: {exc}") from exc
        return getattr(response, "text", None) or ""
