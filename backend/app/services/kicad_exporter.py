"""
KiCad symbol (.kicad_sym) exporter.

Produces the S-expression file format used by KiCad 6/7/8's symbol
libraries. A single-unit symbol is split into two nested sub-symbols --
  "<name>_0_1"  holds the shared graphics (the body rectangle)
  "<name>_1_1"  holds unit 1's pins
This is exactly the pattern KiCad's own Symbol Editor emits for a new,
single-unit, non-alternate (no De Morgan) symbol.
"""

from __future__ import annotations

import re
from datetime import date

from app.models.domain import Pin, PinType, SymbolModel
from app.services.symbol_generator import layout_symbol, pin_angle

KICAD_VERSION = 20211014  # KiCad 6 file format -- forward-compatible with 7/8
FONT_SIZE = 1.27  # mm, KiCad's default pin/property text size
STROKE_WIDTH = 0.254

_PIN_TYPE_TOKENS = {
    PinType.INPUT: "input",
    PinType.OUTPUT: "output",
    PinType.BIDIRECTIONAL: "bidirectional",
    PinType.TRISTATE: "tri_state",
    PinType.PASSIVE: "passive",
    PinType.POWER_INPUT: "power_in",
    PinType.POWER_OUTPUT: "power_out",
    PinType.OPEN_COLLECTOR: "open_collector",
    PinType.OPEN_EMITTER: "open_emitter",
    PinType.NOT_CONNECTED: "no_connect",
    PinType.UNSPECIFIED: "unspecified",
}


class KiCadExportError(ValueError):
    """Raised when the model cannot be exported as a valid symbol."""


def sanitize_lib_id(part_number: str) -> str:
    """KiCad lib IDs can't contain ':' (library:symbol separator) or
    whitespace/newlines. Keep it human-readable but safe."""
    cleaned = re.sub(r"[^A-Za-z0-9_.\-]+", "_", part_number.strip()).strip("_")
    return cleaned or "UNNAMED_PART"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _format_pin_display_name(raw_name: str) -> str:
    """
    Cosmetic only -- never mutates the stored model. If the pin name looks
    active-low (trailing '#', leading '/', leading '~', trailing
    '_N'/'_L'/'_B'), render it with KiCad's overbar syntax so it displays
    the way it would on the datasheet.
    """
    name = raw_name.strip()
    if not name:
        return "~"
    looks_active_low = bool(re.match(r"^[/~!]", name) or re.search(r"(#|_N|_L|_B)$", name))
    if not looks_active_low:
        return name
    base = re.sub(r"^[/~!]", "", name)
    base = re.sub(r"(#|_N|_L|_B)$", "", base)
    base = base or name
    return f"~{{{base}}}"


def _property_block(name: str, value: str, prop_id: int, x: float, y: float, hidden: bool) -> str:
    hide = " hide" if hidden else ""
    return (
        f'\t\t(property "{_escape(name)}" "{_escape(value)}" (id {prop_id}) (at {x:g} {y:g} 0)\n'
        f"\t\t\t(effects (font (size {FONT_SIZE} {FONT_SIZE})){hide})\n"
        f"\t\t)"
    )


def _pin_block(pin: Pin) -> str:
    kicad_type = _PIN_TYPE_TOKENS.get(pin.type, "unspecified")
    display_name = _format_pin_display_name(pin.name)
    angle = pin_angle(pin)
    return (
        f"\t\t\t(pin {kicad_type} line (at {pin.x:g} {pin.y:g} {angle}) (length {pin.length:g})\n"
        f'\t\t\t\t(name "{_escape(display_name)}" (effects (font (size {FONT_SIZE} {FONT_SIZE}))))\n'
        f'\t\t\t\t(number "{_escape(pin.number)}" (effects (font (size {FONT_SIZE} {FONT_SIZE}))))\n'
        f"\t\t\t)"
    )


def _rectangle_block(width: float, height: float) -> str:
    half_w, half_h = width / 2, height / 2
    return (
        f"\t\t\t(rectangle (start {-half_w:g} {half_h:g}) (end {half_w:g} {-half_h:g})\n"
        f"\t\t\t\t(stroke (width {STROKE_WIDTH}) (type default))\n"
        f"\t\t\t\t(fill (type background))\n"
        f"\t\t\t)"
    )


def generate_kicad_sym(model: SymbolModel, *, layout: bool = True) -> str:
    """Render `model` to the full text contents of a .kicad_sym file.
    Raises KiCadExportError if the model isn't exportable (duplicate pin
    numbers, no pins) so callers never write a file that fails in KiCad."""
    errors = model.validate_no_duplicate_numbers()
    if errors:
        raise KiCadExportError("; ".join(errors))

    if layout:
        layout_symbol(model)

    if model.body_width <= 0 or model.body_height <= 0:
        raise KiCadExportError("Symbol has no computed body size -- call layout_symbol() before export")

    lib_id = sanitize_lib_id(model.component.part_number)
    half_w = model.body_width / 2
    half_h = model.body_height / 2
    ref_y = half_h + 2.54
    value_y = -(half_h + 2.54)

    properties = [
        _property_block("Reference", model.component.reference or "U", 0, 0, ref_y, hidden=False),
        _property_block("Value", model.component.part_number, 1, 0, value_y, hidden=False),
        _property_block("Footprint", model.component.footprint, 2, 0, 0, hidden=True),
        _property_block("Datasheet", model.component.datasheet_url, 3, 0, 0, hidden=True),
        _property_block("Description", model.component.description, 4, 0, 0, hidden=True),
    ]
    if model.component.manufacturer:
        properties.append(_property_block("Manufacturer", model.component.manufacturer, 5, 0, 0, hidden=True))

    unit_numbers = sorted({p.unit for p in model.pins})
    unit_blocks = []
    for unit in unit_numbers:
        unit_w, unit_h = model.unit_body(unit)
        pin_blocks = "\n".join(_pin_block(p) for p in model.pins_in_unit(unit))
        rect = _rectangle_block(unit_w, unit_h)
        if len(unit_numbers) == 1:
            # single unit: shared graphics in "_0_1", pins in "_1_1" (what KiCad's own editor writes)
            unit_blocks.append(f'\t\t(symbol "{lib_id}_0_1"\n{rect}\n\t\t)')
            unit_blocks.append(f'\t\t(symbol "{lib_id}_1_1"\n{pin_blocks}\n\t\t)')
        else:
            # several units: each has its own body, so graphics live inside "_<n>_1" with its pins
            unit_blocks.append(f'\t\t(symbol "{lib_id}_{unit}_1"\n{rect}\n{pin_blocks}\n\t\t)')

    lines = [
        "(kicad_symbol_lib",
        f"\t(version {KICAD_VERSION})",
        '\t(generator "kicad_symbol_ai")',
        f'\t(symbol "{lib_id}" (in_bom yes) (on_board yes)',
        "\n".join(properties),
        *unit_blocks,
        "\t)",
        ")",
        "",
    ]
    return "\n".join(lines)


def export_to_file(model: SymbolModel, output_path: str) -> str:
    content = generate_kicad_sym(model)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(content)
    return output_path


def generation_metadata() -> dict:
    return {"generator": "kicad_symbol_ai", "generated_on": date.today().isoformat()}
