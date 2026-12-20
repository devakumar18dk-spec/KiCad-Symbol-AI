"""
EasyEDA Standard Edition schematic-symbol exporter (JSON document).

Output is the EasyEDA "source" document for a schematic symbol, the same shape
EasyEDA / LCSC use internally:

    { "head": {...}, "canvas": "CA~...", "shape": ["R~...", "P~...", ...], "BBox": {...} }

Format facts this module relies on (from EasyEDA's published document-format
docs, https://docs.easyeda.com/en/DocumentFormat/2-EasyEDA-Schematic-File-Format/,
and cross-checked against the open-source easyeda2kicad reader):

  * 1 unit = 1 px = 10 mil = 0.254 mm; the grid is 10 px (2.54 mm); y points DOWN.
  * Rectangle:  R~x~y~rx~ry~width~height~stroke~strokeWidth~strokeStyle~fill~id~locked
  * Pin: seven '^^'-separated parts
        P~show~type~spiceNo~x~y~rotation~id~locked   settings
        x~y                                            pin dot (connection point)
        M x y h|v len~colour                           pin line, starts AT the connection point
        visible~x~y~rot~NAME~anchor~font~size          name
        visible~x~y~rot~NUMBER~anchor~font~size        number
        visible~x~y                                    inverted-pin dot
        visible~path                                   clock marker
  * Pin rotation is offset 180 deg from KiCad's: KiCad LEFT=0 is EasyEDA 180;
    KiCad RIGHT=180 is EasyEDA 0; KiCad TOP=270 is EasyEDA 90; BOTTOM=90 is 270.
  * Electrical types are only 0 undefined, 1 input, 2 output, 3 I/O, 4 power.
  * '~' and '^' are field delimiters, so they are stripped from any text.

The body and pins reuse the canonical layout (symbol_generator.layout_symbol),
re-snapped to the 10 px grid by grid_geometry so every pin end is wireable.
"""

from __future__ import annotations

import json
import re
import uuid

from app.models.domain import Pin, PinSide, PinType, SymbolModel
from app.services.grid_geometry import GRID, grid_aligned_geometry
from app.services.symbol_generator import layout_symbol

MM_PER_PX = 0.254
ORIGIN_X, ORIGIN_Y = 400, 300  # canvas origin EasyEDA uses for new symbols
PIN_LENGTH_PX = 20  # EasyEDA's standard pin length
PIN_LENGTH_MM = PIN_LENGTH_PX * MM_PER_PX  # 5.08 mm, a multiple of the 2.54 grid
EDITOR_VERSION = "6.5.51"
STROKE = "#880000"
FILL = "#FFFFCC"
TEXT_COLOUR = "#000000"
CANVAS = "CA~1200~1200~#FFFFFF~yes~#CCCCCC~10~1200~1200~line~10~pixel~5~400~300"

_TYPE = {
    PinType.INPUT: 1,
    PinType.OUTPUT: 2,
    PinType.BIDIRECTIONAL: 3,
    PinType.TRISTATE: 3,
    PinType.POWER_INPUT: 4,
    PinType.POWER_OUTPUT: 4,
    PinType.OPEN_COLLECTOR: 2,
    PinType.OPEN_EMITTER: 2,
    PinType.PASSIVE: 0,
    PinType.NOT_CONNECTED: 0,
    PinType.UNSPECIFIED: 0,
}

# KiCad-convention side -> EasyEDA rotation (see module docstring).
_ROTATION = {PinSide.LEFT: 180, PinSide.RIGHT: 0, PinSide.TOP: 90, PinSide.BOTTOM: 270}


class EasyedaExportError(ValueError):
    """Raised when the model cannot be exported as a valid EasyEDA symbol."""


def sanitize_name(part_number: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.\-]+", "_", part_number.strip()).strip("_")
    return cleaned or "UNNAMED_PART"


def _text(value: str) -> str:
    """Strip the characters EasyEDA uses as delimiters (and control chars)."""
    return re.sub(r"[~^`\r\n\t]+", "", value).strip()


def _pin_text(raw: str, number: str) -> str:
    """Display name. Active-low names are written with a trailing '#', the
    form EasyEDA users (and converters) recognise. Blank -> pin number."""
    name = _text(raw)
    if not name:
        return _text(f"P{number}")
    if re.match(r"^[/~!]", raw.strip()) or re.search(r"(#|_N|_L|_B)$", name):
        base = re.sub(r"^[/!]", "", name)
        base = re.sub(r"(#|_N|_L|_B)$", "", base) or name
        return f"{base}#"
    return name


def _n(value: float) -> str:
    value = round(value, 2)
    return str(int(value)) if value == int(value) else f"{value:g}"


def _px(x_mm: float, y_mm: float) -> tuple[float, float]:
    """mm (y-up, body at origin) -> EasyEDA px (y-down, origin 400,300)."""
    return ORIGIN_X + x_mm / MM_PER_PX, ORIGIN_Y - y_mm / MM_PER_PX


def _pin_string(pin: Pin, number_index: int, x: float, y: float, shape_id: str) -> str:
    rot = _ROTATION[pin.side]
    L = PIN_LENGTH_PX
    # Edge of the body this pin touches, and which way its line runs.
    if rot == 0:        # right-side pin: line runs -x toward the body
        ex, ey, path = x - L, y, f"M {_n(x)} {_n(y)} h {-L}"
    elif rot == 180:    # left-side pin: line runs +x
        ex, ey, path = x + L, y, f"M {_n(x)} {_n(y)} h {L}"
    elif rot == 90:     # top-side pin: line runs +y (down on screen)
        ex, ey, path = x, y + L, f"M {_n(x)} {_n(y)} v {L}"
    else:               # 270, bottom-side pin: line runs -y
        ex, ey, path = x, y - L, f"M {_n(x)} {_n(y)} v {-L}"

    name = _pin_text(pin.name, pin.number)
    number = _text(pin.number) or str(number_index)

    # Label placement (px). Name sits just inside the body; number sits on
    # the pin line, between the body and the connection point.
    if rot == 0:
        name_f = (ex - 2, y + 3, 0, "end");     num_f = (ex + 5, y - 1, 0, "start")
        dot_xy, clock = (ex + 3, y), f"M {_n(ex)} {_n(y - 3)} L {_n(ex - 3)} {_n(y)} L {_n(ex)} {_n(y + 3)}"
    elif rot == 180:
        name_f = (ex + 2, y + 3, 0, "start");   num_f = (x + 5, y - 1, 0, "start")
        dot_xy, clock = (ex - 3, y), f"M {_n(ex)} {_n(y - 3)} L {_n(ex + 3)} {_n(y)} L {_n(ex)} {_n(y + 3)}"
    elif rot == 90:
        name_f = (x - 3, ey + 2, 90, "start");  num_f = (x - 7, y + 5, 90, "start")
        dot_xy, clock = (x, ey - 3), f"M {_n(x - 3)} {_n(ey)} L {_n(x)} {_n(ey + 3)} L {_n(x + 3)} {_n(ey)}"
    else:
        name_f = (x + 3, ey - 2, 270, "start"); num_f = (x + 7, y - 5, 270, "start")
        dot_xy, clock = (x, ey + 3), f"M {_n(x - 3)} {_n(ey)} L {_n(x)} {_n(ey - 3)} L {_n(x + 3)} {_n(ey)}"

    def label(f, text):
        return f"1~{_n(f[0])}~{_n(f[1])}~{f[2]}~{text}~{f[3]}~~7pt"

    parts = [
        f"P~show~{_TYPE.get(pin.type, 0)}~{_text(pin.number) or number_index}~{_n(x)}~{_n(y)}~{rot}~{shape_id}~0",
        f"{_n(x)}~{_n(y)}",
        f"{path}~{STROKE}",
        label(name_f, name),
        label(num_f, number),
        f"0~{_n(dot_xy[0])}~{_n(dot_xy[1])}",
        f"0~{clock}",
    ]
    return "^^".join(parts)


def generate_easyeda_json(model: SymbolModel, *, layout: bool = True) -> str:
    """Render `model` as the text of an EasyEDA Standard schematic-symbol JSON."""
    if not model.pins:
        raise EasyedaExportError("Symbol has no pins to export")
    errors = model.validate_no_duplicate_numbers()
    if errors:
        raise EasyedaExportError("; ".join(errors))
    if layout:
        layout_symbol(model)
    if model.body_width <= 0 or model.body_height <= 0:
        raise EasyedaExportError("Symbol has no computed body size -- call layout_symbol() before export")

    # EasyEDA symbols have no multi-unit concept, so units are drawn side by side in ONE symbol
    # (each with its own body), left to right in unit order. Single-unit symbols are unchanged.
    unit_numbers = sorted({p.unit for p in model.pins})
    shapes: list[str] = []
    xs: list[float] = []
    ys: list[float] = []
    pin_index = 0
    prev_right = 0.0  # mm: x of the right edge (incl. pins) of the previous unit
    total_pins = len(model.pins)
    for position, unit in enumerate(unit_numbers):
        half_w, half_h, coords = grid_aligned_geometry(model, pin_length=PIN_LENGTH_MM, unit=unit)
        extent = half_w + PIN_LENGTH_MM  # body half width + pin on each side
        centre = 0.0 if position == 0 else prev_right + 2 * GRID + extent  # unit 1 stays centred on the origin
        prev_right = centre + extent

        left, top = _px(centre - half_w, half_h)
        width, height = 2 * half_w / MM_PER_PX, 2 * half_h / MM_PER_PX
        rect_id = "gge1" if position == 0 else f"gge{total_pins + 1 + position}"
        shapes.append(f"R~{_n(left)}~{_n(top)}~0~0~{_n(width)}~{_n(height)}~{STROKE}~1~0~{FILL}~{rect_id}~0")
        xs += [left, left + width]
        ys += [top, top + height]
        for pin in model.pins_in_unit(unit):
            pin_index += 1
            gx, gy = coords[pin.key()]
            x, y = _px(gx + centre, gy)
            shapes.append(_pin_string(pin, pin_index, x, y, f"gge{pin_index + 1}"))
            xs.append(x)
            ys.append(y)

    comp = model.component
    c_para = {
        "pre": f"{(comp.reference or 'U').rstrip('?')}?",
        "name": _text(comp.part_number) or "UNNAMED_PART",
        "package": "",
        "Manufacturer Part": _text(comp.part_number),
    }
    if comp.manufacturer:
        c_para["Manufacturer"] = _text(comp.manufacturer)
    if comp.description:
        c_para["description"] = _text(comp.description)
    if comp.datasheet_url:
        c_para["link"] = comp.datasheet_url.strip()

    pins_signature = "|".join(f"{p.number}:{p.name}:{p.side.value}" for p in model.pins)
    document = {
        "head": {
            "docType": "2",
            "editorVersion": EDITOR_VERSION,
            "newgId": True,
            "c_para": c_para,
            "hasIdFlag": True,
            "x": ORIGIN_X,
            "y": ORIGIN_Y,
            "uuid": uuid.uuid5(uuid.NAMESPACE_URL, f"kicad-symbol-ai/{comp.part_number}/{pins_signature}").hex,
            "importFlag": 0,
            "c_spiceCmd": None,
        },
        "canvas": CANVAS,
        "shape": shapes,
        "BBox": {
            "x": round(min(xs), 2),
            "y": round(min(ys), 2),
            "width": round(max(xs) - min(xs), 2),
            "height": round(max(ys) - min(ys), 2),
        },
        "colors": {},
    }
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"
