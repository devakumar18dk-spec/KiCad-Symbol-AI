"""KiCad Library Convention (KLC) style lint for footprints (``.kicad_mod``) and symbols (``.kicad_sym``).

Clean-room checks written from the *published* convention (klc.kicad.org) and from reading the rule sources of
KiCad's own checker (kicad-library-utils, GPL) for what each rule means. No code was copied. Every finding carries the
KLC rule id it corresponds to (``klc``) when there is one.

Scope and limits:
  * This is NOT the official checker and not every KLC rule is covered (see ``COVERED``). A clean report means "none
    of the rules we implement failed", not "KLC compliant".
  * Files are parsed with kiutils (KiCad 6+ syntax). Legacy ``(module ...)`` files are rejected with a clear error.
  * Where the datasheet and the KLC disagree the datasheet wins, so findings are advice, not proof of a defect.

Severity: ``error`` (KLC says must), ``warning`` (KLC says should / usual cause of problems), ``info``.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import asdict, dataclass

from kiutils.footprint import Footprint
from kiutils.utils import sexpr
from kiutils.symbol import SymbolLib

SILK_ALLOWED = (0.10, 0.12, 0.15)
SILK_NOMINAL = 0.12
FAB_MIN, FAB_MAX, FAB_NOMINAL = 0.10, 0.15, 0.10
CRTYD_WIDTH = 0.05
CRTYD_GRID = 0.01
NAME_CHARS = re.compile(r"^[A-Za-z0-9_\-.,+]+$")
GRID_TOL = 1e-3

COVERED = {
    "footprint": ["F5.1", "F5.2", "F5.3", "F6.1", "F6.3", "F7.1", "F7.2", "F7.3", "F9.1", "F9.3"],
    "symbol": ["S4.1", "S4.4", "S4.6", "S4.7", "S5.1", "S6.2"],
}


class LintInputError(ValueError):
    """The text is not a KiCad 6+ footprint/symbol file."""


@dataclass
class Finding:
    id: str
    severity: str      # error | warning | info
    message: str
    klc: str = ""      # KLC rule this corresponds to, "" when it is our own sanity check
    where: str = ""    # pad number / pin / layer, when useful

    def as_dict(self) -> dict:
        return asdict(self)


def _near(v: float, step: float, tol: float = GRID_TOL) -> bool:
    return abs(v / step - round(v / step)) * step < tol


def _line_width(item) -> float:
    w = getattr(item, "width", None)
    if w is None and getattr(item, "stroke", None) is not None:
        w = item.stroke.width
    return float(w or 0.0)


def _layer(item) -> str:
    return str(getattr(item, "layer", "") or "")


def _shape_pts(item):
    t = type(item).__name__
    if t in ("FpLine",):
        return [(item.start.X, item.start.Y), (item.end.X, item.end.Y)]
    if t == "FpRect":
        return [(item.start.X, item.start.Y), (item.end.X, item.end.Y)]
    return []


# ---------------------------------------------------------------------------------------------------- footprint
def parse_footprint(text: str) -> Footprint:
    head = text.lstrip()[:40]
    if head.startswith("(module"):
        raise LintInputError("This is a legacy KiCad 5 (module ...) footprint; convert it with KiCad 6+ first")
    if not head.startswith("(footprint"):
        raise LintInputError("Not a KiCad footprint file (expected '(footprint ...')")
    try:
        return Footprint.from_sexpr(sexpr.parse_sexp(text))
    except Exception as exc:  # kiutils raises plain Exceptions on malformed input
        raise LintInputError(f"Could not parse the footprint: {exc}") from exc


def lint_footprint(text: str, filename: str | None = None) -> list[Finding]:
    fp = parse_footprint(text)
    out: list[Finding] = []
    add = lambda *a, **k: out.append(Finding(*a, **k))  # noqa: E731
    name = fp.entryName or ""

    # --- F9.1 naming / metadata
    if not NAME_CHARS.match(name):
        add("FP-NAME-CHARS", "error", f"Footprint name '{name}' has characters outside A-Z a-z 0-9 _ - . , +", "F9.1")
    if filename:
        stem = os.path.splitext(os.path.basename(filename))[0]
        if stem != name:
            add("FP-NAME-FILE", "error", f"Footprint name '{name}' differs from the file name '{stem}'", "F9.1")
    if not (fp.description or "").strip():
        add("FP-DESC", "error", "Description is empty", "F9.1")
    if not (fp.tags or "").strip():
        add("FP-TAGS", "error", "Keyword tags are empty", "F9.1")

    texts = [g for g in fp.graphicItems if type(g).__name__ == "FpText"]
    value = next((t for t in texts if t.type == "value"), None)
    ref = next((t for t in texts if t.type == "reference"), None)
    if value is None:
        add("FP-VALUE", "error", "No value field", "F5.2")
    else:
        if value.text != name:
            add("FP-VALUE-NAME", "error", f"Value text '{value.text}' should equal the footprint name '{name}'", "F9.1")
        if value.layer not in ("F.Fab", "B.Fab"):
            add("FP-VALUE-LAYER", "error", f"Value is on {value.layer}; it belongs on F.Fab", "F5.2")
        if value.hide:
            add("FP-VALUE-HIDDEN", "error", "Value text is hidden; it should be visible on F.Fab", "F5.2")
    if ref is not None and ref.layer not in ("F.SilkS", "B.SilkS"):
        add("FP-REF-LAYER", "error", f"Reference is on {ref.layer}; it belongs on F.SilkS", "F5.1")
    second = [t for t in texts if t.type == "user" and t.text in ("%R", "${REFERENCE}")]
    if not second:
        add("FP-REF-FAB", "error", "No second reference designator on F.Fab (text ${REFERENCE})", "F5.2")
    elif second[0].layer not in ("F.Fab", "B.Fab"):
        add("FP-REF-FAB-LAYER", "error", f"Second reference is on {second[0].layer}; it belongs on F.Fab", "F5.2")
    elif len(second) > 1:
        add("FP-REF-FAB-MULTI", "error", "More than one ${REFERENCE} text", "F5.2")

    # --- attributes vs pads (F6.1 / F7.1)
    pads = list(fp.pads)
    smd = [p for p in pads if p.type == "smd"]
    tht = [p for p in pads if p.type in ("thru_hole", "np_thru_hole")]
    attr = (fp.attributes.type if fp.attributes else None) or ""
    if smd and not tht and attr != "smd":
        add("FP-ATTR-SMD", "error", "Only SMD pads, but the placement type is not 'Surface mount'", "F6.1")
    if tht and not smd and attr not in ("through_hole", "pth"):
        add("FP-ATTR-THT", "error", "Only through-hole pads, but the placement type is not 'Through hole'", "F7.1")

    # --- F7.2 pad 1 at origin for THT; F7.3 pad 1 rectangular (warning)
    if attr in ("through_hole", "pth"):
        one = [p for p in pads if str(p.number).upper() in ("1", "A", "A1", "P1", "PAD1")]
        if not one:
            add("FP-PAD1-MISSING", "warning", "Pad 1 not found", "F7.2")
        elif not any(abs(p.position.X) < GRID_TOL and abs(p.position.Y) < GRID_TOL for p in one):
            add("FP-PAD1-ORIGIN", "error", "Through-hole footprint: pad 1 must sit on the origin", "F7.2", str(one[0].number))
        if len(pads) >= 2 and one and not all(p.shape in ("rect", "roundrect") for p in one):
            add("FP-PAD1-SHAPE", "warning", "Pad 1 should be rectangular (ignore for non-polarised parts)", "F7.3")

    # --- F6.3 SMD pad layers (stencil pads on paste only are exempt; a paste pad inside the copper pad counts)
    stencils = [p for p in smd if p.layers and all(str(l).endswith(".Paste") for l in p.layers)]
    for p in stencils:
        if str(p.number).strip():
            add("FP-STENCIL-NUMBER", "error", "Paste-only (stencil) pad has a number", "F6.3", str(p.number))

    def _inside(inner, outer) -> bool:
        return (abs(inner.position.X - outer.position.X) + inner.size.X / 2 <= outer.size.X / 2 + 1e-6 and
                abs(inner.position.Y - outer.position.Y) + inner.size.Y / 2 <= outer.size.Y / 2 + 1e-6)

    for p in smd:
        if p in stencils:
            continue
        have = {str(l) for l in p.layers}
        for want in ("F.Cu", "F.Mask"):
            if want not in have and "B." + want[2:] not in have:
                add("FP-PAD-LAYER", "warning", f"SMD pad '{p.number}' misses layer {want}", "F6.3", str(p.number))
        has_paste = any(l.endswith(".Paste") for l in have) or any(_inside(s, p) for s in stencils)
        if not has_paste:
            add("FP-PAD-PASTE", "warning", f"SMD pad '{p.number}' has no solder paste (layer or stencil pad inside it)", "F6.3", str(p.number))
        extra = [l for l in have if l.split(".")[-1] not in ("Cu", "Paste", "Mask")]
        if extra:
            add("FP-PAD-EXTRA", "error", f"SMD pad '{p.number}' has extra layers {extra}", "F6.3", str(p.number))

    # --- silk / fab / courtyard line checks
    gr = [g for g in fp.graphicItems if type(g).__name__ in ("FpLine", "FpCircle", "FpArc", "FpRect", "FpPoly")]
    silk = [g for g in gr if _layer(g) in ("F.SilkS", "B.SilkS")]
    fab = [g for g in gr if _layer(g) in ("F.Fab", "B.Fab")]
    crt = [g for g in gr if _layer(g) in ("F.CrtYd", "B.CrtYd")]

    bad = [g for g in silk if not any(abs(_line_width(g) - w) < 1e-6 for w in SILK_ALLOWED)]
    if bad:
        add("FP-SILK-WIDTH", "error", f"{len(bad)} silkscreen item(s) with a width outside {SILK_ALLOWED} mm", "F5.1")
    elif any(abs(_line_width(g) - SILK_NOMINAL) > 1e-6 for g in silk):
        add("FP-SILK-NOMINAL", "info", f"Some silkscreen items are not the nominal {SILK_NOMINAL} mm", "F5.1")

    if not fab:
        add("FP-FAB-EMPTY", "error", "Nothing drawn on the fabrication layer (body outline)", "F5.2")
    else:
        badf = [g for g in fab if not FAB_MIN - 1e-6 <= _line_width(g) <= FAB_MAX + 1e-6]
        if badf:
            add("FP-FAB-WIDTH", "error", f"{len(badf)} fab item(s) with a width outside {FAB_MIN}-{FAB_MAX} mm", "F5.2")

    if not crt:
        add("FP-CRTYD-MISSING", "error", "No courtyard", "F5.3")
    else:
        if any(abs(_line_width(g) - CRTYD_WIDTH) > 1e-6 for g in crt):
            add("FP-CRTYD-WIDTH", "error", f"Courtyard line width must be {CRTYD_WIDTH} mm", "F5.3")
        pts = [pt for g in crt for pt in _shape_pts(g)]
        if any(not _near(v, CRTYD_GRID, 1e-4) for pt in pts for v in pt):
            add("FP-CRTYD-GRID", "error", f"Courtyard points are not on the {CRTYD_GRID} mm grid", "F5.3")
        ends: dict[tuple[float, float], int] = {}
        for g in crt:
            for pt in _shape_pts(g):
                key = (round(pt[0], 4), round(pt[1], 4))
                ends[key] = ends.get(key, 0) + 1
        if any(c % 2 for c in ends.values()):
            add("FP-CRTYD-OPEN", "error", "Courtyard is not closed (loose line ends)", "F5.3")

    # --- own sanity checks (no KLC id)
    nums = [str(p.number) for p in pads if str(p.number).strip()]
    if not nums:
        add("FP-NO-PADS", "error", "No numbered pads")
    if pads and crt and pts:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        for p in pads:
            hx, hy = p.size.X / 2, p.size.Y / 2
            if (p.position.X - hx < min(xs) - 1e-3 or p.position.X + hx > max(xs) + 1e-3 or
                    p.position.Y - hy < min(ys) - 1e-3 or p.position.Y + hy > max(ys) + 1e-3):
                add("FP-PAD-OUTSIDE-CRTYD", "warning", f"Pad '{p.number}' reaches outside the courtyard", "", str(p.number))
                break

    # --- F9.3 3D model
    if not fp.models:
        add("FP-MODEL", "info", "No 3D model linked (add one with Generate 3D model / the package download)", "F9.3")
    elif not any((m.path or "").strip() for m in fp.models):
        add("FP-MODEL", "error", "3D model entry has no path", "F9.3")
    return out


# ---------------------------------------------------------------------------------------------------- symbol
_POWER_NAME = re.compile(r"^(V(CC|DD|SS|EE|BAT|IN|OUT|BUS|REF)?[A-Z0-9_+\-]*|GND[A-Z0-9_]*|AGND|DGND|PGND|AVCC|AVDD|AVSS|VBAT|VPP)$", re.I)
_ACTIVE_LOW = re.compile(r"^(/\S+|\S+#|\S+_N|\S+_B|~\S+)$")


def parse_symbol_lib(text: str) -> SymbolLib:
    head = text.lstrip()[:30]
    if head.startswith("EESchema-LIBRARY"):
        raise LintInputError("This is a legacy KiCad 5 .lib symbol library; convert it with KiCad 6+ first")
    if not head.startswith("(kicad_symbol_lib"):
        raise LintInputError("Not a KiCad symbol library (expected '(kicad_symbol_lib ...')")
    try:
        return SymbolLib.from_sexpr(sexpr.parse_sexp(text))
    except Exception as exc:
        raise LintInputError(f"Could not parse the symbol library: {exc}") from exc


def _prop(sym, key: str):
    return next((p for p in sym.properties if p.key == key), None)


def lint_symbol_lib(text: str) -> dict[str, list[Finding]]:
    """One list of findings per symbol in the library."""
    lib = parse_symbol_lib(text)
    result: dict[str, list[Finding]] = {}
    for sym in lib.symbols:
        out: list[Finding] = []
        add = lambda *a, **k: out.append(Finding(*a, **k))  # noqa: E731
        pins = [(u, p) for u in sym.units for p in u.pins] + [(None, p) for p in sym.pins]
        lengths = {round(float(p.length), 3) for _, p in pins}
        if lengths:
            if len(lengths) > 1:
                add("SYM-PIN-LENGTH-MIX", "error", f"Pins use different lengths {sorted(lengths)} mm; use one length", "S4.1")
            for ln in lengths:
                if ln < 2.54 - GRID_TOL or ln > 7.62 + GRID_TOL or not _near(ln, 1.27):
                    add("SYM-PIN-LENGTH", "error", f"Pin length {ln} mm: must be 2.54-7.62 mm in 1.27 mm steps", "S4.1")
        off_grid = [p for _, p in pins if not (_near(p.position.X, 2.54) and _near(p.position.Y, 2.54))]
        if off_grid:
            add("SYM-PIN-GRID", "error", f"{len(off_grid)} pin(s) are off the 2.54 mm (100 mil) grid, e.g. pin {off_grid[0].number}", "S4.1")
        seen: dict[tuple, str] = {}
        for u, p in pins:
            key = (getattr(u, "unitId", 0), str(p.number))
            if key in seen:
                add("SYM-PIN-DUP", "error", f"Pin number {p.number} is used twice", "S4.1", str(p.number))
            seen[key] = p.name
        for _, p in pins:
            name = str(p.name)
            if p.hide:
                add("SYM-PIN-HIDDEN", "warning", f"Pin {p.number} ({name}) is hidden", "S4.6", str(p.number))
            if _ACTIVE_LOW.match(name) and "~{" not in name:
                add("SYM-ACTIVE-LOW", "warning", f"Pin {p.number} '{name}' looks active-low: write it as ~{{{name.strip('/#~').removesuffix('_N').removesuffix('_B')}}}", "S4.7", str(p.number))
            if _POWER_NAME.match(name.split("/")[0].strip("~{}")) and p.electricalType not in ("power_in", "power_out"):
                add("SYM-POWER-TYPE", "warning", f"Pin {p.number} '{name}' looks like a supply pin but is '{p.electricalType}' (use power_in/power_out)", "S4.4", str(p.number))
        # fields (S6.2): Reference/Value visible, Footprint/Datasheet hidden
        for key, must_show in (("Reference", True), ("Value", True), ("Footprint", False), ("Datasheet", False)):
            pr = _prop(sym, key)
            if pr is None:
                add("SYM-FIELD-MISSING", "error" if must_show else "warning", f"Field '{key}' is missing", "S6.2")
                continue
            hidden = bool(pr.effects.hide) if pr.effects is not None else False
            if must_show and hidden:
                add("SYM-FIELD-HIDDEN", "error", f"Field '{key}' must be visible", "S6.2")
            if not must_show and not hidden:
                add("SYM-FIELD-SHOWN", "warning", f"Field '{key}' should be hidden", "S6.2")
        fpf = _prop(sym, "Footprint")
        if fpf is not None and not (fpf.value or "").strip():
            add("SYM-FOOTPRINT-EMPTY", "info", "Footprint field is empty (fine for a generic symbol; fill it for a fully specified part)", "S5.1")
        if not pins:
            add("SYM-NO-PINS", "error", "Symbol has no pins")
        result[sym.entryName] = out
    return result


def summarize(findings: list[Finding]) -> dict:
    n = {"error": 0, "warning": 0, "info": 0}
    for f in findings:
        n[f.severity] += 1
    return {**n, "ok": n["error"] == 0}
