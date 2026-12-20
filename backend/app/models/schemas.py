"""
API-layer schemas (pydantic).

These mirror the canonical JSON shape from the project spec exactly:
    {"component": "...", "reference": "U", "pins": [...]}

Kept separate from app.models.domain (plain dataclasses) on purpose: the
domain module has zero dependencies and is what the service layer/tests
use, while these schemas are what FastAPI validates requests/responses
against. `PinSchema.to_domain()` / `SymbolSchema.to_domain()` (and the
matching `from_domain` classmethods) are the only place the two meet.
"""

from __future__ import annotations

from typing import Literal

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models.db_models import ProjectStatus
from app.models.domain import Component, Pin, PinSide, PinType, SymbolModel, UnitBody


class PinSchema(BaseModel):
    number: str
    name: str = ""
    type: PinType = PinType.UNSPECIFIED
    side: PinSide = PinSide.LEFT
    order: int = 0
    x: float = 0.0
    y: float = 0.0
    length: float = 2.54
    source: str = "manual"
    confidence: float = 1.0
    unit: int = Field(default=1, ge=1, le=64)

    @field_validator("number")
    @classmethod
    def number_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Pin number cannot be blank")
        return v.strip()

    def to_domain(self) -> Pin:
        return Pin(
            number=self.number, name=self.name, type=self.type, side=self.side,
            order=self.order, x=self.x, y=self.y, length=self.length,
            source=self.source, confidence=self.confidence, unit=self.unit,
        )

    @classmethod
    def from_domain(cls, pin: Pin) -> "PinSchema":
        return cls(
            number=pin.number, name=pin.name, type=pin.type, side=pin.side,
            order=pin.order, x=pin.x, y=pin.y, length=pin.length,
            source=pin.source, confidence=pin.confidence, unit=pin.unit,
        )


class UnitSchema(BaseModel):
    unit: int = Field(ge=1, le=64)
    width: float = 0.0
    height: float = 0.0


class SymbolSchema(BaseModel):
    component: str
    reference: str = "U"
    description: str = ""
    footprint: str = ""
    datasheet_url: str = ""
    manufacturer: str = ""
    pins: list[PinSchema] = Field(default_factory=list)
    body_width: float = 0.0
    body_height: float = 0.0
    layout_mode: Literal["number", "function"] = "number"
    units: list[UnitSchema] = Field(default_factory=list)  # computed by layout; one per unit

    def to_domain(self) -> SymbolModel:
        model = SymbolModel(
            component=Component(
                part_number=self.component, reference=self.reference,
                description=self.description, footprint=self.footprint,
                datasheet_url=self.datasheet_url, manufacturer=self.manufacturer,
            ),
            pins=[p.to_domain() for p in self.pins],
        )
        model.body_width = self.body_width
        model.body_height = self.body_height
        model.layout_mode = self.layout_mode
        model.units = [UnitBody(u.unit, u.width, u.height) for u in self.units]
        return model

    @classmethod
    def from_domain(cls, model: SymbolModel) -> "SymbolSchema":
        return cls(
            component=model.component.part_number,
            reference=model.component.reference,
            description=model.component.description,
            footprint=model.component.footprint,
            datasheet_url=model.component.datasheet_url,
            manufacturer=model.component.manufacturer,
            pins=[PinSchema.from_domain(p) for p in model.pins],
            body_width=model.body_width,
            body_height=model.body_height,
            layout_mode=model.layout_mode if model.layout_mode in ("number", "function") else "number",
            units=[UnitSchema(unit=u.unit, width=u.width, height=u.height) for u in model.units],
        )


class ProjectSchema(BaseModel):
    id: str
    part_number: str
    reference: str
    status: ProjectStatus
    has_datasheet: bool
    image_count: int
    warnings: list[str] = Field(default_factory=list)
    provider_usage: dict[str, str] = Field(default_factory=dict)
    extraction_stats: dict = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class UploadResponse(BaseModel):
    project: ProjectSchema
    message: str


class ExtractRequest(BaseModel):
    # None (default) = try providers in the configured priority order with
    # automatic fallback. Set to "openai"/"anthropic"/"google" to force one
    # specific provider (no fallback if it fails).
    provider: str | None = None


class ExtractionResponse(BaseModel):
    symbol: SymbolSchema
    warnings: list[str]
    stats: dict
    provider_usage: dict[str, str]


class UpdateSymbolRequest(BaseModel):
    symbol: SymbolSchema
    relayout: bool = Field(
        default=True,
        description="If true, recompute pin x/y and body size from side/order "
        "before saving (almost always what you want after an edit).",
    )
    reset_order: bool = Field(
        default=False,
        description="If true, forget existing pin order and re-sort every side by pin number "
        "(use when switching the layout back from 'function' to 'number').",
    )


class ExportResponse(BaseModel):
    filename: str
    download_url: str
    pin_count: int
    kicad_sym_text: str


class ProviderStatusSchema(BaseModel):
    name: str
    display_name: str
    configured: bool


class ErrorResponse(BaseModel):
    detail: str
