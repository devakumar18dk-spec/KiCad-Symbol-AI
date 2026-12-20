"""
Symbol layout engine.

Takes a SymbolModel where pins have (number, name, type, side) and computes:
  - a stable `order` for pins that don't already have a unique one per side
  - x/y coordinates for every pin (KiCad "at" convention: the coordinate is
    the OUTER end of the pin -- where a wire attaches -- not the end that
    touches the body)
  - body_width / body_height for the symbol's bounding rectangle

All units are millimetres, snapped to the KiCad 100 mil (2.54mm) grid by
default so pins line up with wires without any manual nudging.
"""

from __future__ import annotations

import math
import re
from typing import Iterable

from app.models.domain import Pin, PinSide, PinType, SymbolModel, UnitBody

DEFAULT_SPACING = 2.54  # 100 mil grid, KiCad's default
DEFAULT_PIN_LENGTH = 2.54
MIN_BODY_WIDTH = 5.08
CHAR_WIDTH_ESTIMATE = 1.05  # mm, rough width of one character at 1.27mm font


def _natural_sort_key(value: str):
    """Sort '2' before '10', and 'A1' before 'A10' -- natural, not lexical."""
    parts = re.split(r"(\d+)", value)
    return [int(p) if p.isdigit() else p.lower() for p in parts]


def infer_side_from_pin(pin: Pin) -> PinSide:
    """
    Best-effort default placement when extraction didn't supply a side.
    Mirrors common schematic convention: power rails on top/bottom,
    signal flow left-to-right.
    """
    name_upper = pin.name.strip().upper()
    is_ground = name_upper in {"GND", "VSS", "AGND", "DGND", "VEE"} or name_upper.startswith(
        ("GND", "VSS")
    )

    if pin.type == PinType.POWER_INPUT:
        return PinSide.BOTTOM if is_ground else PinSide.TOP
    if pin.type == PinType.POWER_OUTPUT:
        return PinSide.TOP
    if pin.type == PinType.OUTPUT:
        return PinSide.RIGHT
    if pin.type in (PinType.BIDIRECTIONAL, PinType.TRISTATE, PinType.OPEN_COLLECTOR, PinType.OPEN_EMITTER):
        return PinSide.RIGHT
    if pin.type == PinType.NOT_CONNECTED:
        return PinSide.RIGHT
    return PinSide.LEFT


def _assign_orders(pins: list[Pin]) -> None:
    """Give every pin a unique, sensible `order` within its side, in place."""
    by_side: dict[PinSide, list[Pin]] = {side: [] for side in PinSide}
    for pin in pins:
        by_side[pin.side].append(pin)

    for side_pins in by_side.values():
        orders = [p.order for p in side_pins]
        has_valid_explicit_orders = len(orders) > 0 and len(set(orders)) == len(orders)
        if has_valid_explicit_orders:
            # respect explicit ordering (e.g. user drag-reordered in the editor), but close any
            # gaps (a pin was removed / moved to another unit) so no pin ends up outside the body
            if sorted(orders) != list(range(len(orders))):
                for index, pin in enumerate(sorted(side_pins, key=lambda p: p.order)):
                    pin.order = index
            continue
        side_pins.sort(key=lambda p: _natural_sort_key(p.number))
        for index, pin in enumerate(side_pins):
            pin.order = index


def _pin_angle(side: PinSide) -> int:
    return {PinSide.LEFT: 0, PinSide.RIGHT: 180, PinSide.BOTTOM: 90, PinSide.TOP: 270}[side]


def _clean(value: float) -> float:
    """Round away float noise (e.g. -1.77e-15 for a pin that should sit at 0) so
    exported files never contain scientific notation or off-grid fuzz. Keep in
    sync with `clean()` in frontend/lib/layout.ts."""
    return round(value, 4) + 0.0  # `+ 0.0` turns -0.0 into 0.0


def _snap_up(value: float, grid: float) -> float:
    return _clean(math.ceil(value / grid) * grid)


# ---------------------------------------------------------------------------
# Smart grouping ("function" layout mode).  Keep in sync with classifyPin /
# functionOrder / slotsForSide in frontend/lib/layout.ts -- the frontend
# mirrors this layout, so keep the two in sync.
# ---------------------------------------------------------------------------
CLASS_POWER, CLASS_GROUND, CLASS_CONTROL, CLASS_BUS, CLASS_OTHER, CLASS_NC = 0, 1, 2, 3, 4, 5
GROUP_LABELS = {CLASS_POWER: "power", CLASS_GROUND: "ground", CLASS_CONTROL: "control",
                CLASS_BUS: "bus", CLASS_OTHER: "signals", CLASS_NC: "no-connect"}

_NC_RE = re.compile(r"^N\.?C\.?\d*$")
_GROUND_RE = re.compile(r"^(?:A|D|P)?(?:GND|VSS|VEE)[A-Z]?\d*$")
_POWER_RE = re.compile(r"^(?:A|D|P)?(?:VCC|VDD|VBAT|VBUS|VIN|VOUT|VREF|VPP)[A-Z]?\d*$")
_CONTROL_RE = re.compile(
    r"^(?:CLK|CLOCK|XTAL|EXTAL|OSC|CS|CE|OE|WE|SHDN|STBY|BOOT)\d*$|^(?:RESET|RST|NRST|MCLR|EN|ENABLE|CSB|WP|HOLD|INT|IRQ)$"
)
_BUS_RE = re.compile(r"^([A-Z]+)(\d+)$")


def _base_name(name: str) -> str:
    """'~RESET', 'PA0/ADC0', ' vcc ' -> 'RESET', 'PA0', 'VCC'."""
    first = re.split(r"[/\s,;|]+", name.strip().upper())[0] if name.strip() else ""
    return first.strip("~#{}")


def classify_pin(pin: Pin) -> tuple[int, str]:
    """(class, bus_prefix). Class decides group order; bus_prefix is only set for CLASS_BUS
    candidates (function_order demotes a lone bus pin to CLASS_OTHER)."""
    base = _base_name(pin.name)
    if pin.type == PinType.NOT_CONNECTED or _NC_RE.match(base):
        return CLASS_NC, ""
    if _GROUND_RE.match(base):
        return CLASS_GROUND, ""
    if pin.type in (PinType.POWER_INPUT, PinType.POWER_OUTPUT) or _POWER_RE.match(base):
        return CLASS_POWER, ""
    if _CONTROL_RE.match(base):
        return CLASS_CONTROL, ""
    m = _BUS_RE.match(base)
    if m:
        return CLASS_BUS, m.group(1)
    return CLASS_OTHER, ""


def _bus_index(pin: Pin) -> int:
    m = _BUS_RE.match(_base_name(pin.name))
    return int(m.group(2)) if m else 0


def function_order(side_pins: list[Pin]) -> list[tuple[Pin, tuple[int, str]]]:
    """Sort one side's pins into function groups. Returns [(pin, group_id)] in final order,
    group_id = (class, bus_prefix). A bus prefix needs >= 2 pins on this side to count as a
    bus; a lone one is treated as a plain signal."""
    cls = {id(p): classify_pin(p) for p in side_pins}
    prefix_count: dict[str, int] = {}
    for p in side_pins:
        c, prefix = cls[id(p)]
        if c == CLASS_BUS:
            prefix_count[prefix] = prefix_count.get(prefix, 0) + 1
    for p in side_pins:
        c, prefix = cls[id(p)]
        if c == CLASS_BUS and prefix_count[prefix] < 2:
            cls[id(p)] = (CLASS_OTHER, "")

    first_number: dict[str, list] = {}  # bus prefix -> natural key of its lowest pin number
    for p in side_pins:
        c, prefix = cls[id(p)]
        if c == CLASS_BUS:
            k = _natural_sort_key(p.number)
            if prefix not in first_number or k < first_number[prefix]:
                first_number[prefix] = k

    def key(p: Pin):
        c, prefix = cls[id(p)]
        if c == CLASS_BUS:
            return (c, first_number[prefix], prefix, _bus_index(p), _natural_sort_key(p.number))
        return (c, [], "", 0, _natural_sort_key(p.number))

    return [(p, cls[id(p)]) for p in sorted(side_pins, key=key)]


def _slots_for_side(pins: list[Pin], slots: dict[int, int]) -> int:
    """Function mode, one side: set `order` (contiguous 0..n-1 in final order) and record each
    pin's grid slot (position incl. blank gap slots) in `slots` keyed by id(pin).
    Returns the number of slots used."""
    slot, prev = 0, None
    for index, (pin, group) in enumerate(function_order(pins)):
        if prev is not None and group != prev:
            slot += 1  # one empty grid step between groups
        pin.order = index
        slots[id(pin)] = slot
        slot += 1
        prev = group
    return slot


def _normalize_units(pins: list[Pin]) -> list[int]:
    """Renumber units to 1..N (keeping their relative order) so there are never empty units
    in the middle. Returns the list of unit numbers, in place on the pins."""
    used = sorted({max(1, p.unit) for p in pins}) or [1]
    remap = {u: i + 1 for i, u in enumerate(used)}
    for p in pins:
        p.unit = remap[max(1, p.unit)]
    return list(range(1, len(used) + 1))


def layout_symbol(model: SymbolModel, spacing: float = DEFAULT_SPACING, reset_order: bool = False) -> SymbolModel:
    """Compute x/y for every pin and each unit's body width/height. Mutates and
    returns the same model for convenience.

    Every unit (pin.unit) is laid out independently around its own origin, exactly like a
    single-unit symbol. model.units gets one body per unit; body_width/body_height mirror unit 1.

    model.layout_mode == "number": pins ordered by pin number (explicit unique orders kept,
        unless reset_order=True, which re-sorts every side by number).
    model.layout_mode == "function": each side is grouped by function with a blank slot
        between groups (orders are always recomputed). Sides are never changed."""
    unit_numbers = _normalize_units(model.pins)
    model.units = []
    for unit in unit_numbers:
        width, height = _layout_unit([p for p in model.pins if p.unit == unit], model.layout_mode, spacing, reset_order)
        model.units.append(UnitBody(unit, width, height))
    model.body_width, model.body_height = model.units[0].width, model.units[0].height
    return model


def _layout_unit(pins: list[Pin], layout_mode: str, spacing: float, reset_order: bool) -> tuple[float, float]:
    """Lay out one unit's pins; returns (body_width, body_height)."""
    if not pins:
        return MIN_BODY_WIDTH, spacing * 2

    function_mode = layout_mode == "function"
    if reset_order and not function_mode:
        for pin in pins:  # duplicate orders make _assign_orders re-sort by number
            pin.order = 0
    _assign_orders(pins)

    slots: dict[int, int] = {}  # id(pin) -> grid slot; empty in number mode (slot == order)
    slot_count: dict[PinSide, int] = {}
    if function_mode:
        for side in PinSide:
            slot_count[side] = _slots_for_side([p for p in pins if p.side == side], slots)

    def by_side(side: PinSide) -> list[Pin]:
        return sorted((p for p in pins if p.side == side), key=lambda p: p.order)

    left, right, top, bottom = by_side(PinSide.LEFT), by_side(PinSide.RIGHT), by_side(PinSide.TOP), by_side(PinSide.BOTTOM)

    if function_mode:
        vertical_slots = max(slot_count[PinSide.LEFT], slot_count[PinSide.RIGHT], 1)
        horizontal_slots = max(slot_count[PinSide.TOP], slot_count[PinSide.BOTTOM], 1)
    else:
        vertical_slots = max(len(left), len(right), 1)
        horizontal_slots = max(len(top), len(bottom), 1)

    body_height = (vertical_slots - 1) * spacing + 2 * spacing
    body_width = (horizontal_slots - 1) * spacing + 2 * spacing

    longest_left_name = max((len(p.name) for p in left), default=0)
    longest_right_name = max((len(p.name) for p in right), default=0)
    name_driven_width = (longest_left_name + longest_right_name) * CHAR_WIDTH_ESTIMATE + spacing
    body_width = max(body_width, name_driven_width, MIN_BODY_WIDTH)

    # Snap to TWO grid steps so half_w / half_h are whole steps: every pin end then lands on the 100 mil grid
    # (KLC S4.1). One step would leave pins on odd half-steps for some pin counts (6.35 mm, 3.81 mm ...).
    body_width = _snap_up(body_width, 2 * spacing)
    body_height = _snap_up(body_height, 2 * spacing)

    half_w = body_width / 2
    half_h = body_height / 2

    _place_vertical_side(left, half_w, half_h, spacing, pointing_x=-1, slots=slots)
    _place_vertical_side(right, half_w, half_h, spacing, pointing_x=1, slots=slots)
    _place_horizontal_side(top, half_w, half_h, spacing, pointing_y=1, slots=slots)
    _place_horizontal_side(bottom, half_w, half_h, spacing, pointing_y=-1, slots=slots)
    return body_width, body_height


def _place_vertical_side(pins: Iterable[Pin], half_w: float, half_h: float, spacing: float, pointing_x: int, slots: dict[int, int]) -> None:
    pins = list(pins)
    if not pins:
        return
    top_y = half_h - spacing
    for pin in pins:
        pin.side = PinSide.LEFT if pointing_x < 0 else PinSide.RIGHT
        pin.length = DEFAULT_PIN_LENGTH
        pin.y = _clean(top_y - slots.get(id(pin), pin.order) * spacing)
        pin.x = _clean(pointing_x * (half_w + pin.length))


def _place_horizontal_side(pins: Iterable[Pin], half_w: float, half_h: float, spacing: float, pointing_y: int, slots: dict[int, int]) -> None:
    pins = list(pins)
    if not pins:
        return
    # Centre the group on the body (a lone VCC/GND pin sits in the middle, as in every schematic library) instead of
    # starting at the left edge, where its name collided with the left-hand pin names. Keep in sync with layout.ts.
    used = [slots.get(id(pin), pin.order) for pin in pins]
    centre = math.floor((min(used) + max(used)) / 2 + 0.5)
    for pin in pins:
        pin.side = PinSide.TOP if pointing_y > 0 else PinSide.BOTTOM
        pin.length = DEFAULT_PIN_LENGTH
        pin.x = _clean((slots.get(id(pin), pin.order) - centre) * spacing)
        pin.y = _clean(pointing_y * (half_h + pin.length))


def pin_angle(pin: Pin) -> int:
    """Public accessor used by the exporter."""
    return _pin_angle(pin.side)
