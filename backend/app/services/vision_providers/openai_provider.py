"""OpenAI vision provider -- Chat Completions API, forced JSON output.

UPDATE: now tries every configured API key in order before giving up
(same reasoning as google_provider.py -- see its docstring)."""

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
from app.services.vision_providers.parsing import encode_image_data_uri, parse_json_text, parse_pins_payload
from app.services.vision_providers.prompts import SYSTEM_PROMPT, build_user_prompt

logger = logging.getLogger(__name__)


class OpenAIVisionProvider(VisionProvider):
    name = "openai"
    display_name = "OpenAI GPT"

    def is_configured(self) -> bool:
        return bool(get_settings().openai_api_keys_list)

    def extract(self, image_path: str, part_number: str, context_text: str = "", hints: str = ""):
        keys = get_settings().openai_api_keys_list
        if not keys:
            raise VisionProviderAuthError("OPENAI_API_KEY is not set")

        last_error: VisionProviderError | None = None
        for index, api_key in enumerate(keys):
            try:
                return self._extract_with_key(api_key, image_path, part_number, context_text, hints)
            except VisionProviderError as exc:
                logger.warning("OpenAI key #%d/%d failed (%s) -- trying next key", index + 1, len(keys), exc)
                last_error = exc
                continue

        raise last_error or VisionProviderError("All configured OpenAI API keys failed")

    def _extract_with_key(self, api_key: str, image_path: str, part_number: str, context_text: str, hints: str = ""):
        settings = get_settings()
        try:
            import openai as openai_module
            from openai import OpenAI
        except ImportError as exc:
            raise VisionProviderError("openai package is not installed (pip install openai)") from exc

        encoded, media_type = encode_image_data_uri(image_path)
        client = OpenAI(api_key=api_key)

        try:
            response = client.chat.completions.create(
                model=settings.openai_vision_model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": build_user_prompt(part_number, context_text, hints)},
                            {"type": "image_url", "image_url": {"url": f"data:image/{media_type};base64,{encoded}"}},
                        ],
                    },
                ],
                response_format={"type": "json_object"},
                max_tokens=4096,
                temperature=0.1,
            )
        except openai_module.AuthenticationError as exc:
            raise VisionProviderAuthError(str(exc)) from exc
        except openai_module.RateLimitError as exc:
            raise VisionProviderQuotaError(str(exc)) from exc
        except (openai_module.APITimeoutError, openai_module.APIConnectionError) as exc:
            raise VisionProviderTimeoutError(str(exc)) from exc
        except openai_module.APIError as exc:
            raise VisionProviderError(str(exc)) from exc
        except Exception as exc:
            raise VisionProviderError(f"Unexpected OpenAI error: {exc}") from exc

        content = response.choices[0].message.content or ""
        try:
            data = parse_json_text(content)
            return parse_pins_payload(data, source="vision")
        except ValueError as exc:
            raise VisionProviderResponseError(str(exc)) from exc

    def complete_text(self, system: str, user: str) -> str:
        keys = get_settings().openai_api_keys_list
        if not keys:
            raise VisionProviderAuthError("OPENAI_API_KEY is not set")
        return try_keys(keys, "OpenAI", lambda k: self._text_with_key(k, system, user))

    def _text_with_key(self, api_key: str, system: str, user: str) -> str:
        try:
            import openai as openai_module
            from openai import OpenAI
        except ImportError as exc:
            raise VisionProviderError("openai package is not installed (pip install openai)") from exc
        client = OpenAI(api_key=api_key)
        try:
            response = client.chat.completions.create(
                model=get_settings().openai_vision_model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={"type": "json_object"},
                max_tokens=4096,
                temperature=0.0,
            )
        except openai_module.AuthenticationError as exc:
            raise VisionProviderAuthError(str(exc)) from exc
        except openai_module.RateLimitError as exc:
            raise VisionProviderQuotaError(str(exc)) from exc
        except (openai_module.APITimeoutError, openai_module.APIConnectionError) as exc:
            raise VisionProviderTimeoutError(str(exc)) from exc
        except openai_module.APIError as exc:
            raise VisionProviderError(str(exc)) from exc
        except Exception as exc:
            raise VisionProviderError(f"Unexpected OpenAI error: {exc}") from exc
        return response.choices[0].message.content or ""
