"""
Vision provider manager.

This is the piece that makes the fallback behavior real: given the
configured priority order (default: OpenAI -> Anthropic -> Google), try
each configured provider in turn for a given image. The first one that
succeeds wins; if it fails (missing key, quota exhausted, timeout, bad
response), the failure is logged and the next provider is tried
automatically. The caller finds out which provider actually produced the
result, so the UI/warnings can say so explicitly rather than silently
switching AI vendors behind the user's back.

A per-project override is supported (`provider=` argument) for when the
user explicitly wants one specific provider instead of the auto-fallback
chain -- in that case there IS no fallback; a failure there is reported
as-is.
"""

from __future__ import annotations

import logging
import os

from app.config import get_settings
from app.models.domain import Pin
from app.services.vision_providers.anthropic_provider import AnthropicVisionProvider
from app.services.vision_providers.base import VisionProvider, VisionProviderError
from app.services.vision_providers.google_provider import GoogleVisionProvider
from app.services.vision_providers.openai_provider import OpenAIVisionProvider
from app.utils.pin_dedupe import dedupe_pins_keep_highest_confidence

logger = logging.getLogger(__name__)


class NoVisionProviderAvailableError(RuntimeError):
    """Every candidate provider was either unconfigured or failed."""


def all_providers() -> dict[str, VisionProvider]:
    return {
        "openai": OpenAIVisionProvider(),
        "anthropic": AnthropicVisionProvider(),
        "google": GoogleVisionProvider(),
    }


def provider_status() -> list[dict]:
    """Used by GET /api/providers so the frontend can show which providers
    are usable without asking the user to guess from a failed extraction."""
    settings = get_settings()
    priority = settings.vision_provider_priority_list
    providers = all_providers()
    result = []
    for provider_name in priority:
        provider = providers.get(provider_name)
        if provider is None:
            continue
        result.append(
            {"name": provider.name, "display_name": provider.display_name, "configured": provider.is_configured()}
        )
    return result


def _ordered_candidates(explicit_provider: str | None) -> list[VisionProvider]:
    providers = all_providers()
    if explicit_provider:
        if explicit_provider not in providers:
            raise ValueError(
                f"Unknown vision provider '{explicit_provider}'. Options: {', '.join(providers)}"
            )
        return [providers[explicit_provider]]

    settings = get_settings()
    order = settings.vision_provider_priority_list
    return [providers[name] for name in order if name in providers]


def extract_pins_single_image(
    image_path: str, part_number: str, context_text: str = "", provider: str | None = None, hints: str = ""
) -> tuple[list[Pin], str, str]:
    """
    Try providers in priority order (or just the explicitly requested one)
    for ONE image. Returns (pins, notes, provider_name_used).
    Raises NoVisionProviderAvailableError only if every candidate is
    unconfigured or fails.
    """
    candidates = _ordered_candidates(provider)
    configured = [p for p in candidates if p.is_configured()]

    if not configured:
        if provider:
            raise NoVisionProviderAvailableError(
                f"'{provider}' is not configured -- set its API key in backend/.env"
            )
        raise NoVisionProviderAvailableError(
            "No vision AI provider is configured. Set at least one of OPENAI_API_KEY, "
            "ANTHROPIC_API_KEY, or GOOGLE_API_KEY in backend/.env."
        )

    failures: list[str] = []
    for candidate in configured:
        try:
            extra = {"hints": hints} if hints else {}  # only passed when there is something to say
            pins, notes = candidate.extract(image_path, part_number, context_text, **extra)
            return pins, notes, candidate.name
        except VisionProviderError as exc:
            logger.warning("%s failed on %s: %s", candidate.display_name, os.path.basename(image_path), exc)
            failures.append(f"{candidate.display_name} failed ({exc})")
            continue

    raise NoVisionProviderAvailableError(
        f"Every configured vision provider failed for {os.path.basename(image_path)}: "
        + "; ".join(failures)
    )


def extract_pins_from_images(
    image_paths: list[str], part_number: str, context_text: str = "", provider: str | None = None, hints: str = ""
) -> tuple[list[Pin], list[str], dict[str, str]]:
    """
    Run extraction across every uploaded pinout image. Each image
    independently falls back through the provider priority list -- a
    mid-batch rate limit on one image doesn't have to sink the whole
    project, and a later image can succeed on a different provider than
    an earlier one did.

    Returns (deduped_pins, notes, provider_used_by_image) where
    provider_used_by_image maps each image's basename to the provider
    name that actually produced its result.
    """
    all_pins: list[Pin] = []
    all_notes: list[str] = []
    provider_used_by_image: dict[str, str] = {}

    for path in image_paths:
        pins, notes, provider_used = extract_pins_single_image(path, part_number, context_text, provider, hints)
        all_pins.extend(pins)
        provider_used_by_image[os.path.basename(path)] = provider_used
        if notes:
            all_notes.append(f"{os.path.basename(path)}: {notes}")

    return dedupe_pins_keep_highest_confidence(all_pins), all_notes, provider_used_by_image


def complete_text(system: str, user: str, provider: str | None = None) -> tuple[str, str]:
    """Text-only call with the same provider fallback as image extraction.
    Returns (text, provider_name_used)."""
    candidates = _ordered_candidates(provider)
    configured = [p for p in candidates if p.is_configured()]
    if not configured:
        raise NoVisionProviderAvailableError("No AI provider is configured")
    failures: list[str] = []
    for candidate in configured:
        try:
            return candidate.complete_text(system, user), candidate.name
        except VisionProviderError as exc:
            logger.warning("%s text review failed: %s", candidate.display_name, exc)
            failures.append(f"{candidate.display_name} failed ({exc})")
    raise NoVisionProviderAvailableError("Every configured provider failed: " + "; ".join(failures))
