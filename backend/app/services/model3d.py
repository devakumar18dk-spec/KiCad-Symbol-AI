"""3D model handling: validate a STEP / VRML file, measure it, and check it against the footprint.

Why measure: the usual failure is a model that loads but is the wrong size (inches vs mm, metres, the wrong
package) or sits off the pads. We read the real geometry (STEP vertices, not placement points), convert to mm
from the file's declared length unit, and compare to the footprint, so the user is warned BEFORE opening KiCad.

Coordinates: footprint y points down, KiCad's 3D y points up, so a footprint point (px, py) is model point
(px, -py). `suggest_placement` returns the KiCad ``offset`` that puts the model's footprint-plane centre on
the pad centre and its underside on the board (z = 0).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

MAX_MODEL_BYTES = 30 * 1024 * 1024
STEP_EXTS = (".step", ".stp")
WRL_EXTS = (".wrl",)
ALLOWED_EXTS = STEP_EXTS + WRL_EXTS

# model body vs footprint courtyard: a body is smaller than its courtyard but not by much
FIT_MIN_RATIO = 0.35
FIT_MAX_RATIO = 1.25
HEIGHT_RANGE_MM = (0.1, 60.0)
NOMINAL_BODY_RATIO = 0.7  # typical body area-ratio to courtyard; unit mix-ups are judged relative to it
ROTATION_MARGIN = 0.35  # the 90-degree-turned fit must be clearly better, aspect ratios alone are ambiguous


class ModelError(ValueError):
    pass


@dataclass
class ModelInfo:
    kind: str  # "step" | "wrl"
    size: int
    entities: int = 0
    unit: str = "mm"
    unit_to_mm: float = 1.0
    unit_declared: bool = True
    bbox_mm: tuple[float, float, float, float, float, float] | None = None  # xmin ymin zmin xmax ymax zmax
    vertex_count: int = 0
    warnings: list[str] = field(default_factory=list)


def kind_of(filename: str) -> str:
    low = filename.lower()
    if low.endswith(STEP_EXTS):
        return "step"
    if low.endswith(WRL_EXTS):
        return "wrl"
    raise ModelError(f"'{filename}' must be a STEP (.step/.stp) or VRML (.wrl) file")


# ---------------------------------------------------------------- STEP
_STMT = re.compile(r"#(\d+)\s*=\s*(.*?);", re.S)
_REF = re.compile(r"#(\d+)")
_POINT = re.compile(r"CARTESIAN_POINT\s*\(\s*'[^']*'\s*,\s*\(([^)]*)\)\s*\)", re.I)
_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_PLACEMENT = re.compile(r"^\s*AXIS[12]_PLACEMENT_[23]D\s*\(", re.I)


def _step_unit(data_text: str) -> tuple[str, float, bool]:
    """(label, factor to mm, declared?). Looks at the LENGTH_UNIT entity."""
    for m in _STMT.finditer(data_text):
        body = m.group(2)
        if "LENGTH_UNIT" not in body.upper():
            continue
        up = body.upper()
        if "INCH" in up:
            return "inch", 25.4, True
        if ".MILLI." in up:
            return "mm", 1.0, True
        if ".CENTI." in up:
            return "cm", 10.0, True
        if ".MICRO." in up:
            return "um", 0.001, True
        if ".METRE." in up:
            return "m", 1000.0, True
    return "mm", 1.0, False


def _analyze_step(data: bytes) -> ModelInfo:
    text = data.decode("latin-1")
    head = text[:4096].upper()
    if not text.lstrip().upper().startswith("ISO-10303-21;"):
        raise ModelError("Not a STEP file (missing ISO-10303-21 header)")
    if "DATA;" not in text.upper() or "END-ISO-10303-21" not in text.upper()[-2048:]:
        raise ModelError("STEP file is incomplete (no DATA section or no END-ISO-10303-21; trailer)")
    if "FILE_SCHEMA" not in head and "FILE_SCHEMA" not in text[:20000].upper():
        raise ModelError("STEP file has no FILE_SCHEMA header")
    start = text.upper().index("DATA;") + 5
    body = text[start:]
    info = ModelInfo(kind="step", size=len(data))
    points: dict[str, tuple[float, float, float]] = {}
    vertices: list[str] = []
    placement_refs: set[str] = set()
    info.entities = 0
    for m in _STMT.finditer(body):
        info.entities += 1
        eid, stmt = m.group(1), m.group(2)
        pm = _POINT.search(stmt)
        if pm and stmt.lstrip().upper().startswith("CARTESIAN_POINT"):
            nums = [float(x) for x in _NUM.findall(pm.group(1))]
            if len(nums) == 3 and all(math.isfinite(n) for n in nums):
                points[eid] = (nums[0], nums[1], nums[2])
        elif stmt.lstrip().upper().startswith("VERTEX_POINT"):
            refs = _REF.findall(stmt)
            if refs:
                vertices.append(refs[0])
        elif _PLACEMENT.match(stmt):
            refs = _REF.findall(stmt)
            if refs:
                placement_refs.add(refs[0])  # a location, not geometry
    info.unit, info.unit_to_mm, info.unit_declared = _step_unit(body)
    pts = [points[v] for v in vertices if v in points]
    source = "vertices"
    if not pts:  # point-cloud style files: every point that is not only a placement
        pts = [p for i, p in points.items() if i not in placement_refs]
        source = "points"
    info.vertex_count = len(pts)
    if not pts:
        info.warnings.append("No geometry found in the STEP file, so the size cannot be checked.")
        return info
    if source == "points":
        info.warnings.append("No B-rep vertices found; size measured from raw points and may be approximate.")
    k = info.unit_to_mm
    xs, ys, zs = ([p[i] * k for p in pts] for i in range(3))
    info.bbox_mm = (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))
    if not info.unit_declared:
        info.warnings.append("The STEP file does not declare a length unit; assumed millimetres.")
    return info


# ---------------------------------------------------------------- VRML
def _analyze_wrl(data: bytes) -> ModelInfo:
    text = data.decode("latin-1")
    if not text.lstrip().startswith("#VRML V2.0"):
        raise ModelError("Not a VRML 2.0 file (missing '#VRML V2.0' header)")
    if "Shape" not in text:
        raise ModelError("VRML file contains no shapes")
    info = ModelInfo(kind="wrl", size=len(data), entities=text.count("Shape"))
    info.warnings.append("Size check is skipped for VRML files (their unit scale is not declared).")
    return info


def analyze_model(data: bytes, filename: str) -> ModelInfo:
    kind = kind_of(filename)
    if not data:
        raise ModelError("The file is empty")
    if len(data) > MAX_MODEL_BYTES:
        raise ModelError(f"The model is larger than {MAX_MODEL_BYTES // (1024 * 1024)}MB")
    return _analyze_step(data) if kind == "step" else _analyze_wrl(data)


# ---------------------------------------------------------------- fit + placement
@dataclass
class Extent:
    """The footprint side of the comparison (all mm, footprint coordinates)."""

    courtyard: tuple[float, float, float, float]  # xmin ymin xmax ymax
    pad_center: tuple[float, float]


@dataclass
class FitReport:
    ok: bool
    ratio: float | None
    rotated: bool
    messages: list[str] = field(default_factory=list)
    suggested_offset: tuple[float, float, float] | None = None


def _closest_factor(ratio: float) -> str | None:
    ratio = ratio / NOMINAL_BODY_RATIO
    for factor, label in ((25.4, "inches vs millimetres"), (1000.0, "metres vs millimetres"), (10.0, "centimetres vs millimetres")):
        for r, direction in ((factor, "larger"), (1 / factor, "smaller")):
            if abs(ratio / r - 1) < 0.3:
                return f"The model is about {factor:g}x {direction} than the footprint: likely a unit mix-up ({label})."
    return None


def check_fit(info: ModelInfo, extent: Extent) -> FitReport:
    if info.bbox_mm is None:
        return FitReport(ok=True, ratio=None, rotated=False, messages=["No size information in the model; check the placement visually in KiCad's 3D viewer."])
    x0, y0, z0, x1, y1, z1 = info.bbox_mm
    mw, mh, mz = x1 - x0, y1 - y0, z1 - z0
    cx0, cy0, cx1, cy1 = extent.courtyard
    cw, ch = cx1 - cx0, cy1 - cy0
    if cw <= 0 or ch <= 0:
        return FitReport(ok=False, ratio=None, rotated=False, messages=["The footprint has no size to compare with."])

    def score(w: float, h: float) -> float:
        return abs(math.log(max(w, 1e-9) / cw)) + abs(math.log(max(h, 1e-9) / ch))

    rotated = score(mh, mw) < score(mw, mh) - ROTATION_MARGIN  # a 90-degree turned model is fixable with rotate, not "wrong size"
    w, h = (mh, mw) if rotated else (mw, mh)
    ratio = math.sqrt((w / cw) * (h / ch))  # geometric mean of the two axis ratios
    report = FitReport(ok=True, ratio=ratio, rotated=rotated)
    outside = ratio < FIT_MIN_RATIO or ratio > FIT_MAX_RATIO
    hint = _closest_factor(ratio) if outside else None
    if hint:
        report.ok = False
        report.messages.append(hint)
    elif ratio < FIT_MIN_RATIO or ratio > FIT_MAX_RATIO:
        report.ok = False
        word = "much larger" if ratio > FIT_MAX_RATIO else "much smaller"
        report.messages.append(f"The model is {word} than the footprint (model {mw:.2f} x {mh:.2f} mm vs courtyard {cw:.2f} x {ch:.2f} mm). Wrong package?")
    if rotated:
        report.messages.append("The model looks turned by 90 degrees relative to the footprint; set rotate Z to 90 (or -90).")
    if not HEIGHT_RANGE_MM[0] <= mz <= HEIGHT_RANGE_MM[1]:
        report.ok = False
        report.messages.append(f"The model is {mz:.2f} mm tall, which is outside the plausible {HEIGHT_RANGE_MM[0]}-{HEIGHT_RANGE_MM[1]} mm range.")
    # Placement: model centre (footprint plane) onto the pad centre, underside on the board.
    mcx, mcy = (x0 + x1) / 2, (y0 + y1) / 2
    px, py = extent.pad_center
    report.suggested_offset = (round(px - mcx, 4), round(-py - mcy, 4), round(-z0, 4))
    return report


# ---------------------------------------------------------------- footprint text
def _top_level_blocks(text: str) -> list[tuple[int, int, str]]:
    """(start, end, head word) of every list directly inside the outermost (...), string-aware."""
    blocks: list[tuple[int, int, str]] = []
    depth, in_str, i, n = 0, False, 0, len(text)
    start = -1
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "(":
            depth += 1
            if depth == 2:
                start = i
        elif c == ")":
            if depth == 2 and start >= 0:
                head = re.match(r"\(\s*([^\s()\"]+)", text[start:start + 80])
                blocks.append((start, i + 1, head.group(1) if head else ""))
                start = -1
            depth -= 1
            if depth < 0:
                raise ModelError("Unbalanced footprint file")
        i += 1
    if depth != 0 or in_str:
        raise ModelError("Unbalanced footprint file")
    return blocks


def strip_models(kicad_mod: str) -> str:
    """Remove every top-level (model ...) block (and its line), leaving everything else untouched."""
    out, last = [], 0
    for start, end, head in _top_level_blocks(kicad_mod):
        if head != "model":
            continue
        line_start = kicad_mod.rfind("\n", 0, start) + 1
        cut_from = line_start if not kicad_mod[line_start:start].strip() else start
        cut_to = end
        while cut_to < len(kicad_mod) and kicad_mod[cut_to] in " \t":
            cut_to += 1
        if cut_to < len(kicad_mod) and kicad_mod[cut_to] == "\n":
            cut_to += 1
        out.append(kicad_mod[last:cut_from])
        last = cut_to
    out.append(kicad_mod[last:])
    return "".join(out)


def _n(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def inject_model(kicad_mod: str, model_path: str, offset=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0), rotate=(0.0, 0.0, 0.0)) -> str:
    """Add (or replace) the 3D model reference, as the last element of the footprint."""
    if '"' in model_path or "\\" in model_path or "\n" in model_path:
        raise ModelError("Invalid model path")
    for vec in (offset, scale, rotate):
        if len(vec) != 3 or not all(math.isfinite(v) for v in vec):
            raise ModelError("offset, scale and rotate each need three finite numbers")
    if any(s == 0 for s in scale):
        raise ModelError("scale cannot be 0")
    base = strip_models(kicad_mod).rstrip()
    if not base.endswith(")"):
        raise ModelError("Footprint text is not a complete footprint")
    block = (f'\t(model "{model_path}"\n'
             f"\t\t(offset (xyz {_n(offset[0])} {_n(offset[1])} {_n(offset[2])}))\n"
             f"\t\t(scale (xyz {_n(scale[0])} {_n(scale[1])} {_n(scale[2])}))\n"
             f"\t\t(rotate (xyz {_n(rotate[0])} {_n(rotate[1])} {_n(rotate[2])}))\n\t)\n")
    return base[:-1].rstrip("\n") + "\n" + block + ")\n"
