"""
Canonical domain model for KiCad Symbol AI.

Zero third-party dependencies (stdlib only) on purpose. This is the single
source of truth for what a "pin" and a "symbol" are; every other layer
(pydantic schemas, DB models, generator, exporter, extraction services)
converts to/from these dataclasses. That keeps the core business logic
(merge, generate, export) unit-testable without a database, a web
framework, or network access.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class PinType(str, Enum):
    """KiCad electrical pin types (subset exposed to the UI)."""

    INPUT = "input"
    OUTPUT = "output"
    BIDIRECTIONAL = "bidirectional"
    TRISTATE = "tri_state"
    PASSIVE = "passive"
    POWER_INPUT = "power_input"
    POWER_OUTPUT = "power_output"
    OPEN_COLLECTOR = "open_collector"
    OPEN_EMITTER = "open_emitter"
    NOT_CONNECTED = "not_connected"
    UNSPECIFIED = "unspecified"

    @classmethod
    def from_loose_string(cls, value: str) -> "PinType":
        """Best-effort mapping from OCR/AI free text to a valid PinType."""
        if not value:
            return cls.UNSPECIFIED
        normalized = value.strip().lower().replace("-", "_").replace(" ", "_").replace("/", "_")
        aliases = {
            "in": cls.INPUT,
            "input": cls.INPUT,
            "out": cls.OUTPUT,
            "output": cls.OUTPUT,
            "io": cls.BIDIRECTIONAL,
            "i_o": cls.BIDIRECTIONAL,
            "bidirectional": cls.BIDIRECTIONAL,
            "bidir": cls.BIDIRECTIONAL,
            "tristate": cls.TRISTATE,
            "tri_state": cls.TRISTATE,
            "passive": cls.PASSIVE,
            "power": cls.POWER_INPUT,
            "power_input": cls.POWER_INPUT,
            "pwr": cls.POWER_INPUT,
            "vcc": cls.POWER_INPUT,
            "vdd": cls.POWER_INPUT,
            "gnd": cls.POWER_INPUT,
            "ground": cls.POWER_INPUT,
            "power_output": cls.POWER_OUTPUT,
            "open_collector": cls.OPEN_COLLECTOR,
            "oc": cls.OPEN_COLLECTOR,
            "open_emitter": cls.OPEN_EMITTER,
            "oe": cls.OPEN_EMITTER,
            "nc": cls.NOT_CONNECTED,
            "not_connected": cls.NOT_CONNECTED,
            "no_connect": cls.NOT_CONNECTED,
        }
        return aliases.get(normalized, cls.UNSPECIFIED)


class PinSide(str, Enum):
    """Which edge of the symbol rectangle the pin is drawn on."""

    LEFT = "left"
    RIGHT = "right"
    TOP = "top"
    BOTTOM = "bottom"


@dataclass
class Pin:
    """A single schematic pin."""

    number: str
    name: str = ""
    type: PinType = PinType.UNSPECIFIED
    side: PinSide = PinSide.LEFT
    # 0-based position along its side, assigned by the layout engine.
    order: int = 0
    # x/y are computed by the generator, in KiCad's mm coordinate space.
    x: float = 0.0
    y: float = 0.0
    length: float = 2.54  # default pin length in mm (100 mil)
    # Extraction provenance/confidence, shown in the verification editor so
    # the user knows what to double check. "vision" covers ALL AI vision
    # providers uniformly (OpenAI/Anthropic/Google) -- which specific
    # provider produced a read is tracked separately in extraction notes,
    # not on the pin itself, since it doesn't change how the pin should be
    # verified.
    source: str = "manual"  # "ocr" | "vision" | "merged" | "manual"
    confidence: float = 1.0
    # 1-based unit (gate/part) this pin is drawn in. Single-unit symbols: always 1.
    unit: int = 1

    def key(self) -> str:
        return self.number.strip().upper()


@dataclass
class Component:
    part_number: str
    reference: str = "U"
    description: str = ""
    footprint: str = ""
    datasheet_url: str = ""
    manufacturer: str = ""


@dataclass
class UnitBody:
    """Body rectangle of one unit, computed by the layout engine (mm)."""

    unit: int
    width: float
    height: float


@dataclass
class SymbolModel:
    """The canonical JSON model described in the project spec."""

    component: Component
    pins: list[Pin] = field(default_factory=list)
    body_width: float = 0.0
    body_height: float = 0.0
    # "number" = pins ordered by pin number; "function" = grouped by function (power, ground,
    # control, buses...) with a blank slot between groups. See symbol_generator.
    layout_mode: str = "number"
    # One entry per unit (1..N), computed by layout_symbol. body_width/body_height mirror unit 1.
    units: list[UnitBody] = field(default_factory=list)

    @property
    def unit_count(self) -> int:
        return max((p.unit for p in self.pins), default=1)

    def pins_in_unit(self, unit: int) -> list[Pin]:
        return [p for p in self.pins if p.unit == unit]

    def unit_body(self, unit: int) -> tuple[float, float]:
        for u in self.units:
            if u.unit == unit:
                return u.width, u.height
        return self.body_width, self.body_height

    def pins_by_side(self, side: PinSide) -> list[Pin]:
        return sorted((p for p in self.pins if p.side == side), key=lambda p: p.order)

    def validate_no_duplicate_numbers(self) -> list[str]:
        """Return a list of human-readable errors, empty if valid."""
        errors: list[str] = []
        seen: dict[str, int] = {}
        for pin in self.pins:
            seen[pin.key()] = seen.get(pin.key(), 0) + 1
        for number, count in seen.items():
            if count > 1:
                errors.append(f"Duplicate pin number '{number}' appears {count} times")
        if not self.pins:
            errors.append("Symbol has no pins")
        return errors

    def to_dict(self) -> dict:
        return {
            "component": self.component.part_number,
            "reference": self.component.reference,
            "description": self.component.description,
            "footprint": self.component.footprint,
            "datasheet_url": self.component.datasheet_url,
            "manufacturer": self.component.manufacturer,
            "body_width": self.body_width,
            "body_height": self.body_height,
            "pins": [
                {
                    "number": p.number,
                    "name": p.name,
                    "type": p.type.value,
                    "side": p.side.value,
                    "order": p.order,
                    "x": p.x,
                    "y": p.y,
                    "length": p.length,
                    "source": p.source,
                    "confidence": p.confidence,
                }
                for p in self.pins
            ],
        }

    @staticmethod
    def from_dict(data: dict) -> "SymbolModel":
        component = Component(
            part_number=data.get("component", ""),
            reference=data.get("reference", "U"),
            description=data.get("description", ""),
            footprint=data.get("footprint", ""),
            datasheet_url=data.get("datasheet_url", ""),
            manufacturer=data.get("manufacturer", ""),
        )
        pins = [
            Pin(
                number=str(p["number"]),
                name=p.get("name", ""),
                type=p["type"]
                if isinstance(p.get("type"), PinType)
                else PinType.from_loose_string(p.get("type", "unspecified")),
                side=PinSide(p.get("side", "left")),
                order=int(p.get("order", 0)),
                x=float(p.get("x", 0.0)),
                y=float(p.get("y", 0.0)),
                length=float(p.get("length", 2.54)),
                source=p.get("source", "manual"),
                confidence=float(p.get("confidence", 1.0)),
            )
            for p in data.get("pins", [])
        ]
        model = SymbolModel(component=component, pins=pins)
        model.body_width = float(data.get("body_width", 0.0))
        model.body_height = float(data.get("body_height", 0.0))
        return model
