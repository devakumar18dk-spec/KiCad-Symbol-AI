"""
Shared geometry helper for exporters whose tools want symbols on a coarser
grid than KiCad.

symbol_generator.layout_symbol() places pins on KiCad's 1.27mm half-grid. EAGLE
(0.1") and EasyEDA (10px = 2.54mm) want every pin END on a 2.54mm grid or
wires can't land on it. grid_aligned_geometry() grows the body symmetrically
to the next full grid step and shifts the pins to match.
"""

from __future__ import annotations

from app.models.domain import SymbolModel

GRID = 2.54


def grid_up(value: float, grid: float = GRID) -> float:
    return round(-(-value // grid) * grid, 4)


def grid_aligned_geometry(
    model: SymbolModel, pin_length: float | None = None, unit: int = 1
) -> tuple[float, float, dict[str, tuple[float, float]]]:
    """Return (half_width, half_height, {pin.key(): (x, y)}) in mm, y-up, body
    centred on the origin, for one unit (default: unit 1, i.e. the whole symbol
    when it has a single unit). `pin_length` overrides each pin's own length (the
    outer end then sits exactly `pin_length` outside the body edge)."""
    body_w, body_h = model.unit_body(unit)
    half_w, half_h = body_w / 2, body_h / 2
    new_w, new_h = grid_up(half_w), grid_up(half_h)
    dw, dh = new_w - half_w, new_h - half_h
    coords: dict[str, tuple[float, float]] = {}
    for pin in model.pins_in_unit(unit):
        length = pin.length if pin_length is None else pin_length
        side = pin.side.value
        if side == "left":
            x, y = -(new_w + length), pin.y + dh
        elif side == "right":
            x, y = new_w + length, pin.y + dh
        elif side == "top":
            x, y = pin.x, new_h + length     # top/bottom pins are centred on the body, so growing it symmetrically moves nothing
        else:
            x, y = pin.x, -(new_h + length)
        coords[pin.key()] = (round(x, 4), round(y, 4))
    return new_w, new_h, coords
