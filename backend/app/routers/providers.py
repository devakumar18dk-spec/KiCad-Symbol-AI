"""Exposes which vision AI providers are configured, so the frontend can
build a picker (and grey out providers with no API key) instead of the
user discovering it only after a failed extraction."""

from __future__ import annotations

from fastapi import APIRouter

from app.models.schemas import ProviderStatusSchema
from app.services.vision_providers.manager import provider_status

router = APIRouter(prefix="/api/providers", tags=["providers"])


@router.get("", response_model=list[ProviderStatusSchema])
def list_providers() -> list[ProviderStatusSchema]:
    return [ProviderStatusSchema(**p) for p in provider_status()]
