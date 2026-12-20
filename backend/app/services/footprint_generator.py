"""
Parametric PCB footprint generator -> KiCad 6/7/8 ``.kicad_mod``.

Families: ``dip``, ``soic``, ``ssop``, ``tssop``, ``msop``, ``sot23``, ``qfp``, ``qfn``, ``dfn``, ``chip``,
``diode``, ``power``, ``header``.

Pads for the gull-wing (SOIC/SSOP/TSSOP/MSOP/QFP), no-lead (QFN/DFN) and chip (R/C/L) families are *calculated*
with the IPC-7351B equations (``ipc7351.py``) from toleranced datasheet dimensions (``package_catalog.py``).
Diode and power packages (SOD/SMA/SOT-223/DPAK/TO-220/TO-92) use KiCad's reference land patterns as templates.

Conventions (all mm, KiCad board coordinates: +x right, +y DOWN) were taken from
KiCad's official libraries and are checked against them in the tests:

  * DIP: origin at pin 1; pin 1 is a square pad, the rest oval; pins run down
    the left column then up the right column.
  * SMD dual-row (SOIC/TSSOP/SOT-23): centred on the origin, pin 1 top-left,
    numbered counter-clockwise.
  * Pad centre across the row = lead_span/2 + toe - pad_length/2, i.e. the pad
    reaches ``toe`` beyond the lead tip (IPC-7351 style); pad sizes are the
    typical nominal-density values for each family.
  * Courtyard = bounding box of pads + body, grown by 0.25 and rounded outward
    to 0.05.

The defaults are *typical* land patterns. Always compare against the
manufacturer's recommended land pattern before ordering boards -- every
parameter can be overridden through ``FootprintSpec``.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path

from app.services import package_catalog
from app.services.ipc7351 import (
    DENSITIES, FAB_TOL, PLACE_TOL, IpcError, Land, Tol, chip, gullwing, no_lead,
)

KICAD_VERSION = 20211014  # same KiCad 6 file format as the symbol exporter
COURTYARD_MARGIN = 0.25
COURTYARD_GRID = 0.05
SILK_WIDTH = 0.12
FAB_WIDTH = 0.1
CRTYD_WIDTH = 0.05
SILK_CLEARANCE = 0.2  # silkscreen to copper
ROUNDRECT_RATIO = 0.25


class FootprintError(ValueError):
    """Raised when a spec cannot produce a valid footprint."""


@dataclass
class FootprintSpec:
    family: str
    pin_count: int
    part_number: str = ""
    # Any value left as None is filled in from the family defaults.
    pitch: float | None = None
    body_width: float | None = None   # across the pin rows (x)
    body_length: float | None = None  # along the pin rows (y)
    lead_span: float | None = None    # tip-to-tip, across the rows (SMD)
    row_spacing: float | None = None  # DIP: pin-row to pin-row centre distance
    pad_length: float | None = None
    pad_width: float | None = None
    toe: float | None = None
    drill: float | None = None
    ep_width: float | None = None     # QFN exposed pad; 0 = none
    ep_height: float | None = None
    # --- IPC-7351 inputs; leave None to use the catalog values
    density: str = "nominal"          # least | nominal | most  (IPC level C / B / A)
    variant: str | None = None        # qfp: lqfp/tqfp ...; chip: r/c/l/led/d; header: 1 or 2 (rows)
    lead_len: float | None = None     # foot length, nominal
    lead_width: float | None = None   # lead width, nominal
    span_tol: float | None = None     # +/- on the lead span
    lead_len_tol: float | None = None    # +/- on the foot length (datasheet min..max -> centre +/- tol)
    lead_width_tol: float | None = None  # +/- on the lead width
    size: str | None = None           # chip size code (0603) or template key (sod123, to220 ...)
    body_height: float | None = None  # 3D model only: overall package height (datasheet dimension A), mm
    standoff: float | None = None     # 3D model only: body underside to board (datasheet A1), mm


@dataclass
class Pad:
    number: str
    kind: str          # "thru_hole" | "smd"
    shape: str         # "rect" | "oval" | "roundrect"
    x: float
    y: float
    width: float
    height: float
    drill: float | None = None
    layers: tuple[str, ...] | None = None  # None = the default stack for `kind`


@dataclass
class Circle:
    layer: str
    cx: float
    cy: float
    radius: float
    width: float


@dataclass
class Line:
    layer: str
    x1: float
    y1: float
    x2: float
    y2: float
    width: float


@dataclass
class Footprint:
    name: str
    description: str
    tags: str
    attr: str  # "smd" | "through_hole"
    pads: list[Pad]
    lines: list[Line]
    courtyard: tuple[float, float, float, float]  # xmin, ymin, xmax, ymax
    spec: FootprintSpec
    warnings: list[str] = field(default_factory=list)
    circles: list[Circle] = field(default_factory=list)
    calc: dict | None = None  # IPC land calculation (for the UI / audit)


# ----------------------------------------------------------------- helpers

def _r(value: float) -> float:
    """Round away float noise; ``+ 0.0`` turns -0.0 into 0.0."""
    return round(value, 4) + 0.0


def _n(value: float) -> str:
    """Format a number without scientific notation or trailing zeros."""
    text = f"{_r(value):.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def _outward(value: float, grid: float = COURTYARD_GRID) -> float:
    """Round ``value`` away from zero to the next multiple of ``grid``."""
    steps = math.ceil(abs(value) / grid - 1e-9)
    return _r(math.copysign(steps * grid, value))


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.\-]+", "_", name.strip()).strip("_")
    return cleaned or "UNNAMED_FOOTPRINT"


def _fmt_dim(value: float) -> str:
    return f"{value:g}"


# ------------------------------------------------------------ family data

TSSOP_BODY_LENGTH = {8: 3.0, 14: 5.0, 16: 5.0, 20: 6.5, 24: 7.8, 28: 9.7}
SOIC_WIDE_BODY_LENGTH = {16: 10.3, 18: 11.6, 20: 12.8, 24: 15.4, 28: 17.9}
SOIC_SPAN_BY_BODY = {3.9: 6.0, 5.3: 7.8, 7.5: 10.3}  # narrow / 208 mil / wide

FAMILIES: dict[str, dict] = {
    "dip": {
        "label": "DIP (through-hole)",
        "pin_counts": "even, 4-64",
        "pitch": 2.54,
        "tags": "THT DIP DIL PDIP",
    },
    "soic": {
        "label": "SOIC (1.27 mm pitch)",
        "pin_counts": "even, 4-32",
        "pitch": 1.27,
        "tags": "SOIC SO",
    },
    "ssop": {
        "label": "SSOP (0.65 mm pitch)",
        "pin_counts": "even, 8-56",
        "pitch": 0.65,
        "tags": "SSOP",
    },
    "tssop": {
        "label": "TSSOP (0.65 / 0.5 / 0.4 mm pitch)",
        "pin_counts": "even, 8-80",
        "pitch": 0.65,
        "tags": "TSSOP",
    },
    "msop": {
        "label": "MSOP / VSSOP (0.5 / 0.65 mm pitch)",
        "pin_counts": "even, 8-20",
        "pitch": 0.5,
        "tags": "MSOP VSSOP",
    },
    "sot23": {
        "label": "SOT-23 (3, 5 or 6 pins)",
        "pin_counts": "3, 5, 6",
        "pitch": 0.95,
        "tags": "SOT-23",
    },
    "qfp": {
        "label": "QFP / LQFP / TQFP (gull-wing, 4 sides)",
        "pin_counts": "multiple of 4, 16-256",
        "pitch": 0.5,
        "tags": "QFP",
    },
    "qfn": {
        "label": "QFN (no-lead, 4 sides, optional exposed pad)",
        "pin_counts": "multiple of 4, 8-100",
        "pitch": 0.5,
        "tags": "QFN VQFN UQFN",
    },
    "dfn": {
        "label": "DFN / SON (no-lead, 2 sides, optional exposed pad)",
        "pin_counts": "even, 4-24",
        "pitch": 0.5,
        "tags": "DFN SON",
    },
    "chip": {
        "label": "Chip R / C / L / LED / diode (01005-2512)",
        "pin_counts": "2",
        "pitch": 0.0,
        "tags": "chip resistor capacitor inductor",
    },
    "diode": {
        "label": "SMD diode packages (SOD-123/323/523, SMA/SMB/SMC)",
        "pin_counts": "2",
        "pitch": 0.0,
        "tags": "diode SOD SMA SMB SMC",
    },
    "power": {
        "label": "Power / transistor packages (SOT-223/89/323/363, DPAK, D2PAK, TO-220, TO-92)",
        "pin_counts": "3, 5, 6",
        "pitch": 0.0,
        "tags": "SOT TO DPAK D2PAK",
    },
    "header": {
        "label": "Pin header 2.54 mm (1 or 2 rows)",
        "pin_counts": "1-80",
        "pitch": 2.54,
        "tags": "pin header connector",
    },
}

# pin count -> (body size, pitch) for the common JEDEC square packages
QFP_DEFAULTS = {32: (7.0, 0.8), 44: (10.0, 0.8), 48: (7.0, 0.5), 64: (10.0, 0.5), 80: (12.0, 0.5),
                100: (14.0, 0.5), 128: (14.0, 0.4), 144: (20.0, 0.5), 176: (24.0, 0.5), 208: (28.0, 0.5)}
QFN_BODY = {8: 2.0, 12: 3.0, 16: 3.0, 20: 4.0, 24: 4.0, 28: 5.0, 32: 5.0, 40: 6.0, 48: 7.0, 56: 8.0, 64: 9.0}
QFN_EP = {16: 1.7, 20: 2.5, 24: 2.6, 28: 3.35, 32: 3.1, 40: 4.6, 48: 5.15, 64: 7.15}  # square EP edge, mm
PASTE_COVERAGE = 0.65


def supported_families() -> dict[str, dict]:
    return {key: dict(value) for key, value in FAMILIES.items()}


# ----------------------------------------------------------------- builders

def _check_positive(spec: FootprintSpec, *names: str) -> None:
    for name in names:
        value = getattr(spec, name)
        if value is not None and not (value > 0):
            raise FootprintError(f"{name.replace('_', ' ')} must be greater than 0 (got {value})")


def _resolved(spec: FootprintSpec, **defaults) -> FootprintSpec:
    """A copy of ``spec`` with every unset field replaced by the default."""
    values = {name: getattr(spec, name) for name in FootprintSpec.__dataclass_fields__}
    for name, default in defaults.items():
        if values.get(name) is None:
            values[name] = default
    return FootprintSpec(**values)


def _chamfer_polygon(half_w: float, half_h: float, c: float, top_left_origin=(0.0, 0.0)) -> list[Line]:
    ox, oy = top_left_origin
    xl, xr, yt, yb = ox - half_w, ox + half_w, oy - half_h, oy + half_h
    pts = [(xl + c, yt), (xr, yt), (xr, yb), (xl, yb), (xl, yt + c), (xl + c, yt)]
    return [Line("F.Fab", _r(a[0]), _r(a[1]), _r(b[0]), _r(b[1]), FAB_WIDTH) for a, b in zip(pts, pts[1:])]


def _dual_row_pad_positions(count: int, pitch: float, cx: float) -> list[tuple[int, float, float]]:
    """Pin number, x, y for an even-count dual-row part, pin 1 top-left, CCW."""
    per_side = count // 2
    top = -(per_side - 1) / 2 * pitch
    positions = []
    for i in range(per_side):
        positions.append((i + 1, -cx, top + i * pitch))
    for j in range(per_side):
        positions.append((per_side + 1 + j, cx, -top - j * pitch))
    return positions


def _courtyard(pads: list[Pad], extra_xy: list[tuple[float, float]],
               margin: float | None = None) -> tuple[float, float, float, float]:
    xs = [p.x - p.width / 2 for p in pads] + [p.x + p.width / 2 for p in pads] + [x for x, _ in extra_xy]
    ys = [p.y - p.height / 2 for p in pads] + [p.y + p.height / 2 for p in pads] + [y for _, y in extra_xy]
    m = COURTYARD_MARGIN if margin is None else margin
    return (_outward(min(xs) - m), _outward(min(ys) - m), _outward(max(xs) + m), _outward(max(ys) + m))


def _check_pad_gaps(pads: list[Pad], pitch: float, warnings: list[str]) -> None:
    """Neighbouring pads on a row must not touch."""
    across = min(min(p.width, p.height) for p in pads)
    gap = pitch - across
    if gap <= 0:
        raise FootprintError(f"Pads (width {across:g} mm) overlap at a pitch of {pitch:g} mm")
    if gap < 0.1:
        warnings.append(f"Pad-to-pad gap is only {gap:.3f} mm -- below typical 0.1 mm PCB fab limits")


def _build_dip(spec: FootprintSpec) -> Footprint:
    n = spec.pin_count
    if n % 2 or not 4 <= n <= 64:
        raise FootprintError("DIP needs an even pin count between 4 and 64")
    s = _resolved(spec, pitch=2.54, row_spacing=7.62, drill=0.8)
    s = _resolved(s, pad_length=1.6, pad_width=1.6)
    per = n // 2
    pitch, row = s.pitch, s.row_spacing
    if s.drill >= min(s.pad_length, s.pad_width):
        raise FootprintError("Drill must be smaller than the pad")

    pads: list[Pad] = []
    for number, x, y in _dual_row_pad_positions(n, pitch, 0):
        col = 0.0 if number <= per else row
        yy = (number - 1) * pitch if number <= per else (n - number) * pitch
        pads.append(Pad(str(number), "thru_hole", "rect" if number == 1 else "oval", col, _r(yy),
                        s.pad_length, s.pad_width, s.drill))
    _check_pad_gaps(pads, pitch, w := [])

    body_w = _r(row - 1.27) if row > 1.27 else _r(row)
    body_l = _r(per * pitch)
    s = _resolved(s, body_width=body_w, body_length=body_l)
    cxm = row / 2
    top = -pitch / 2
    bottom = (per - 1) * pitch + pitch / 2
    c = min(1.0, s.body_width / 4)
    lines = _chamfer_polygon(s.body_width / 2, s.body_length / 2, c, (cxm, (top + bottom) / 2))

    pad_right = s.pad_width / 2
    sx_l = _r(pad_right + 0.36)
    sx_r = _r(row - sx_l)
    sy_t = _r(top - 0.06)
    sy_b = _r(bottom + 0.06)
    notch = min(1.0, (sx_r - sx_l) / 4)
    lines += [
        Line("F.SilkS", _r(cxm - notch), sy_t, sx_l, sy_t, SILK_WIDTH),
        Line("F.SilkS", sx_l, sy_t, sx_l, sy_b, SILK_WIDTH),
        Line("F.SilkS", sx_l, sy_b, sx_r, sy_b, SILK_WIDTH),
        Line("F.SilkS", sx_r, sy_b, sx_r, sy_t, SILK_WIDTH),
        Line("F.SilkS", sx_r, sy_t, _r(cxm + notch), sy_t, SILK_WIDTH),
    ]
    fab_pts = [(cxm - s.body_width / 2, top), (cxm + s.body_width / 2, bottom)]
    crt = _courtyard(pads, fab_pts)
    name = f"DIP-{n}_W{_fmt_dim(row)}mm"
    mm_mils = f"{row:g} mm ({round(row / 0.0254):d} mils)"
    return Footprint(
        name=name,
        description=f"{n}-lead though-hole mounted DIP package, row spacing {mm_mils}",
        tags=f"{FAMILIES['dip']['tags']} {_fmt_dim(pitch)}mm {_fmt_dim(row)}mm",
        attr="through_hole", pads=pads, lines=lines, courtyard=crt, spec=s, warnings=w,
    )


def _smd_dual_row(spec: FootprintSpec, *, family: str, label: str, pads_xy, pad_len: float, pad_wid: float,
                  cx: float, body_w: float, body_l: float, pitch: float, name: str, descr: str,
                  warnings: list[str], resolved: FootprintSpec, crt_margin: float | None = None,
                  calc: dict | None = None) -> Footprint:
    pads: list[Pad] = []
    for number, x, y in pads_xy:
        pads.append(Pad(str(number), "smd", "roundrect" if family != "sot23" or spec.pin_count != 3 else "rect",
                        _r(x), _r(y), pad_len, pad_wid))
    _check_pad_gaps(pads, pitch, warnings)

    pad_ymax = max(abs(p.y) + p.height / 2 for p in pads)
    pad_xout = max(abs(p.x) + p.width / 2 for p in pads)
    silk_y = _r(max(body_l / 2 + 0.11, pad_ymax + SILK_CLEARANCE + SILK_WIDTH / 2))
    lines = _chamfer_polygon(body_w / 2, body_l / 2, min(1.0, body_w / 4))
    lines += [
        Line("F.SilkS", 0.0, -silk_y, _r(body_w / 2), -silk_y, SILK_WIDTH),
        Line("F.SilkS", 0.0, -silk_y, _r(-pad_xout), -silk_y, SILK_WIDTH),  # pin-1 marker reaches the pad tips
        Line("F.SilkS", 0.0, silk_y, _r(body_w / 2), silk_y, SILK_WIDTH),
        Line("F.SilkS", 0.0, silk_y, _r(-body_w / 2), silk_y, SILK_WIDTH),
    ]
    crt = _courtyard(pads, [(-body_w / 2, -body_l / 2), (body_w / 2, body_l / 2)], crt_margin)
    return Footprint(name=name, description=descr, tags=FAMILIES[family]["tags"], attr="smd",
                     pads=pads, lines=lines, courtyard=crt, spec=resolved, warnings=warnings, calc=calc)


def _lead_tol(nominal: float, tol: float | None, like: Tol, fallback: float) -> Tol:
    """A datasheet's own min..max (centre +/- tol) when given, else the catalog entry's tolerance around the new centre."""
    return Tol.of(nominal, tol) if tol is not None else _tol_around(nominal, like, fallback)


def _tol_around(nominal: float, like: Tol, fallback: float) -> Tol:
    half = like.spread / 2 if like.spread > 0 else fallback
    return Tol.of(nominal, half)


def _ipc_check(spec: FootprintSpec) -> str:
    if spec.density not in DENSITIES:
        raise FootprintError(f"density must be one of {', '.join(DENSITIES)}")
    return spec.density


# EMPIRICAL, not IPC-7351B text: in KiCad's official library every QFP-family (3 LQFP, 3 PQFP) and MSOP footprint at 0.65 mm
# pitch uses the fine-pitch fillet goals, while all 17 TSSOP, the SSOPs and the SOTs at 0.65 mm use the coarse ones.
FINE_AT_065 = ("qfp", "msop")


def _ipc_land(span: Tol, width: Tol, length: Tol, pitch: float, spec: FootprintSpec) -> Land:
    kind = "gullwing_fine" if spec.family in FINE_AT_065 and pitch <= 0.65 + 1e-9 else None
    try:
        return gullwing(span, width, lead_len=length, pitch=pitch, density=_ipc_check(spec), **({"kind": kind} if kind else {}))
    except IpcError as exc:
        raise FootprintError(str(exc)) from exc


def _apply_manual(land: Land, span_nom: float, spec: FootprintSpec) -> tuple[float, float, float]:
    """(centre, pad_length, pad_width) after any explicit pad overrides."""
    centre, length, width = land.centre, land.length, land.x
    outer = land.z / 2
    if spec.toe is not None:
        outer = span_nom / 2 + spec.toe
    if spec.pad_length is not None:
        length = spec.pad_length
        centre = outer - length / 2
    elif spec.toe is not None:
        centre = outer - length / 2
    if spec.pad_width is not None:
        width = spec.pad_width
    return _r(centre), _r(length), _r(width)


def _gull_inputs(spec: FootprintSpec, dims) -> tuple[Tol, Tol, Tol, Tol]:
    """Lead span (x and y), lead width, lead length -- datasheet values with any user override."""
    span_x, span_y = dims.span_x, dims.span_y
    if spec.lead_span:
        span_x = Tol.of(spec.lead_span, spec.span_tol) if spec.span_tol is not None \
            else _tol_around(spec.lead_span, dims.span_x, 0.1)
        span_y = Tol.of(spec.lead_span, spec.span_tol) if spec.span_tol is not None \
            else _tol_around(spec.lead_span, dims.span_y, 0.1)
    width = _lead_tol(spec.lead_width, spec.lead_width_tol, dims.lead_width, 0.05) if spec.lead_width else dims.lead_width
    length = _lead_tol(spec.lead_len, spec.lead_len_tol, dims.lead_len, 0.1) if spec.lead_len else dims.lead_len
    return span_x, span_y, width, length


def _name_dim(value: float, given: bool) -> str:
    """Catalog bodies like 8.65 are named 8.7, as in KiCad's library; user-given sizes are kept as typed."""
    if given:
        return _fmt_dim(value)
    return _fmt_dim(float(Decimal(str(round(value, 4))).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)))


def _calc_dict(land: Land, dims, span: Tol, width: Tol, length: Tol, spec: FootprintSpec) -> dict:
    return {
        "standard": "IPC-7351B", "density": spec.density, "source": dims.source, "reference": dims.reference,
        "zmax": land.z, "gmin": land.g, "xmax": land.x, "pad_centre": round(land.centre, 4),
        "pad_length": round(land.length, 4), "courtyard_excess": land.courtyard,
        "inputs": {"lead_span": [span.min, span.max], "lead_width": [width.min, width.max],
                   "lead_length": [length.min, length.max], "pitch": dims.pitch,
                   "fab_tolerance": FAB_TOL, "placement_tolerance": PLACE_TOL},
    }


_PIN_LIMITS = {"soic": (4, 32), "ssop": (8, 56), "tssop": (8, 80), "msop": (8, 20)}
_LABEL = {"soic": "SOIC", "ssop": "SSOP", "tssop": "TSSOP", "msop": "MSOP"}


def _build_gullwing_dual(spec: FootprintSpec, family: str) -> Footprint:
    n = spec.pin_count
    lo, hi = _PIN_LIMITS[family]
    if n % 2 or not lo <= n <= hi:
        raise FootprintError(f"{family.upper()} needs an even pin count between {lo} and {hi}")
    # catalog lookup at the family's usual pitch unless the user chose one
    dims = package_catalog.resolve(family, n, spec.pitch or FAMILIES[family]["pitch"], spec.body_width, spec.variant)
    if dims is None:
        raise FootprintError(f"No dimension data for {family.upper()} -- enter lead span, lead length and lead width")
    pitch = spec.pitch or dims.pitch
    span, _span_y, width, length = _gull_inputs(spec, dims)
    land = _ipc_land(span, width, length, pitch, spec)
    body_w = spec.body_width or dims.body_x
    body_l = spec.body_length or dims.body_y
    cx, pad_len, pad_wid = _apply_manual(land, span.nominal, spec)
    if cx - pad_len / 2 <= 0:
        raise FootprintError("Pads from the two rows would overlap -- lead span is too small for this pad length")
    label = _LABEL[family]
    wide = family == "soic" and body_w >= 6.0
    dw, dl = _name_dim(body_w, spec.body_width is not None), _name_dim(body_l, spec.body_length is not None)
    name = f"{label}-{n}{'W' if wide else ''}_{dw}x{dl}mm_P{_fmt_dim(pitch)}mm"
    descr = (f"{label}, {n} Pin ({dw} x {dl} mm body, {_fmt_dim(pitch)} mm pitch), "
             f"IPC-7351 {spec.density} density, generated by KiCad Symbol AI")
    s = _resolved(spec, pitch=pitch, body_width=body_w, body_length=body_l, lead_span=_r(span.nominal),
                  pad_length=pad_len, pad_width=pad_wid)
    warnings = []
    if dims.source == "estimated":
        warnings.append(f"Package dimensions were estimated from {dims.reference} -- confirm span, lead length "
                        "and lead width against the datasheet")
        if spec.body_width is not None and not spec.lead_span:
            warnings.append(f"No catalog package has a {_fmt_dim(spec.body_width)} mm body at {n} pins, so the lead span "
                            f"({_fmt_dim(_r(span.nominal))} mm) was copied from a relative. A different body width usually "
                            "means a different lead span: enter the span from the datasheet")
    return _smd_dual_row(s, family=family, label=label, pads_xy=_dual_row_pad_positions(n, pitch, cx),
                         pad_len=pad_len, pad_wid=pad_wid, cx=cx, body_w=body_w, body_l=body_l,
                         pitch=pitch, name=name, descr=descr, warnings=warnings, resolved=s,
                         crt_margin=land.courtyard, calc=_calc_dict(land, dims, span, width, length, spec))


def _build_sot23(spec: FootprintSpec) -> Footprint:
    n = spec.pin_count
    if n not in (3, 5, 6):
        raise FootprintError("SOT-23 supports 3, 5 or 6 pins")
    if n == 3:
        s = _resolved(spec, pitch=0.95, body_width=1.3, body_length=2.9, pad_length=0.9, pad_width=0.8)
        cx = 1.0
        xy = [(1, -cx, -s.pitch), (2, -cx, s.pitch), (3, cx, 0.0)]
        name = "SOT-23"
    else:
        s = _resolved(spec, pitch=0.95, body_width=1.3, body_length=2.9, pad_length=1.325, pad_width=0.6)
        cx = 1.1375
        xy = [(1, -cx, -s.pitch), (2, -cx, 0.0), (3, -cx, s.pitch), (4, cx, s.pitch)]
        xy += [(5, cx, -s.pitch)] if n == 5 else [(5, cx, 0.0), (6, cx, -s.pitch)]
        name = f"SOT-23-{n}"
    if spec.lead_span is not None:
        cx = _r(spec.lead_span / 2 + (s.toe or 0.35) - s.pad_length / 2)
        xy = [(num, math.copysign(cx, x) if x else 0.0, y) for num, x, y in xy]
    descr = f"SOT-23, {n} Pin, generated by KiCad Symbol AI"
    return _smd_dual_row(s, family="sot23", label="SOT-23", pads_xy=xy, pad_len=s.pad_length, pad_wid=s.pad_width,
                         cx=cx, body_w=s.body_width, body_l=s.body_length, pitch=s.pitch, name=name, descr=descr,
                         warnings=[], resolved=s)


def _quad_positions(px: int, py: int, pitch: float, cx: float, cy: float) -> list[tuple[int, float, float, bool]]:
    """(number, x, y, on_top_or_bottom): pin 1 at the top of the LEFT side, counter-clockwise.
    ``py`` pins on each of the left/right sides, ``px`` on each of the top/bottom sides."""
    fy, fx = -(py - 1) / 2 * pitch, -(px - 1) / 2 * pitch
    out = []
    for i in range(py):
        out.append((i + 1, -cx, fy + i * pitch, False))
    for i in range(px):
        out.append((py + i + 1, fx + i * pitch, cy, True))
    for i in range(py):
        out.append((py + px + i + 1, cx, -fy - i * pitch, False))
    for i in range(px):
        out.append((2 * py + px + i + 1, -fx - i * pitch, -cy, True))
    return out


def _side_counts(n: int, pitch: float, body_x: float, body_y: float) -> tuple[int, int]:
    """Pins on the top/bottom sides (px) and on the left/right sides (py)."""
    half = n // 2
    diff = round((body_y - body_x) / pitch)
    if (half - diff) % 2 or half - diff <= 0:
        diff = 0
    px = (half - diff) // 2
    return px, half - px


def _quad_outline(px: int, py: int, pitch: float, body_w: float, body_l: float, pad_w: float):
    half_w, half_l = body_w / 2, body_l / 2
    lines = _chamfer_polygon(half_w, half_l, min(1.0, body_w / 4))
    sx, sy = _r(half_w + 0.11), _r(half_l + 0.11)
    reach_x = _r((px - 1) / 2 * pitch + pad_w / 2 + SILK_CLEARANCE + SILK_WIDTH / 2) if px else 0.0
    reach_y = _r((py - 1) / 2 * pitch + pad_w / 2 + SILK_CLEARANCE + SILK_WIDTH / 2)
    for sgx in (-1, 1):
        for sgy in (-1, 1):
            if sx - reach_x > 0.1:
                lines.append(Line("F.SilkS", _r(sgx * sx), _r(sgy * sy), _r(sgx * reach_x), _r(sgy * sy), SILK_WIDTH))
            if sy - reach_y > 0.1:
                lines.append(Line("F.SilkS", _r(sgx * sx), _r(sgy * sy), _r(sgx * sx), _r(sgy * reach_y), SILK_WIDTH))
    circles = [Circle("F.SilkS", _r(-(half_w + 0.11 + 0.3)), _r(-(half_l + 0.11 + 0.3)), 0.15, 0.1)]
    return lines, circles


def _quad_pads(px, py, pitch, cx, cy, len_x, wid_x, len_y, wid_y) -> list[Pad]:
    pads = []
    for number, x, y, horizontal in _quad_positions(px, py, pitch, cx, cy):
        if horizontal:   # top / bottom side: the pad is long in y
            pads.append(Pad(str(number), "smd", "roundrect", _r(x), _r(y), wid_y, len_y))
        else:
            pads.append(Pad(str(number), "smd", "roundrect", _r(x), _r(y), len_x, wid_x))
    return pads


QFP_DEFAULT_PITCH = {32: 0.8, 44: 0.8, 48: 0.5, 64: 0.5, 80: 0.5, 100: 0.5, 128: 0.4, 144: 0.5, 176: 0.5, 208: 0.5}


def _build_qfp(spec: FootprintSpec) -> Footprint:
    n = spec.pin_count
    if n % 4 or not 16 <= n <= 256:
        raise FootprintError("QFP needs a pin count that is a multiple of 4, between 16 and 256")
    variant = (spec.variant or "lqfp").lower()
    dims = package_catalog.resolve("qfp", n, spec.pitch or QFP_DEFAULT_PITCH.get(n, 0.5), spec.body_width, variant)
    if dims is None:
        raise FootprintError("No dimension data for QFP -- enter the lead span, lead length and lead width")
    pitch = spec.pitch or dims.pitch
    body_w = spec.body_width or dims.body_x
    body_l = spec.body_length or (body_w if spec.body_width else dims.body_y)
    span_x, span_y, width, length = _gull_inputs(spec, dims)
    land_x = _ipc_land(span_x, width, length, pitch, spec)
    land_y = _ipc_land(span_y, width, length, pitch, spec)
    cx, len_x, wid_x = _apply_manual(land_x, span_x.nominal, spec)
    cy, len_y, wid_y = _apply_manual(land_y, span_y.nominal, spec)
    px, py = _side_counts(n, pitch, body_w, body_l)
    if min(cx - len_x / 2, cy - len_y / 2) <= 0:
        raise FootprintError("Pads from opposite sides would overlap -- body/lead span too small")
    pads = _quad_pads(px, py, pitch, cx, cy, len_x, wid_x, len_y, wid_y)
    warnings: list[str] = []
    _check_pad_gaps(pads, pitch, warnings)
    if dims.source == "estimated":
        warnings.append(f"Package dimensions were estimated from {dims.reference} -- confirm span, lead length "
                        "and lead width against the datasheet")
    label = variant.upper()
    dw, dl = _name_dim(body_w, spec.body_width is not None), _name_dim(body_l, spec.body_length is not None)
    name = f"{label}-{n}_{dw}x{dl}mm_P{_fmt_dim(pitch)}mm"
    descr = (f"{label}, {n} Pin ({dw} x {dl} mm body, {_fmt_dim(pitch)} mm pitch), IPC-7351 {spec.density} "
             "density, generated by KiCad Symbol AI")
    lines, circles = _quad_outline(px, py, pitch, body_w, body_l, wid_y)
    crt = _courtyard(pads, [(-body_w / 2, -body_l / 2), (body_w / 2, body_l / 2)], land_x.courtyard)
    s = _resolved(spec, pitch=pitch, body_width=body_w, body_length=body_l, lead_span=_r(span_x.nominal),
                  pad_length=len_x, pad_width=wid_x)
    calc = _calc_dict(land_x, dims, span_x, width, length, spec)
    calc["pins_x"], calc["pins_y"] = px, py
    return Footprint(name=name, description=descr, tags=FAMILIES["qfp"]["tags"], attr="smd", pads=pads, lines=lines,
                     courtyard=crt, spec=s, warnings=warnings, circles=circles, calc=calc)


MIN_PAD_LENGTH = 0.25   # shortest land the exposed-pad clearance may leave on a lead pad


def _paste_apertures(ep_w: float, ep_h: float) -> list[Pad]:
    m = min(ep_w, ep_h)
    k = 1 if m < 1.2 else 2 if m < 3.0 else 3 if m < 5.5 else 4
    side = math.sqrt(PASTE_COVERAGE)
    pw, ph = _r(side * ep_w / k), _r(side * ep_h / k)
    return [Pad("", "smd", "roundrect", _r((i - (k - 1) / 2) * ep_w / k), _r((j - (k - 1) / 2) * ep_h / k), pw, ph,
                layers=("F.Paste",)) for i in range(k) for j in range(k)]


def _build_noload(spec: FootprintSpec, family: str) -> Footprint:
    """QFN (4 sides) and DFN/SON (2 sides): terminals flush with the body, IPC-7351 no-lead land."""
    n = spec.pin_count
    dual = family == "dfn"
    lo, hi = (4, 24) if dual else (8, 100)
    rect_ok = not dual and spec.body_width is not None and spec.body_length is not None   # the caller states a rectangular body
    if (n % 2 if dual or rect_ok else n % 4) or not lo <= n <= hi:
        raise FootprintError(f"{family.upper()} needs a pin count that is a multiple of {2 if dual else 4}, "
                             f"between {lo} and {hi}")
    pitch0 = spec.pitch or FAMILIES[family]["pitch"]
    want_ep = spec.ep_width if spec.ep_width is not None else (None if dual else QFN_EP.get(n, 0.0))
    lookup_body = spec.body_width or (None if dual else QFN_BODY.get(n))
    dims = package_catalog.find_noload(n, pitch0, lookup_body, spec.body_length, dual, want_ep)
    if dims is None:
        per = n // 2 if dual else n // 4
        body_w = spec.body_width or (None if dual else QFN_BODY.get(n)) or _r((per - 1) * pitch0 + 1.5)
        body_l = spec.body_length or (body_w if not dual else _r((per - 1) * pitch0 + 1.5))
        dims = package_catalog.estimate_noload(n, pitch0, body_w, body_l, dual,
                                               None if dual else QFN_EP.get(n))
        if dims is None:
            raise FootprintError("No dimension data for this package -- enter lead length and lead width")
    pitch = spec.pitch or dims.pitch
    body_w = spec.body_width or dims.body_x
    body_l = spec.body_length or dims.body_y
    ep_w = spec.ep_width if spec.ep_width is not None else (want_ep if want_ep is not None else (dims.ep_x or 0.0))
    if spec.ep_height is not None:
        ep_h = spec.ep_height
    elif spec.ep_width is not None or (want_ep is not None and not dual):
        ep_h = ep_w                         # square exposed pad unless told otherwise
    else:
        ep_h = dims.ep_y or 0.0
    width = _lead_tol(spec.lead_width, spec.lead_width_tol, dims.lead_width, 0.05) if spec.lead_width else dims.lead_width
    len_x = _lead_tol(spec.lead_len, spec.lead_len_tol, dims.lead_len_x, 0.1) if spec.lead_len else dims.lead_len_x
    len_y = _lead_tol(spec.lead_len, spec.lead_len_tol, dims.lead_len_y, 0.1) if spec.lead_len else dims.lead_len_y
    bx = dims.body_x_tol if abs(body_w - dims.body_x) < 0.15 else Tol.of(body_w, 0.1)
    by = dims.body_y_tol if abs(body_l - dims.body_y) < 0.15 else Tol.of(body_l, 0.1)
    try:
        land_x = no_lead(bx, width, len_x, pull_back=dims.pull_back, density=_ipc_check(spec),
                         ep=ep_w if ep_w else None)
        land_y = no_lead(by, width, len_y, pull_back=dims.pull_back, density=_ipc_check(spec),
                         ep=ep_h if ep_h else None)
    except IpcError as exc:
        raise FootprintError(str(exc)) from exc
    cx, lx, wx = _apply_manual(land_x, body_w, spec)
    cy, ly, wy = _apply_manual(land_y, body_l, spec)
    px, py = (0, n // 2) if dual else _side_counts(n, pitch, body_w, body_l)
    from_catalog = bool(not dual and dims.pins_x and dims.pins == n and spec.pitch in (None, dims.pitch))
    if from_catalog:
        px, py = dims.pins_x, dims.pins_y
    elif not dual and n % 4:
        # an uneven split (e.g. 38 pins = 2 x 7 + 2 x 12) only makes sense around a rectangular body
        half, diff = n // 2, round((body_l - body_w) / pitch)
        if (half - diff) % 2 or half - diff <= 0:
            raise FootprintError(f"QFN needs a pin count that is a multiple of 4 unless the body is rectangular enough "
                                 f"to split {n} pins unevenly between the sides -- enter the body width and length")
    if min(cx - lx / 2, cy - ly / 2) <= 0:
        raise FootprintError("Pads from opposite sides would overlap -- body too small for this pad length")
    if ep_w and ep_h and min(lx, ly if px else lx) < MIN_PAD_LENGTH:
        raise FootprintError("Exposed pad is too large -- it would touch the lead pads")
    pads = _quad_pads(px, py, pitch, cx, cy, lx, wx, ly, wy)
    warnings: list[str] = []
    _check_pad_gaps(pads, pitch, warnings)
    extra: list[Pad] = []
    if ep_w and ep_h:
        extra.append(Pad(str(n + 1), "smd", "rect", 0.0, 0.0, ep_w, ep_h, layers=("F.Cu", "F.Mask")))
        extra += _paste_apertures(ep_w, ep_h)
    if dims.source == "estimated":
        warnings.append("Package dimensions were estimated -- confirm lead length, lead width and the exposed "
                        "pad against the datasheet")
    label = family.upper()
    dw, dl = _name_dim(body_w, spec.body_width is not None), _name_dim(body_l, spec.body_length is not None)
    ep_tag = f"-1EP_{dw}x{dl}mm_P{_fmt_dim(pitch)}mm_EP{_fmt_dim(ep_w)}x{_fmt_dim(ep_h)}mm" if ep_w and ep_h \
        else f"_{dw}x{dl}mm_P{_fmt_dim(pitch)}mm"
    name = f"{label}-{n}{ep_tag}"
    descr = (f"{label}, {n} Pin ({dw} x {dl} mm body, {_fmt_dim(pitch)} mm pitch), IPC-7351 {spec.density} "
             "density, generated by KiCad Symbol AI")
    lines, circles = _quad_outline(px, py, pitch, body_w, body_l, wy if px else wx)
    allp = pads + extra
    crt = _courtyard(allp, [(-body_w / 2, -body_l / 2), (body_w / 2, body_l / 2)], land_x.courtyard)
    s = _resolved(spec, pitch=pitch, body_width=body_w, body_length=body_l, pad_length=lx, pad_width=wx,
                  ep_width=ep_w, ep_height=ep_h)
    span = Tol(bx.min, bx.max)
    ref = type("Ref", (), {"source": dims.source, "reference": dims.reference, "pitch": dims.pitch})
    calc = _calc_dict(land_x, ref, span, width, len_x, spec)
    calc["pins_x"], calc["pins_y"] = px, py
    calc["pad_centre_y"] = round(land_y.centre, 4)
    return Footprint(name=name, description=descr, tags=FAMILIES[family]["tags"], attr="smd", pads=allp,
                     lines=lines, courtyard=crt, spec=s, warnings=warnings, circles=circles, calc=calc)


# ------------------------------------------------------------- chip, template and header builders

# Body / terminal dimensions: EIA + manufacturer datasheets as tabulated in KiCad's kicad-footprint-generator.
CHIP_SIZES: dict[str, dict] = {
    "01005": dict(metric=402, L=(0.36, 0.44), W=(0.18, 0.22), T=(0.07, 0.13)),
    "0201": dict(metric=603, L=(0.55, 0.65), W=(0.25, 0.35), T=(0.10, 0.20)),
    "0402": dict(metric=1005, L=(0.9, 1.1), W=(0.48, 0.6), S=(0.4, 0.7)),
    "0603": dict(metric=1608, L=(1.5, 1.7), W=(0.7, 0.95), S=(0.7, 1.11)),
    "0805": dict(metric=2012, L=(1.86, 2.15), W=(1.12, 1.38), S=(0.89, 1.55)),
    "1206": dict(metric=3216, L=(3.05, 3.35), W=(1.45, 1.75), S=(1.55, 2.32)),
    "1210": dict(metric=3225, L=(3.05, 3.35), W=(2.34, 2.64), S=(1.55, 2.32)),
    "1812": dict(metric=4532, L=(4.3, 4.7), W=(3.0, 3.4), T=(0.3, 0.7)),
    "2010": dict(metric=5025, L=(4.85, 5.15), W=(2.35, 2.65), S=(3.15, 3.92)),
    "2512": dict(metric=6332, L=(6.15, 6.45), W=(3.05, 3.35), S=(4.45, 5.22)),
}
CHIP_PREFIX = {"r": "R", "c": "C", "l": "L", "led": "LED", "d": "D"}
CHIP_NAME = {"r": "Resistor", "c": "Capacitor", "l": "Inductor", "led": "LED", "d": "Diode"}


def chip_sizes() -> list[str]:
    return list(CHIP_SIZES)


def _build_chip(spec: FootprintSpec) -> Footprint:
    if spec.pin_count != 2:
        raise FootprintError("A chip footprint has exactly 2 pins")
    code = (spec.size or "0603").strip()
    if code not in CHIP_SIZES:
        raise FootprintError(f"Unknown chip size '{code}'. Choose one of: {', '.join(CHIP_SIZES)}")
    kind = (spec.variant or "r").lower()
    if kind not in CHIP_PREFIX:
        raise FootprintError(f"Unknown chip type '{spec.variant}'. Choose r, c, l, led or d")
    d = CHIP_SIZES[code]
    length, width = Tol(*d["L"]), Tol(*d["W"])
    try:
        land = chip(length, width, Tol(*d["T"]) if "T" in d else None, inner=Tol(*d["S"]) if "S" in d else None,
                    metric_code=d["metric"], density=_ipc_check(spec))
    except IpcError as exc:
        raise FootprintError(str(exc)) from exc
    cx, pad_len, pad_wid = _apply_manual(land, length.nominal, spec)
    if cx - pad_len / 2 <= 0:
        raise FootprintError("Pads would overlap -- pad length too long for this chip size")
    pads = [Pad("1", "smd", "roundrect", _r(-cx), 0.0, pad_len, pad_wid),
            Pad("2", "smd", "roundrect", _r(cx), 0.0, pad_len, pad_wid)]
    bl, bw = _r(length.nominal), _r(width.nominal)
    lines = [Line("F.Fab", -bl / 2, -bw / 2, bl / 2, -bw / 2, FAB_WIDTH),
             Line("F.Fab", bl / 2, -bw / 2, bl / 2, bw / 2, FAB_WIDTH),
             Line("F.Fab", bl / 2, bw / 2, -bl / 2, bw / 2, FAB_WIDTH),
             Line("F.Fab", -bl / 2, bw / 2, -bl / 2, -bw / 2, FAB_WIDTH)]
    gap_half = _r(cx - pad_len / 2 - SILK_CLEARANCE)
    if gap_half > 0.1:
        sy = _r(max(bw / 2, pad_wid / 2) + 0.12 + SILK_WIDTH / 2)
        lines += [Line("F.SilkS", -gap_half, -sy, gap_half, -sy, SILK_WIDTH),
                  Line("F.SilkS", -gap_half, sy, gap_half, sy, SILK_WIDTH)]
    crt = _courtyard(pads, [(-bl / 2, -bw / 2), (bl / 2, bw / 2)], land.courtyard)
    name = f"{CHIP_PREFIX[kind]}_{code}_{d['metric']}Metric"
    descr = (f"{CHIP_NAME[kind]}, {code} ({d['metric']} Metric), IPC-7351 {spec.density} density, "
             "generated by KiCad Symbol AI")
    s = _resolved(spec, size=code, variant=kind, pad_length=pad_len, pad_width=pad_wid, body_width=bw,
                  body_length=bl, lead_span=_r(length.nominal))
    calc = {"standard": "IPC-7351B", "density": spec.density, "source": "datasheet table", "reference": code,
            "zmax": land.z, "gmin": land.g, "xmax": land.x, "pad_centre": round(land.centre, 4),
            "pad_length": round(land.length, 4), "courtyard_excess": land.courtyard,
            "inputs": {"body_length": list(d["L"]), "body_width": list(d["W"]),
                       "terminal_gap": list(d["S"]) if "S" in d else None,
                       "terminal_length": list(d["T"]) if "T" in d else None,
                       "fab_tolerance": FAB_TOL, "placement_tolerance": PLACE_TOL}}
    return Footprint(name=name, description=descr, tags=f"{CHIP_PREFIX[kind]} {code} {d['metric']}Metric chip",
                     attr="smd", pads=pads, lines=lines, courtyard=crt, spec=s, calc=calc)


TEMPLATE_DATA = Path(__file__).resolve().parent.parent / "data" / "package_templates.json"
TEMPLATE_FAMILIES = {
    "diode": ("sod123", ["sod123", "sod123f", "sod323", "sod523", "sma", "smb", "smc"]),
    "power": ("sot223", ["sot223", "sot223-5", "sot89", "sot323", "sot363", "to252", "to263", "to220",
                         "to92", "to92l"]),
}


@lru_cache(maxsize=1)
def _templates() -> dict:
    return json.loads(TEMPLATE_DATA.read_text())["templates"]


def template_sizes(family: str) -> list[str]:
    return list(TEMPLATE_FAMILIES[family][1])


def template_leads(key: str) -> int:
    return len({p["n"] for p in _templates()[key]["pads"] if p["n"]})


def _build_template(spec: FootprintSpec, family: str) -> Footprint:
    default, allowed = TEMPLATE_FAMILIES[family]
    key = (spec.size or default).lower().replace("_", "-")
    if family == "power" and spec.size is None:
        key = {3: "sot223", 5: "sot223-5", 6: "sot363"}.get(spec.pin_count, default)
    if key not in allowed:
        raise FootprintError(f"Unknown {family} package '{spec.size}'. Choose one of: {', '.join(allowed)}")
    t = _templates()[key]
    leads = template_leads(key)
    if spec.pin_count != leads:
        raise FootprintError(f"{key.upper()} has {leads} pins, not {spec.pin_count}")
    pads = [Pad(p["n"], "thru_hole" if p["t"] == "thru_hole" else "smd", p["s"], p["x"], p["y"], p["w"], p["h"],
                p.get("drill"), tuple(p["layers"])) for p in t["pads"]]
    lines = [Line(*ln) for ln in t["lines"]]
    circles = [Circle(*c) for c in t["circles"]]
    calc = {"standard": "KiCad library template", "density": "n/a", "source": "template", "reference": t["source"]}
    return Footprint(name=t["source"].split("/")[-1], description=t["description"] + " (KiCad reference land pattern)",
                     tags=t["tags"], attr=t["attr"], pads=pads, lines=lines, courtyard=tuple(t["courtyard"]),
                     spec=_resolved(spec, size=key), circles=circles, calc=calc)


def _build_header(spec: FootprintSpec) -> Footprint:
    n = spec.pin_count
    rows = 2 if (spec.variant or "1") in ("2", "2row", "dual") else 1
    if not 1 <= n <= 80 or (rows == 2 and n % 2):
        raise FootprintError("Pin header needs 1-80 pins (an even number for 2 rows)")
    s = _resolved(spec, pitch=2.54, drill=1.0, pad_length=1.7, pad_width=1.7)
    pitch = s.pitch
    if s.drill >= min(s.pad_length, s.pad_width):
        raise FootprintError("Drill must be smaller than the pad")
    per = n if rows == 1 else n // 2
    pads = []
    for i in range(n):
        col, row = (0, i) if rows == 1 else (i % 2, i // 2)
        pads.append(Pad(str(i + 1), "thru_hole", "rect" if i == 0 else "oval", _r(col * pitch), _r(row * pitch),
                        s.pad_length, s.pad_width, s.drill))
    width = (rows - 1) * pitch
    x0, x1 = -pitch / 2, width + pitch / 2
    y0, y1 = -pitch / 2, (per - 1) * pitch + pitch / 2
    lines = [Line("F.Fab", _r(x0), _r(y0), _r(x1), _r(y0), FAB_WIDTH), Line("F.Fab", _r(x1), _r(y0), _r(x1), _r(y1), FAB_WIDTH),
             Line("F.Fab", _r(x1), _r(y1), _r(x0), _r(y1), FAB_WIDTH), Line("F.Fab", _r(x0), _r(y1), _r(x0), _r(y0), FAB_WIDTH)]
    m = _r(pitch / 2 + 0.11)
    lines += [Line("F.SilkS", -m, -m, _r(width + m), -m, SILK_WIDTH),
              Line("F.SilkS", _r(width + m), -m, _r(width + m), _r(y1 + 0.11), SILK_WIDTH),
              Line("F.SilkS", _r(width + m), _r(y1 + 0.11), -m, _r(y1 + 0.11), SILK_WIDTH),
              Line("F.SilkS", -m, _r(y1 + 0.11), -m, -m, SILK_WIDTH)]
    crt = _courtyard(pads, [(x0, y0), (x1, y1)])
    name = f"PinHeader_{rows}x{n // rows:02d}_P{_fmt_dim(pitch)}mm_Vertical"
    descr = f"Through hole straight pin header, {rows}x{n // rows:02d}, {_fmt_dim(pitch)}mm pitch"
    return Footprint(name=name, description=descr, tags="Through hole pin header THT", attr="through_hole",
                     pads=pads, lines=lines, courtyard=crt, spec=_resolved(s, variant=str(rows)))


_BUILDERS = {
    "dip": _build_dip,
    "soic": lambda s: _build_gullwing_dual(s, "soic"),
    "ssop": lambda s: _build_gullwing_dual(s, "ssop"),
    "tssop": lambda s: _build_gullwing_dual(s, "tssop"),
    "msop": lambda s: _build_gullwing_dual(s, "msop"),
    "sot23": _build_sot23,
    "qfp": _build_qfp,
    "qfn": lambda s: _build_noload(s, "qfn"),
    "dfn": lambda s: _build_noload(s, "dfn"),
    "chip": _build_chip,
    "diode": lambda s: _build_template(s, "diode"),
    "power": lambda s: _build_template(s, "power"),
    "header": _build_header,
}


def build_footprint(spec: FootprintSpec) -> Footprint:
    family = spec.family.lower().replace("-", "").replace("_", "")
    if family not in _BUILDERS:
        raise FootprintError(f"Unknown package family '{spec.family}'. Choose one of: {', '.join(FAMILIES)}")
    if not isinstance(spec.pin_count, int) or spec.pin_count < 1:
        raise FootprintError("Pin count must be a positive whole number")
    _check_positive(spec, "pitch", "body_width", "body_length", "lead_span", "row_spacing", "pad_length",
                    "pad_width", "toe", "drill")
    for name in ("ep_width", "ep_height"):
        if getattr(spec, name) is not None and getattr(spec, name) < 0:
            raise FootprintError(f"{name.replace('_', ' ')} cannot be negative")
    spec = FootprintSpec(**{**spec.__dict__, "family": family})
    return _BUILDERS[family](spec)


# ------------------------------------------------------------------ writer

def _q(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _text(kind: str, value: str, x: float, y: float, layer: str) -> str:
    return (f"\t(fp_text {kind} {_q(value)} (at {_n(x)} {_n(y)}) (layer {_q(layer)})\n"
            f"\t\t(effects (font (size 1 1) (thickness 0.15)))\n\t)")


def _pad_text(pad: Pad) -> str:
    if pad.layers:
        layers = " ".join(_q(l) for l in pad.layers)
        extra = f" (drill {_n(pad.drill)})" if pad.drill else ""
    elif pad.kind == "thru_hole":
        layers = '"*.Cu" "*.Mask"'
        extra = f" (drill {_n(pad.drill)})"
    else:
        layers = '"F.Cu" "F.Paste" "F.Mask"'
        extra = ""
    ratio = f" (roundrect_rratio {ROUNDRECT_RATIO:g})" if pad.shape == "roundrect" else ""
    return (f"\t(pad {_q(pad.number)} {pad.kind} {pad.shape} (at {_n(pad.x)} {_n(pad.y)}) "
            f"(size {_n(pad.width)} {_n(pad.height)}){extra} (layers {layers}){ratio})")


def render_kicad_mod(fp: Footprint) -> str:
    xmin, ymin, xmax, ymax = fp.courtyard
    cxm = (xmin + xmax) / 2
    parts = [
        f"(footprint {_q(fp.name)} (version {KICAD_VERSION}) (generator kicad_symbol_ai)",
        '\t(layer "F.Cu")',
        f"\t(descr {_q(fp.description)})",
        f"\t(tags {_q(fp.tags)})",
        f"\t(attr {fp.attr})",
        _text("reference", "REF**", cxm, ymin - 0.7, "F.SilkS"),
        _text("value", fp.name, cxm, ymax + 0.7, "F.Fab"),
    ]
    for ln in fp.lines:
        parts.append(f"\t(fp_line (start {_n(ln.x1)} {_n(ln.y1)}) (end {_n(ln.x2)} {_n(ln.y2)}) "
                     f"(layer {_q(ln.layer)}) (width {_n(ln.width)}))")
    for ci in fp.circles:
        parts.append(f"\t(fp_circle (center {_n(ci.cx)} {_n(ci.cy)}) (end {_n(ci.cx + ci.radius)} {_n(ci.cy)}) "
                     f"(layer {_q(ci.layer)}) (width {_n(ci.width)}) (fill solid))")
    for a, b, c, d in [(xmin, ymin, xmin, ymax), (xmin, ymax, xmax, ymax), (xmax, ymax, xmax, ymin), (xmax, ymin, xmin, ymin)]:
        parts.append(f"\t(fp_line (start {_n(a)} {_n(b)}) (end {_n(c)} {_n(d)}) "
                     f'(layer "F.CrtYd") (width {_n(CRTYD_WIDTH)}))')
    parts.extend(_pad_text(p) for p in fp.pads)
    parts.append(_text("user", "${REFERENCE}", cxm, (ymin + ymax) / 2, "F.Fab"))
    parts.append(")")
    return "\n".join(parts) + "\n"


def generate_kicad_mod(spec: FootprintSpec) -> str:
    """Spec -> text of a ``.kicad_mod`` file."""
    return render_kicad_mod(build_footprint(spec))


def generation_metadata() -> dict:
    return {"generator": "kicad_symbol_ai", "generated_on": date.today().isoformat()}
