"""Generate a 3D model (body + leads) for a footprint, and write it as a STEP file.

The model is derived from the SAME footprint the user is exporting: the body outline comes from the footprint's
fab-layer rectangle, and every lead / terminal is placed from its pad. So the model cannot disagree with the
footprint about where the pins are. What the footprint does not know is the package HEIGHT, the standoff and the
lead thickness: those are typical values for the package family unless the footprint spec carries ``body_height`` /
``standoff`` from the datasheet. Every model says which of its numbers are typical (``Model3D.notes``).

Coordinates: footprint space (x right, y DOWN, mm) while building; written out in KiCad 3D space (y UP, z up, board
top at z = 0). Everything is convex solids (boxes and extruded convex polygons), which keeps every face planar and
lets the STEP writer emit a plain MANIFOLD_SOLID_BREP per solid.
"""

from __future__ import annotations

import datetime
import math
from dataclasses import dataclass, field

from app.services.footprint_generator import Footprint, Pad

Vec = tuple[float, float, float]
Face = list[Vec]

BODY = (0.11, 0.11, 0.12)
SILVER = (0.80, 0.80, 0.82)
GOLD = (0.85, 0.70, 0.22)
MARK = (0.72, 0.72, 0.74)


class ModelBuildError(ValueError):
    pass


@dataclass
class Solid:
    name: str
    color: tuple[float, float, float]
    faces: list[Face]

    def volume(self) -> float:
        v = 0.0
        for f in self.faces:
            a = f[0]
            for i in range(1, len(f) - 1):
                b, c = f[i], f[i + 1]
                v += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
        return v

    def points(self) -> list[Vec]:
        return [p for f in self.faces for p in f]


@dataclass
class Model3D:
    name: str
    solids: list[Solid] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # what is typical / approximate
    warnings: list[str] = field(default_factory=list)

    def bbox(self) -> tuple[float, float, float, float, float, float]:
        pts = [p for s in self.solids for p in s.points()]
        xs, ys, zs = zip(*pts)
        return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


# ------------------------------------------------------------------ geometry kit
def _sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: Vec, b: Vec) -> Vec:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _newell(loop: Face) -> Vec:
    nx = ny = nz = 0.0
    for i, p in enumerate(loop):
        q = loop[(i + 1) % len(loop)]
        nx += (p[1] - q[1]) * (p[2] + q[2])
        ny += (p[2] - q[2]) * (p[0] + q[0])
        nz += (p[0] - q[0]) * (p[1] + q[1])
    return (nx, ny, nz)


def _solid(name: str, color, faces: list[Face]) -> Solid:
    s = Solid(name, color, faces)
    if s.volume() < 0:  # make every face point outward whatever order the caller used
        s.faces = [list(reversed(f)) for f in faces]
    return s


def sweep(name: str, color, loop: Face, d: Vec) -> Solid:
    """Extrude a planar convex polygon along vector d."""
    if _dot(_newell(loop), d) < 0:
        loop = list(reversed(loop))
    top = [_add(p, d) for p in loop]
    faces: list[Face] = [list(reversed(loop)), top]
    n = len(loop)
    for i in range(n):
        j = (i + 1) % n
        faces.append([loop[i], loop[j], top[j], top[i]])
    return _solid(name, color, faces)


def box(name: str, color, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> Solid:
    if x1 <= x0 or y1 <= y0 or z1 <= z0:
        raise ModelBuildError(f"empty box '{name}'")
    loop = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)]
    return sweep(name, color, loop, (0.0, 0.0, z1 - z0))


def disc(name: str, color, cx: float, cy: float, r: float, z0: float, z1: float, n: int = 16) -> Solid:
    loop = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n), z0) for i in range(n)]
    return sweep(name, color, loop, (0.0, 0.0, z1 - z0))


def thick_segment(name: str, color, a: tuple[float, float], b: tuple[float, float], t: float, origin: tuple[float, float], out: tuple[float, float], width: float) -> Solid:
    """A strip of thickness t along the (r, z) segment a->b, where r runs along `out` from `origin`, extruded `width` across."""
    dr, dz = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dr, dz)
    if length < 1e-9:
        raise ModelBuildError(f"zero-length segment '{name}'")
    nr, nz = -dz / length * t / 2, dr / length * t / 2
    quad2 = [(a[0] + nr, a[1] + nz), (b[0] + nr, b[1] + nz), (b[0] - nr, b[1] - nz), (a[0] - nr, a[1] - nz)]
    perp = (-out[1], out[0])
    loop = [(origin[0] + r * out[0] - perp[0] * width / 2, origin[1] + r * out[1] - perp[1] * width / 2, z) for r, z in quad2]
    return sweep(name, color, loop, (perp[0] * width, perp[1] * width, 0.0))


# ------------------------------------------------------------------ package knowledge
# family -> (overall height, standoff, note). Typical JEDEC maximum heights: replace from the datasheet (A, A1).
_HEIGHT = {
    "soic": (1.75, 0.10), "ssop": (1.85, 0.10), "tssop": (1.10, 0.05), "msop": (1.10, 0.05), "sot23": (1.10, 0.05),
    "qfp": (1.60, 0.10), "qfn": (0.85, 0.0), "dfn": (0.75, 0.0), "dip": (3.81, 0.51), "header": (2.50, 0.0),
}
_POWER = {  # size key -> (height, standoff, style)
    "sot223": (1.60, 0.05, "gull"), "sot2235": (1.60, 0.05, "gull"), "sot89": (1.50, 0.05, "gull"), "sot323": (0.95, 0.05, "gull"),
    "sot363": (0.95, 0.05, "gull"), "to252": (2.30, 0.05, "gull"), "to263": (4.50, 0.10, "gull"),
    "to220": (9.2, 3.0, "tht"), "to92": (4.8, 0.5, "tht"), "to92l": (6.5, 0.5, "tht"),
}
_CHIP_H = {"01005": 0.13, "0201": 0.23, "0402": 0.35, "0603": 0.45, "0805": 0.50, "1206": 0.55, "1210": 0.55, "1812": 0.6, "2010": 0.6, "2512": 0.6}
_CHIP_H_CAP = {"01005": 0.13, "0201": 0.30, "0402": 0.50, "0603": 0.80, "0805": 0.90, "1206": 1.00, "1210": 1.00, "1812": 1.2, "2010": 1.0, "2512": 1.0}
_CHIP_COLOR = {"r": (0.07, 0.07, 0.08), "c": (0.66, 0.53, 0.34), "l": (0.30, 0.26, 0.24), "led": (0.93, 0.93, 0.58), "d": (0.10, 0.10, 0.11)}


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _fab_box(fp: Footprint) -> tuple[float, float, float, float]:
    fab = [l for l in fp.lines if l.layer == "F.Fab"]
    if not fab:
        x0, y0, x1, y1 = fp.courtyard
        return (x0 + 0.3, y0 + 0.3, x1 - 0.3, y1 - 0.3)
    xs = [v for l in fab for v in (l.x1, l.x2)]
    ys = [v for l in fab for v in (l.y1, l.y2)]
    return (min(xs), min(ys), max(xs), max(ys))


def _is_ep(p: Pad) -> bool:
    return p.layers == ("F.Cu", "F.Mask") and abs(p.x) < 1e-9 and abs(p.y) < 1e-9


def _pitch(pads: list[Pad]) -> float:
    best = 1e9
    for i, a in enumerate(pads):
        for b in pads[i + 1:]:
            if abs(a.x - b.x) < 0.05:
                best = min(best, abs(a.y - b.y))
            elif abs(a.y - b.y) < 0.05:
                best = min(best, abs(a.x - b.x))
    return best if best < 1e8 else 1.27


def _pin1_marker(fp: Footprint, bb, ztop: float, out: list[Solid]) -> None:
    x0, y0, x1, y1 = bb
    p1 = next((p for p in fp.pads if str(p.number) == "1"), None)
    sx = -1 if p1 is None or p1.x <= (x0 + x1) / 2 else 1
    sy = -1 if p1 is None or p1.y <= (y0 + y1) / 2 else 1
    r = _clamp(min(x1 - x0, y1 - y0) * 0.07, 0.08, 0.45)
    inset = r * 1.9
    cx = x0 + inset if sx < 0 else x1 - inset
    cy = y0 + inset if sy < 0 else y1 - inset
    out.append(disc("pin1", MARK, cx, cy, r, ztop, ztop + 0.01))


class _Ctx:
    def __init__(self, fp: Footprint):
        self.fp = fp
        self.spec = fp.spec
        self.notes: list[str] = []
        self.solids: list[Solid] = []
        self.fam = fp.spec.family

    def dims(self, default_h: float, default_standoff: float, what: str) -> tuple[float, float]:
        """(body top z, body bottom z). Datasheet values from the spec win; otherwise the family's typical values."""
        top = self.spec.body_height if self.spec.body_height else default_h
        low = self.spec.standoff if self.spec.standoff is not None else default_standoff
        if low >= top:
            raise ModelBuildError("Standoff must be smaller than the package height")
        if not self.spec.body_height:
            self.notes.append(f"{what} height {top:g} mm and standoff {low:g} mm are typical for this package: set them from the datasheet (dimension A / A1) for an exact model.")
        return top, low


# ------------------------------------------------------------------ builders
def _gullwing(ctx: _Ctx, height: float, standoff: float, thickness: float = 0.2) -> None:
    fp = ctx.fp
    bx0, by0, bx1, by1 = _fab_box(fp)
    cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
    top, low = height, standoff
    ctx.solids.append(box("body", BODY, bx0, bx1, by0, by1, low, top))
    _pin1_marker(fp, (bx0, by0, bx1, by1), top, ctx.solids)
    pads = [p for p in fp.pads if p.kind == "smd" and not _is_ep(p)]
    pitch = _pitch(pads)
    span = fp.spec.lead_span
    zm = low + (top - low) * 0.45
    t = thickness
    for p in pads:
        dx, dy = p.x - cx, p.y - cy
        outside_x = abs(p.x - cx) - (bx1 - bx0) / 2
        outside_y = abs(p.y - cy) - (by1 - by0) / 2
        if outside_x >= outside_y:
            out = (1.0 if dx > 0 else -1.0, 0.0)
            length_pad, lateral_pad, edge = p.width, p.height, (bx1 - cx)
            r_pad = abs(dx)
        else:
            out = (0.0, 1.0 if dy > 0 else -1.0)
            length_pad, lateral_pad, edge = p.height, p.width, (by1 - cy)
            r_pad = abs(dy)
        if length_pad < 0.05 or r_pad - length_pad / 2 > edge + 3:
            continue
        lw = lateral_pad * 0.8 if lateral_pad > 1.6 else _clamp(fp.spec.lead_width or 0.38 * pitch, 0.18, 0.55)
        lw = min(lw, lateral_pad)
        r_tip = (span / 2) if (span and abs(abs(p.x - cx) - span / 2) < length_pad) else r_pad + length_pad / 2 - max(0.12, length_pad * 0.16)
        foot = _clamp(fp.spec.lead_len or length_pad * 0.5, 0.3, 1.2)
        r_foot = max(r_tip - foot, edge + 0.15)
        r_sh = edge + t * 1.2
        # strip positions are measured from the body centre along `out`; the lateral position is the pad's own
        lateral = (p.x - cx) * (-out[1]) + (p.y - cy) * out[0]
        origin = (cx + (-out[1]) * lateral, cy + out[0] * lateral)
        segs = [((r_tip, t / 2), (r_foot, t / 2)), ((r_foot, t / 2), (r_sh, zm)), ((r_sh, zm), (edge - 0.12, zm))]
        for k, (a, b) in enumerate(segs):
            if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6:
                continue
            ctx.solids.append(thick_segment(f"lead{p.number}_{k}", SILVER, a, b, t, origin, out, lw))
    ctx.notes.append(f"Lead thickness {t:g} mm and the lead bend are typical values; lead foot length and span come from the footprint pads.")


def _noload(ctx: _Ctx, height: float, standoff: float) -> None:
    fp = ctx.fp
    bx0, by0, bx1, by1 = _fab_box(fp)
    cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
    ctx.solids.append(box("body", BODY, bx0, bx1, by0, by1, standoff, height))
    _pin1_marker(fp, (bx0, by0, bx1, by1), height, ctx.solids)
    pads = [p for p in fp.pads if not _is_ep(p)]
    pitch = _pitch(pads)
    th = 0.2
    for p in pads:
        along_x = abs(p.x - cx) - (bx1 - bx0) / 2 >= abs(p.y - cy) - (by1 - by0) / 2
        lw = _clamp(fp.spec.lead_width or 0.5 * pitch, 0.15, 0.6)
        ln = _clamp(fp.spec.lead_len or 0.4, 0.2, 0.8)
        if along_x:
            s = 1 if p.x > cx else -1
            edge = (bx1 if s > 0 else bx0)
            xa, xb = sorted((edge - s * ln, edge + s * 0.03))
            ctx.solids.append(box(f"term{p.number}", SILVER, xa, xb, p.y - lw / 2, p.y + lw / 2, 0.0, th))
        else:
            s = 1 if p.y > cy else -1
            edge = (by1 if s > 0 else by0)
            ya, yb = sorted((edge - s * ln, edge + s * 0.03))
            ctx.solids.append(box(f"term{p.number}", SILVER, p.x - lw / 2, p.x + lw / 2, ya, yb, 0.0, th))
    for p in fp.pads:
        if _is_ep(p):
            ctx.solids.append(box("exposed_pad", SILVER, -p.width / 2, p.width / 2, -p.height / 2, p.height / 2, 0.0, 0.05))
    ctx.notes.append("Terminal thickness 0.2 mm and length 0.4 mm are typical values.")


def _chip(ctx: _Ctx) -> None:
    fp = ctx.fp
    bx0, by0, bx1, by1 = _fab_box(fp)
    spec = fp.spec
    key = (spec.size or "").strip()
    variant = (spec.variant or "r").lower() if fp.spec.family == "chip" else "d"
    table = _CHIP_H_CAP if variant == "c" else _CHIP_H
    h = spec.body_height or table.get(key, 0.5 if fp.spec.family == "chip" else 1.1)
    if not spec.body_height:
        ctx.notes.append(f"Height {h:g} mm is typical for this size; set it from the datasheet for an exact model.")
    body_col = _CHIP_COLOR.get(variant, BODY)
    tl = _clamp((bx1 - bx0) * 0.22, 0.1, 1.0)
    low = spec.standoff or 0.0
    ctx.solids.append(box("body", body_col, bx0 + tl * 0.9, bx1 - tl * 0.9, by0 + 0.02, by1 - 0.02, low, h * 0.96))
    ctx.solids.append(box("terminal_a", SILVER, bx0, bx0 + tl, by0, by1, low, h))
    ctx.solids.append(box("terminal_b", SILVER, bx1 - tl, bx1, by0, by1, low, h))
    if fp.spec.family == "diode":  # cathode band on the pin-2 side... KiCad diode footprints put the cathode on pad 1
        p1 = next((p for p in fp.pads if str(p.number) == "1"), None)
        left = p1 is None or p1.x < 0
        bw = _clamp((bx1 - bx0) * 0.08, 0.08, 0.4)
        x0 = bx0 + tl if left else bx1 - tl - bw
        ctx.solids.append(box("cathode_band", MARK, x0, x0 + bw, by0 + 0.01, by1 - 0.01, low, h * 0.97 + 0.01))


def _tht_pin(ctx: _Ctx, p: Pad, z_bottom: float, z_top: float, size: float, color=SILVER) -> None:
    ctx.solids.append(box(f"pin{p.number}", color, p.x - size / 2, p.x + size / 2, p.y - size / 2, p.y + size / 2, z_bottom, z_top))


def _dip(ctx: _Ctx) -> None:
    fp = ctx.fp
    bx0, by0, bx1, by1 = _fab_box(fp)
    top, low = ctx.dims(*_HEIGHT["dip"], "Package")
    ctx.solids.append(box("body", BODY, bx0, bx1, by0, by1, low, top))
    _pin1_marker(fp, (bx0, by0, bx1, by1), top, ctx.solids)
    for p in fp.pads:
        _tht_pin(ctx, p, -3.3, low + 0.8, 0.46)
    ctx.notes.append("Pins are straight 0.46 mm square posts 3.3 mm below the board (no shoulder or bend).")


def _header(ctx: _Ctx) -> None:
    fp = ctx.fp
    bx0, by0, bx1, by1 = _fab_box(fp)
    top, low = ctx.dims(*_HEIGHT["header"], "Plastic")
    ctx.solids.append(box("housing", BODY, bx0, bx1, by0, by1, low, top))
    for p in fp.pads:
        _tht_pin(ctx, p, -3.0, top + 6.0, 0.64, GOLD)
    ctx.notes.append("Pins are 0.64 mm square, 3 mm below the board and 6 mm above the plastic.")


def _power_tht(ctx: _Ctx, key: str) -> None:
    fp = ctx.fp
    bx0, by0, bx1, by1 = _fab_box(fp)
    top, low, _ = _POWER[key]
    top = ctx.spec.body_height or top
    low = ctx.spec.standoff if ctx.spec.standoff is not None else low
    ctx.solids.append(box("body", BODY, bx0, bx1, by0, by1, low, top))
    if key == "to220":
        ctx.solids.append(box("tab", SILVER, bx0, bx1, by0 - 0.3, by0, low + 2.0, top + 1.0))
    for p in fp.pads:
        _tht_pin(ctx, p, -3.0, low + 0.5, 0.6)
    ctx.notes.append(f"{key.upper()} is a simplified block envelope (overall size from the footprint, height typical): do not rely on it for tight mechanical fits.")


def build_model(fp: Footprint) -> Model3D:
    ctx = _Ctx(fp)
    fam = fp.spec.family
    try:
        if fam in ("soic", "ssop", "tssop", "msop", "sot23", "qfp"):
            h, s = ctx.dims(*_HEIGHT[fam], "Package")
            if fam == "soic" and (fp.spec.body_width or 0) > 5.0:
                h, s = (fp.spec.body_height or 2.65), (fp.spec.standoff if fp.spec.standoff is not None else 0.2)
            _gullwing(ctx, h, s, 0.15 if fam in ("tssop", "msop") else 0.2)
        elif fam in ("qfn", "dfn"):
            h, s = ctx.dims(*_HEIGHT[fam], "Package")
            _noload(ctx, h, s)
        elif fam in ("chip", "diode"):
            _chip(ctx)
        elif fam == "dip":
            _dip(ctx)
        elif fam == "header":
            _header(ctx)
        elif fam == "power":
            key = (fp.spec.size or "sot223").lower().replace("-", "").replace("_", "")
            if key not in _POWER:
                raise ModelBuildError(f"No 3D template for power package '{fp.spec.size}'")
            height, standoff, style = _POWER[key]
            if style == "tht":
                _power_tht(ctx, key)
            else:
                h, s = ctx.dims(height, standoff, "Package")
                _gullwing(ctx, h, s, 0.25)
        else:
            raise ModelBuildError(f"No 3D template for package family '{fam}'")
    except ModelBuildError:
        raise
    model = Model3D(name=fp.name, solids=ctx.solids, notes=list(dict.fromkeys(ctx.notes)))
    for s in model.solids:
        if s.volume() <= 1e-9:
            raise ModelBuildError(f"Solid '{s.name}' has no volume")
    return model


def to_model_space(model: Model3D) -> Model3D:
    """Footprint space (y down) -> KiCad 3D space (y up): mirror y and re-orient the faces."""
    out = []
    for s in model.solids:
        faces = [[(x, -y, z) for (x, y, z) in reversed(f)] for f in s.faces]
        out.append(Solid(s.name, s.color, faces))
    return Model3D(model.name, out, list(model.notes), list(model.warnings))


# ------------------------------------------------------------------ preview (for the browser)
def preview_json(model: Model3D) -> dict:
    """Triangles for three.js, already in KiCad 3D space. Faces are convex, so a fan triangulation is exact."""
    m = to_model_space(model)
    solids = []
    for s in m.solids:
        pos: list[float] = []
        for f in s.faces:
            for i in range(1, len(f) - 1):
                for v in (f[0], f[i], f[i + 1]):
                    pos.extend((round(v[0], 4), round(v[1], 4), round(v[2], 4)))
        solids.append({"name": s.name, "color": list(s.color), "positions": pos})
    x0, y0, z0, x1, y1, z1 = m.bbox()
    return {"name": m.name, "solids": solids, "bbox": [x0, y0, z0, x1, y1, z1], "notes": m.notes, "solid_count": len(solids)}


# ------------------------------------------------------------------ STEP writer
class _Step:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def add(self, text: str) -> int:
        self.lines.append(text)
        return len(self.lines)

    def ref(self, n: int) -> str:
        return f"#{n}"


def _f(v: float) -> str:
    r = round(v, 6)
    if r == 0:
        r = 0.0
    s = f"{r:.6f}".rstrip("0")
    return s + "0" if s.endswith(".") else s


def _pt(v: Vec) -> str:
    return f"({_f(v[0])},{_f(v[1])},{_f(v[2])})"


def _unit(v: Vec) -> Vec:
    n = math.sqrt(_dot(v, v)) or 1.0
    return (v[0] / n, v[1] / n, v[2] / n)


def to_step(model: Model3D, part_name: str | None = None) -> bytes:
    """AP214 STEP, millimetres, one MANIFOLD_SOLID_BREP per solid with its colour."""
    m = to_model_space(model)
    name = (part_name or m.name or "part").replace("'", "")[:60]
    st = _Step()
    # number entities as we go, so keep a list and renumber with an offset-free scheme: add in order
    app_ctx = st.add("APPLICATION_CONTEXT('core data for automotive mechanical design processes')")
    st.add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{app_ctx})")
    prod_ctx = st.add(f"PRODUCT_CONTEXT('',#{app_ctx},'mechanical')")
    prod = st.add(f"PRODUCT('{name}','{name}','',(#{prod_ctx}))")
    form = st.add(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")
    pd_ctx = st.add(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{app_ctx},'design')")
    pdef = st.add(f"PRODUCT_DEFINITION('design','',#{form},#{pd_ctx})")
    pshape = st.add(f"PRODUCT_DEFINITION_SHAPE('','',#{pdef})")
    length = st.add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    angle = st.add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    solid_angle = st.add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    unc = st.add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-06),#{length},'distance_accuracy_value','confusion accuracy')")
    ctx = st.add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc}))GLOBAL_UNIT_ASSIGNED_CONTEXT((#{length},#{angle},#{solid_angle}))REPRESENTATION_CONTEXT('Context3D','3D'))")
    origin = st.add("CARTESIAN_POINT('',(0.,0.,0.))")
    zdir = st.add("DIRECTION('',(0.,0.,1.))")
    xdir = st.add("DIRECTION('',(1.,0.,0.))")
    world = st.add(f"AXIS2_PLACEMENT_3D('',#{origin},#{zdir},#{xdir})")

    breps: list[tuple[int, tuple[float, float, float]]] = []
    for s in m.solids:
        vid: dict[Vec, int] = {}
        pid: dict[Vec, int] = {}

        def vertex(p: Vec) -> int:
            key = (round(p[0], 6), round(p[1], 6), round(p[2], 6))
            if key not in vid:
                pid[key] = st.add(f"CARTESIAN_POINT('',{_pt(key)})")
                vid[key] = st.add(f"VERTEX_POINT('',#{pid[key]})")
            return vid[key]

        edges: dict[tuple[Vec, Vec], tuple[int, bool]] = {}

        def edge(a: Vec, b: Vec) -> tuple[int, bool]:
            ka = (round(a[0], 6), round(a[1], 6), round(a[2], 6))
            kb = (round(b[0], 6), round(b[1], 6), round(b[2], 6))
            if (ka, kb) in edges:
                return edges[(ka, kb)][0], True
            if (kb, ka) in edges:
                return edges[(kb, ka)][0], False
            va, vb = vertex(a), vertex(b)
            d = _unit(_sub(kb, ka))
            direction = st.add(f"DIRECTION('',{_pt(d)})")
            vector = st.add(f"VECTOR('',#{direction},1.)")
            line = st.add(f"LINE('',#{pid[ka]},#{vector})")
            ec = st.add(f"EDGE_CURVE('',#{va},#{vb},#{line},.T.)")
            edges[(ka, kb)] = (ec, True)
            return ec, True

        face_ids: list[int] = []
        for f in s.faces:
            n = _unit(_newell(f))
            oriented = []
            for i, a in enumerate(f):
                b = f[(i + 1) % len(f)]
                ec, fwd = edge(a, b)
                oriented.append(st.add(f"ORIENTED_EDGE('',*,*,#{ec},{'.T.' if fwd else '.F.'})"))
            loop = st.add(f"EDGE_LOOP('',({','.join('#%d' % o for o in oriented)}))")
            bound = st.add(f"FACE_OUTER_BOUND('',#{loop},.T.)")
            e1 = _unit(_sub(f[1], f[0]))
            loc = st.add(f"CARTESIAN_POINT('',{_pt(f[0])})")
            ax = st.add(f"DIRECTION('',{_pt(n)})")
            rd = st.add(f"DIRECTION('',{_pt(e1)})")
            place = st.add(f"AXIS2_PLACEMENT_3D('',#{loc},#{ax},#{rd})")
            plane = st.add(f"PLANE('',#{place})")
            face_ids.append(st.add(f"ADVANCED_FACE('',(#{bound}),#{plane},.T.)"))
        shell = st.add(f"CLOSED_SHELL('',({','.join('#%d' % i for i in face_ids)}))")
        brep = st.add(f"MANIFOLD_SOLID_BREP('{s.name}',#{shell})")
        breps.append((brep, s.color))

    items = ",".join(f"#{b}" for b, _ in breps)
    shape_rep = st.add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',({items},#{world}),#{ctx})")
    st.add(f"SHAPE_DEFINITION_REPRESENTATION(#{pshape},#{shape_rep})")
    styled = []
    colours: dict[tuple[float, float, float], int] = {}
    for brep, col in breps:
        if col not in colours:
            c = st.add(f"COLOUR_RGB('',{_f(col[0])},{_f(col[1])},{_f(col[2])})")
            fsc = st.add(f"FILL_AREA_STYLE_COLOUR('',#{c})")
            fas = st.add(f"FILL_AREA_STYLE('',(#{fsc}))")
            sfa = st.add(f"SURFACE_STYLE_FILL_AREA(#{fas})")
            sss = st.add(f"SURFACE_SIDE_STYLE('',(#{sfa}))")
            ssu = st.add(f"SURFACE_STYLE_USAGE(.BOTH.,#{sss})")
            colours[col] = st.add(f"PRESENTATION_STYLE_ASSIGNMENT((#{ssu}))")
        styled.append(st.add(f"STYLED_ITEM('',(#{colours[col]}),#{brep})"))
    st.add(f"MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION('',({','.join('#%d' % i for i in styled)}),#{ctx})")

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    head = ("ISO-10303-21;\nHEADER;\n"
            "FILE_DESCRIPTION(('Generated by KiCad Symbol AI from the footprint'),'2;1');\n"
            f"FILE_NAME('{name}.step','{stamp}',('KiCad Symbol AI'),(''),'KiCad Symbol AI','KiCad Symbol AI','');\n"
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n")
    body = "".join(f"#{i + 1}={line};\n" for i, line in enumerate(st.lines))
    return (head + body + "ENDSEC;\nEND-ISO-10303-21;\n").encode("ascii")
