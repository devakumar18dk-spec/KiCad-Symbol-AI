"""Anthropic vision provider -- Messages API with tool-use for guaranteed
structured output.

UPDATE: now tries every configured API key in order before giving up
(same reasoning as google_provider.py -- see its docstring)."""

from __future__ import annotations

import base64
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
from app.services.vision_providers.parsing import parse_pins_payload, read_image_bytes
from app.services.vision_providers.prompts import SYSTEM_PROMPT, build_user_prompt

logger = logging.getLogger(__name__)

_PINS_TOOL_SCHEMA = {
    "name": "record_pins",
    "description": "Record every pin extracted from the pinout diagram.",
    "input_schema": {
        "type": "object",
        "properties": {
            "pins": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "number": {"type": "string"},
                        "name": {"type": "string"},
                        "type": {
                            "type": "string",
                            "enum": ["input", "output", "bidirectional", "tri_state", "passive",
                                     "power_input", "power_output", "open_collector", "open_emitter",
                                     "not_connected", "unspecified"],
                        },
                        "side": {"type": "string", "enum": ["left", "right", "top", "bottom"]},
                        "confidence": {"type": "number"},
                    },
                    "required": ["number", "name", "type", "side", "confidence"],
                },
            },
            "notes": {"type": "string"},
        },
        "required": ["pins"],
    },
}


class AnthropicVisionProvider(VisionProvider):
    name = "anthropic"
    display_name = "Anthropic Claude"

    def is_configured(self) -> bool:
        return bool(get_settings().anthropic_api_keys_list)

    def extract(self, image_path: str, part_number: str, context_text: str = "", hints: str = ""):
        keys = get_settings().anthropic_api_keys_list
        if not keys:
            raise VisionProviderAuthError("ANTHROPIC_API_KEY is not set")

        last_error: VisionProviderError | None = None
        for index, api_key in enumerate(keys):
            try:
                return self._extract_with_key(api_key, image_path, part_number, context_text, hints)
            except VisionProviderError as exc:
                logger.warning("Anthropic key #%d/%d failed (%s) -- trying next key", index + 1, len(keys), exc)
                last_error = exc
                continue

        raise last_error or VisionProviderError("All configured Anthropic API keys failed")

    def _extract_with_key(self, api_key: str, image_path: str, part_number: str, context_text: str, hints: str = ""):
        settings = get_settings()
        try:
            import anthropic
        except ImportError as exc:
            raise VisionProviderError("anthropic package is not installed (pip install anthropic)") from exc

        image_bytes, mime_type = read_image_bytes(image_path)
        encoded = base64.b64encode(image_bytes).decode("ascii")
        client = anthropic.Anthropic(api_key=api_key)

        try:
            response = client.messages.create(
                model=settings.anthropic_vision_model,
                max_tokens=4096,
                temperature=0.1,
                system=SYSTEM_PROMPT,
                tools=[_PINS_TOOL_SCHEMA],
                tool_choice={"type": "tool", "name": "record_pins"},
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "image", "source": {"type": "base64", "media_type": mime_type, "data": encoded}},
                            {"type": "text", "text": build_user_prompt(part_number, context_text, hints)},
                        ],
                    }
                ],
            )
        except anthropic.AuthenticationError as exc:
            raise VisionProviderAuthError(str(exc)) from exc
        except anthropic.RateLimitError as exc:
            raise VisionProviderQuotaError(str(exc)) from exc
        except (anthropic.APITimeoutError, anthropic.APIConnectionError) as exc:
            raise VisionProviderTimeoutError(str(exc)) from exc
        except anthropic.APIError as exc:
            raise VisionProviderError(str(exc)) from exc
        except Exception as exc:
            raise VisionProviderError(f"Unexpected Anthropic error: {exc}") from exc

        tool_block = next((b for b in response.content if getattr(b, "type", None) == "tool_use"), None)
        if tool_block is None:
            raise VisionProviderResponseError("Claude did not return a structured tool call")

        try:
            return parse_pins_payload(tool_block.input, source="vision")
        except ValueError as exc:
            raise VisionProviderResponseError(str(exc)) from exc

    def complete_text(self, system: str, user: str) -> str:
        keys = get_settings().anthropic_api_keys_list
        if not keys:
            raise VisionProviderAuthError("ANTHROPIC_API_KEY is not set")
        return try_keys(keys, "Anthropic", lambda k: self._text_with_key(k, system, user))

    def _text_with_key(self, api_key: str, system: str, user: str) -> str:
        try:
            import anthropic
        except ImportError as exc:
            raise VisionProviderError("anthropic package is not installed (pip install anthropic)") from exc
        client = anthropic.Anthropic(api_key=api_key)
        try:
            response = client.messages.create(
                model=get_settings().anthropic_vision_model,
                max_tokens=4096,
                temperature=0.0,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
        except anthropic.AuthenticationError as exc:
            raise VisionProviderAuthError(str(exc)) from exc
        except anthropic.RateLimitError as exc:
            raise VisionProviderQuotaError(str(exc)) from exc
        except (anthropic.APITimeoutError, anthropic.APIConnectionError) as exc:
            raise VisionProviderTimeoutError(str(exc)) from exc
        except anthropic.APIError as exc:
            raise VisionProviderError(str(exc)) from exc
        except Exception as exc:
            raise VisionProviderError(f"Unexpected Anthropic error: {exc}") from exc
        return "".join(getattr(b, "text", "") for b in response.content)
