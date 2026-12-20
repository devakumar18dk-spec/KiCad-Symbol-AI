"""
Autodesk EAGLE / Fusion Electronics library (.lbr) exporter.

A .lbr is XML. For one part we emit the three things EAGLE needs:
  <symbol>     the schematic drawing (body rectangle + pins)
  <package>    a PLACEHOLDER footprint: one small SMD pad per pin number, in a
               tidy grid. It exists so the pin->pad <connects> are valid and
               the library loads. It is NOT a real land pattern -- replace it
               with the manufacturer's footprint before making a PCB.
  <deviceset>  ties symbol + package together (pin name -> pad number).

Geometry is reused from the canonical layout (symbol_generator.layout_symbol),
so a symbol looks the same in KiCad and EAGLE. Both tools use mm, y-up, and
the same pin-direction convention (a LEFT pin is R0, RIGHT is R180, BOTTOM is
R90, TOP is R270), so pin.x / pin.y / side map straight across.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from app.models.domain import Pin, PinType, SymbolModel
from app.services.grid_geometry import grid_aligned_geometry, grid_up
from app.services.symbol_generator import layout_symbol, pin_angle

EAGLE_VERSION = "9.6.2"
WIRE_WIDTH = 0.254
TEXT_SIZE = 1.778

_DIRECTION = {
    PinType.INPUT: "in",
    PinType.OUTPUT: "out",
    PinType.BIDIRECTIONAL: "io",
    PinType.TRISTATE: "hiz",
    PinType.PASSIVE: "pas",
    PinType.POWER_INPUT: "pwr",
    PinType.POWER_OUTPUT: "out",
    PinType.OPEN_COLLECTOR: "oc",
    PinType.OPEN_EMITTER: "oc",
    PinType.NOT_CONNECTED: "nc",
    PinType.UNSPECIFIED: "io",  # EAGLE's own default direction
}

# EAGLE only has four fixed pin lengths (mm): point 0, short 2.54,
# middle 5.08, long 7.62. Pick the nearest.
_LENGTHS = [(0.0, "point"), (2.54, "short"), (5.08, "middle"), (7.62, "long")]

_LAYERS = [
    (1, "Top", 4), (16, "Bottom", 1), (21, "tPlace", 7), (25, "tNames", 7),
    (27, "tValues", 7), (39, "tKeepout", 7), (51, "tDocu", 7), (91, "Nets", 2), (94, "Symbols", 4),
    (95, "Names", 7), (96, "Values", 7),
]


class EagleExportError(ValueError):
    """Raised when the model cannot be exported as a valid EAGLE library."""


def sanitize_name(part_number: str) -> str:
    """EAGLE symbol/deviceset/package names: letters, digits, _ - . only."""
    cleaned = re.sub(r"[^A-Za-z0-9_.\-]+", "_", part_number.strip()).strip("_")
    return cleaned or "UNNAMED_PART"


def _pin_length_token(length: float) -> str:
    return min(_LENGTHS, key=lambda item: abs(item[0] - length))[1]


def _eagle_pin_name(raw: str, number: str) -> str:
    """EAGLE pin names can't have spaces; '!' starts an overbar (active-low).
    Blank names fall back to the pin number so the pin is still addressable."""
    name = re.sub(r"\s+", "_", raw.strip())
    if not name:
        return f"P{number}"
    if re.match(r"^[/~!]", name) or re.search(r"(#|_N|_L|_B)$", name):
        base = re.sub(r"^[/~!]", "", name)
        base = re.sub(r"(#|_N|_L|_B)$", "", base) or name
        return f"!{base}"
    return name


def _unique_pin_names(pins: list[Pin]) -> dict[str, str]:
    """pin.key() -> EAGLE pin name, unique per symbol. EAGLE requires unique
    names; duplicates (e.g. several GND) become GND@1, GND@2, ..., which
    EAGLE displays as just 'GND'."""
    base = {p.key(): _eagle_pin_name(p.name, p.number) for p in pins}
    counts: dict[str, int] = {}
    for name in base.values():
        counts[name] = counts.get(name, 0) + 1
    seen: dict[str, int] = {}
    result: dict[str, str] = {}
    for pin in pins:
        name = base[pin.key()]
        if counts[name] > 1:
            seen[name] = seen.get(name, 0) + 1
            name = f"{name}@{seen[name]}"
        result[pin.key()] = name
    return result


def _eagle_geometry(model: SymbolModel, unit: int = 1) -> tuple[float, float, dict[str, tuple[float, float]]]:
    """Body half-size and pin-end coordinates on EAGLE's 2.54mm grid (see
    grid_geometry for the why), for one unit."""
    return grid_aligned_geometry(model, unit=unit)


def _num(value: float) -> str:
    return f"{round(value, 4):g}"


def _symbol_element(model: SymbolModel, name: str, pin_names: dict[str, str], unit: int = 1) -> ET.Element:
    half_w, half_h, coords = _eagle_geometry(model, unit)
    symbol = ET.Element("symbol", name=name)
    for x1, y1, x2, y2 in [
        (-half_w, half_h, half_w, half_h),
        (half_w, half_h, half_w, -half_h),
        (half_w, -half_h, -half_w, -half_h),
        (-half_w, -half_h, -half_w, half_h),
    ]:
        ET.SubElement(symbol, "wire", x1=_num(x1), y1=_num(y1), x2=_num(x2), y2=_num(y2),
                      width=_num(WIRE_WIDTH), layer="94")
    ET.SubElement(symbol, "text", x=_num(-half_w), y=_num(half_h + 1.27), size=_num(TEXT_SIZE),
                  layer="95").text = ">NAME"
    ET.SubElement(symbol, "text", x=_num(-half_w), y=_num(-half_h - 3.81), size=_num(TEXT_SIZE),
                  layer="96").text = ">VALUE"
    for pin in model.pins_in_unit(unit):
        attrs = {
            "name": pin_names[pin.key()],
            "x": _num(coords[pin.key()][0]),
            "y": _num(coords[pin.key()][1]),
            "length": _pin_length_token(pin.length),
        }
        direction = _DIRECTION.get(pin.type, "io")
        if direction != "io":  # "io" is EAGLE's default direction, so it is omitted
            attrs["direction"] = direction
        # EAGLE omits attributes that equal their defaults (visible="both",
        # rot="R0"); real EAGLE-written files never contain them, so we match.
        rot = pin_angle(pin)
        if rot:
            attrs["rot"] = f"R{rot}"
        ET.SubElement(symbol, "pin", attrs)
    return symbol


def _package_element(model: SymbolModel, name: str) -> ET.Element:
    """Placeholder footprint: pads in two columns, numbered by pin number."""
    pins = sorted(model.pins, key=lambda p: p.key())
    package = ET.Element("package", name=name)
    ET.SubElement(package, "description").text = (
        "PLACEHOLDER footprint generated by KiCad Symbol AI. Pads only carry pin numbers; "
        "replace with the real package before building a PCB."
    )
    rows = (len(pins) + 1) // 2
    pitch, col_x = 2.54, 3.81
    for index, pin in enumerate(pins):
        column = 0 if index < rows else 1
        row = index if column == 0 else index - rows
        x = -col_x if column == 0 else col_x
        y = ((rows - 1) / 2 - row) * pitch
        ET.SubElement(package, "smd", name=pin.number, x=_num(x), y=_num(y),
                      dx="1.5", dy="0.6", layer="1")
    half_x, half_y = col_x + 1.5, (rows - 1) / 2 * pitch + 1.5
    for x1, y1, x2, y2 in [(-half_x, half_y, half_x, half_y), (half_x, half_y, half_x, -half_y),
                           (half_x, -half_y, -half_x, -half_y), (-half_x, -half_y, -half_x, half_y)]:
        ET.SubElement(package, "wire", x1=_num(x1), y1=_num(y1), x2=_num(x2), y2=_num(y2),
                      width="0.127", layer="21")
    ET.SubElement(package, "text", x=_num(-half_x), y=_num(half_y + 0.5), size="1.27", layer="25").text = ">NAME"
    ET.SubElement(package, "text", x=_num(-half_x), y=_num(-half_y - 1.8), size="1.27", layer="27").text = ">VALUE"
    return package


_EAGLE_LAYER = {"F.SilkS": "21", "F.Fab": "51", "F.CrtYd": "39"}


def footprint_matches(model: SymbolModel, footprint) -> str | None:
    """None when `footprint` can serve `model`; otherwise why it cannot (every pin number needs a pad of that name)."""
    pads = {p.number for p in footprint.pads}
    missing = sorted({p.number for p in model.pins} - pads)
    if missing:
        return "the footprint has no pad for pin(s) " + ", ".join(missing[:8])
    return None


def _package_from_footprint(footprint, name: str) -> ET.Element:
    """A real package built from the generated footprint. KiCad's y axis points down, EAGLE's up, so y is negated."""
    package = ET.Element("package", name=name)
    ET.SubElement(package, "description").text = (
        f"{footprint.description} Generated by KiCad Symbol AI from typical land-pattern values; compare with the "
        "manufacturer's recommended land pattern before ordering boards."
    )
    seen: set[str] = set()
    for pad in footprint.pads:
        if not pad.number or pad.number in seen:  # paste-only apertures (blank/duplicate names) have no EAGLE equivalent
            continue
        seen.add(pad.number)
        x, y = _num(pad.x), _num(-pad.y)
        if pad.kind == "thru_hole":
            shape = {"rect": "square", "oval": "long"}.get(pad.shape, "round")
            ET.SubElement(package, "pad", name=pad.number, x=x, y=y, drill=_num(pad.drill or 0.8),
                          diameter=_num(min(pad.width, pad.height)), shape=shape)
        else:
            roundness = "50" if pad.shape == "roundrect" else ("100" if pad.shape == "oval" else "0")
            attrs = {"name": pad.number, "x": x, "y": y, "dx": _num(pad.width), "dy": _num(pad.height), "layer": "1"}
            if roundness != "0":
                attrs["roundness"] = roundness
            ET.SubElement(package, "smd", attrs)
    for line in footprint.lines:
        layer = _EAGLE_LAYER.get(line.layer)
        if layer:
            ET.SubElement(package, "wire", x1=_num(line.x1), y1=_num(-line.y1), x2=_num(line.x2), y2=_num(-line.y2),
                          width=_num(line.width), layer=layer)
    for circle in footprint.circles:
        layer = _EAGLE_LAYER.get(circle.layer)
        if layer:
            ET.SubElement(package, "circle", x=_num(circle.cx), y=_num(-circle.cy), radius=_num(circle.radius),
                          width=_num(circle.width), layer=layer)
    xmin, ymin, xmax, ymax = footprint.courtyard
    for (ax, ay), (bx, by) in [((xmin, ymin), (xmax, ymin)), ((xmax, ymin), (xmax, ymax)), ((xmax, ymax), (xmin, ymax)), ((xmin, ymax), (xmin, ymin))]:
        ET.SubElement(package, "wire", x1=_num(ax), y1=_num(-ay), x2=_num(bx), y2=_num(-by), width="0.05", layer="39")
    ET.SubElement(package, "text", x=_num(xmin), y=_num(-ymin + 0.5), size="1.27", layer="25").text = ">NAME"
    ET.SubElement(package, "text", x=_num(xmin), y=_num(-ymax - 1.8), size="1.27", layer="27").text = ">VALUE"
    return package


def generate_eagle_lbr(model: SymbolModel, *, layout: bool = True, footprint=None) -> str:
    """Render `model` as the full text of an EAGLE .lbr library. With `footprint` (a footprint_generator.Footprint
    whose pads cover every pin number) the package is the real land pattern; otherwise the placeholder."""
    if not model.pins:
        raise EagleExportError("Symbol has no pins to export")
    errors = model.validate_no_duplicate_numbers()
    if errors:
        raise EagleExportError("; ".join(errors))
    if layout:
        layout_symbol(model)
    if model.body_width <= 0 or model.body_height <= 0:
        raise EagleExportError("Symbol has no computed body size -- call layout_symbol() before export")

    name = sanitize_name(model.component.part_number)
    unit_numbers = sorted({p.unit for p in model.pins})
    multi = len(unit_numbers) > 1
    # EAGLE needs unique pin names per SYMBOL; each unit is its own symbol/gate.
    pin_names: dict[int, dict[str, str]] = {u: _unique_pin_names(model.pins_in_unit(u)) for u in unit_numbers}
    symbol_names = {u: (f"{name}_{u}" if multi else name) for u in unit_numbers}
    gate_names = {u: f"G${u}" for u in unit_numbers}

    eagle = ET.Element("eagle", version=EAGLE_VERSION)
    drawing = ET.SubElement(eagle, "drawing")
    settings = ET.SubElement(drawing, "settings")
    ET.SubElement(settings, "setting", alwaysvectorfont="no")
    ET.SubElement(settings, "setting", verticaltext="up")
    ET.SubElement(drawing, "grid", distance="0.1", unitdist="inch", unit="inch", style="lines",
                  multiple="1", display="no", altdistance="0.01", altunitdist="inch", altunit="inch")
    layers = ET.SubElement(drawing, "layers")
    for number, layer_name, color in _LAYERS:
        ET.SubElement(layers, "layer", number=str(number), name=layer_name, color=str(color),
                      fill="1", visible="yes", active="yes")

    library = ET.SubElement(drawing, "library")
    ET.SubElement(library, "description").text = (
        f"{model.component.part_number} generated by KiCad Symbol AI"
    )
    packages = ET.SubElement(library, "packages")
    why_not = footprint_matches(model, footprint) if footprint is not None else None
    if footprint is not None and why_not is None:
        packages.append(_package_from_footprint(footprint, name))
    else:
        package = _package_element(model, name)
        if why_not:
            package.find("description").text += f" (The chosen footprint was not used: {why_not}.)"
        packages.append(package)
    symbols = ET.SubElement(library, "symbols")
    for u in unit_numbers:
        symbols.append(_symbol_element(model, symbol_names[u], pin_names[u], u))

    devicesets = ET.SubElement(library, "devicesets")
    deviceset = ET.SubElement(devicesets, "deviceset", name=name, prefix=model.component.reference or "U")
    ET.SubElement(deviceset, "description").text = model.component.description or ""
    gates = ET.SubElement(deviceset, "gates")
    gate_y = 0.0
    for u in unit_numbers:
        attrs = {"name": gate_names[u], "symbol": symbol_names[u], "x": "0", "y": _num(gate_y)}
        pins_u = model.pins_in_unit(u)
        if multi and all(p.type in (PinType.POWER_INPUT, PinType.POWER_OUTPUT) for p in pins_u):
            attrs["addlevel"] = "request"  # a power-only unit is added on request, like EAGLE's own libraries
        ET.SubElement(gates, "gate", attrs)
        gate_y -= grid_up(model.unit_body(u)[1]) + 5.08  # stack gates in the device-set preview
    devices = ET.SubElement(deviceset, "devices")
    device = ET.SubElement(devices, "device", name="", package=name)
    connects = ET.SubElement(device, "connects")
    for u in unit_numbers:
        for pin in model.pins_in_unit(u):
            ET.SubElement(connects, "connect", gate=gate_names[u], pin=pin_names[u][pin.key()], pad=pin.number)
    technologies = ET.SubElement(device, "technologies")
    ET.SubElement(technologies, "technology", name="")

    ET.indent(eagle, space="  ")
    body = ET.tostring(eagle, encoding="unicode")
    return '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE eagle SYSTEM "eagle.dtd">\n' + body + "\n"
