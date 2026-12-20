"""
Vision provider abstraction.

Every AI vision backend (OpenAI, Anthropic, Google) implements this same
tiny interface, so app.services.vision_providers.manager can try them in
priority order and fall back automatically -- e.g. if an OpenAI key runs
out of quota mid-project, the next call transparently retries with Claude
or Gemini instead of failing the whole extraction.

The exception hierarchy is deliberately coarse: the manager only needs to
know "did this provider fail in a way that justifies trying the next one"
(almost always yes) and gets a human-readable reason for the warning log.
Subclasses exist mainly so a provider CAN be precise about auth-vs-quota-
vs-timeout when it's confident, without the manager's fallback logic
depending on getting that classification exactly right -- catching the
base VisionProviderError is always enough to trigger fallback.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.models.domain import Pin


class VisionProviderError(RuntimeError):
    """Base class for all provider failures. The manager catches this
    (and only this) to decide whether to fall back to the next provider."""


class VisionProviderAuthError(VisionProviderError):
    """Missing or invalid API key."""


class VisionProviderQuotaError(VisionProviderError):
    """Rate limit or billing/quota exceeded -- the textbook case for
    fallback, since another provider's quota is completely independent."""


class VisionProviderTimeoutError(VisionProviderError):
    """Request timed out or the connection failed."""


class VisionProviderResponseError(VisionProviderError):
    """The call succeeded but the response couldn't be parsed into pins."""


class VisionProvider(ABC):
    name: str  # short machine id, e.g. "openai" -- used in config/API
    display_name: str  # human label, e.g. "OpenAI GPT-5.2" -- used in UI/warnings

    @abstractmethod
    def is_configured(self) -> bool:
        """True if this provider has the credentials it needs to be tried."""

    @abstractmethod
    def extract(self, image_path: str, part_number: str, context_text: str = "", hints: str = "") -> tuple[list[Pin], str]:
        """Return (pins, notes) for one image. Raise a VisionProviderError
        subclass on any failure -- never return a partial/garbage result."""


    def complete_text(self, system: str, user: str) -> str:
        """Plain text-in/text-out call (no image), used by the self-check reviewer.
        Optional: providers that don't implement it are simply skipped."""
        raise VisionProviderError(f"{self.display_name} does not support text review")


def try_keys(keys: list[str], label: str, call):
    """Run call(api_key) with each key in turn; first success wins, otherwise raise the last error."""
    import logging

    log = logging.getLogger(__name__)
    last: VisionProviderError | None = None
    for index, key in enumerate(keys):
        try:
            return call(key)
        except VisionProviderError as exc:
            log.warning("%s key #%d/%d failed (%s) -- trying next key", label, index + 1, len(keys), exc)
            last = exc
    raise last or VisionProviderError(f"All configured {label} API keys failed")
