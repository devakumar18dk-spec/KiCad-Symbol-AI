"""Overlay check: does the generated footprint agree with the land pattern DRAWN on a datasheet page?

How it works (no AI, only geometry):
  1. Read the vector shapes of the PDF page (PyMuPDF `get_drawings`): small closed rectangles / rounded rectangles / ovals.
  2. Group shapes of equal size; the typical nearest-neighbour distance inside a group is the drawn pad pitch.
  3. The scale (PDF points per mm) is fixed from OUR footprint's pad pitch. Then for each of the 8 orientations (4 rotations,
     mirrored or not) we find, by voting on translations, where our pads best land on the drawn shapes.
  4. Per pad we report how far the drawn pad is from ours (position, width, height) in mm.

What it can and cannot tell you (also shown to the user):
  * It checks everything RELATIVE TO THE PITCH. A wrong pitch is not detected here (the pitch comes from the dimension table).
  * It only works on vector drawings. A scanned or raster land pattern gives "no land pattern found".
  * Many datasheets do not draw the land pattern to scale. A difference is therefore "look at it", not proof of an error.
  * Pin 1 cannot be confirmed: the drawing rarely marks it and many patterns are symmetric. The overlay lets a person check.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

import fitz  # PyMuPDF

from app.services.footprint_generator import Footprint

MAX_SHAPES = 3000
MIN_SIDE_PT = 0.8              # smaller than this is a line or a dot, not a pad
MAX_PAGE_FRACTION = 0.35       # a shape this big is a frame or a body outline, not a pad
MAX_ASPECT = 25.0
SIZE_TOL = 0.05                # shapes whose sides agree within 5 % belong to one size group
SCALE_RANGE = (1.5, 150.0)     # plausible PDF points per mm (1:1 is 2.83)
ASSOC_TOL_PITCH = 0.45         # a drawn pad is associated with one of ours if within this fraction of the pitch
OK_MM = 0.10                   # position / size agreement we call "matches"
WARN_MM = 0.25
MIN_MATCH_FRACTION = 0.8
MAX_SCAN_PAGES = 60

ORIENTATIONS = [(rot, mirror) for mirror in (False, True) for rot in (0, 90, 180, 270)]


@dataclass(frozen=True)
class Shape:
    x: float
    y: float
    w: float
    h: float


def drawn_shapes(page: fitz.Page) -> list[Shape]:
    pw, ph = page.rect.width, page.rect.height
    out: list[Shape] = []
    for d in page.get_drawings():
        items = d.get("items") or []
        if not 1 <= len(items) <= 12:
            continue
        kinds = {i[0] for i in items}
        if not kinds <= {"re", "qu", "l", "c"}:
            continue
        if kinds == {"l"}:
            start, end = items[0][1], items[-1][2]
            if len(items) < 3 or abs(start.x - end.x) > 0.5 or abs(start.y - end.y) > 0.5:
                continue                      # an open polyline (dimension line, leader) is not a pad
        r = d["rect"]
        w, h = r.width, r.height
        if min(w, h) < MIN_SIDE_PT or max(w, h) > MAX_PAGE_FRACTION * max(pw, ph):
            continue
        if max(w, h) / min(w, h) > MAX_ASPECT:
            continue
        out.append(Shape((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2, w, h))
        if len(out) >= MAX_SHAPES:
            break
    return out


def _groups(shapes: list[Shape]) -> list[list[Shape]]:
    """Group shapes with the same (short side, long side) within SIZE_TOL."""
    groups: list[tuple[float, float, list[Shape]]] = []
    for s in sorted(shapes, key=lambda s: (min(s.w, s.h), max(s.w, s.h))):
        a, b = min(s.w, s.h), max(s.w, s.h)
        for g in groups:
            if abs(a - g[0]) <= SIZE_TOL * g[0] and abs(b - g[1]) <= SIZE_TOL * g[1]:
                g[2].append(s)
                break
        else:
            groups.append((a, b, [s]))
    return [g[2] for g in groups]


def _median(v: list[float]) -> float:
    v = sorted(v)
    return v[len(v) // 2]


def _nn_pitch(group: list[Shape]) -> float | None:
    if len(group) < 3:
        return None
    d = []
    for i, a in enumerate(group):
        d.append(min(math.hypot(a.x - b.x, a.y - b.y) for j, b in enumerate(group) if j != i))
    return _median(d)


def _numbered(fp: Footprint):
    return [p for p in fp.pads if p.number != ""]


def _our_pitch(pads) -> float | None:
    """Smallest centre distance between two pads of the same size (mm)."""
    best = None
    for i, a in enumerate(pads):
        for b in pads[i + 1:]:
            if abs(a.width - b.width) > 1e-6 or abs(a.height - b.height) > 1e-6:
                continue
            d = math.hypot(a.x - b.x, a.y - b.y)
            if d > 1e-6 and (best is None or d < best):
                best = d
    return best


def _orient(x: float, y: float, rot: int, mirror: bool) -> tuple[float, float]:
    if mirror:
        x = -x
    for _ in range(rot // 90):
        x, y = -y, x
    return x, y


def _place(pad, s: float, orient: tuple[int, bool], t: tuple[float, float]) -> Shape:
    rot, mirror = orient
    x, y = _orient(pad.x, pad.y, rot, mirror)
    w, h = (pad.height, pad.width) if rot in (90, 270) else (pad.width, pad.height)
    return Shape(t[0] + x * s, t[1] + y * s, w * s, h * s)


def _similar(a: Shape, b: Shape) -> bool:
    """A drawn shape can only be the drawing of our pad if each side is within a factor of two (a body outline is not an exposed pad)."""
    return 0.5 <= b.w / a.w <= 2.0 and 0.5 <= b.h / a.h <= 2.0


def _associate(placed: list[Shape], drawn: list[Shape], tol: float) -> dict[int, int]:
    """Greedy one-to-one nearest association placed[i] -> drawn[j] within tol (points)."""
    pairs = sorted(
        (math.hypot(p.x - d.x, p.y - d.y), i, j)
        for i, p in enumerate(placed) for j, d in enumerate(drawn)
        if abs(p.x - d.x) <= tol and abs(p.y - d.y) <= tol and _similar(p, d)
    )
    used_i, used_j, out = set(), set(), {}
    for dist, i, j in pairs:
        if dist > tol or i in used_i or j in used_j:
            continue
        used_i.add(i)
        used_j.add(j)
        out[i] = j
    return out


def _candidates(pads, shapes: list[Shape], pitch_mm: float):
    """(score, scale, orientation, translation) hypotheses, best first."""
    cands = []
    for group in _groups(shapes):
        pitch_pt = _nn_pitch(group)
        if pitch_pt is None:
            continue
        scale = pitch_pt / pitch_mm
        if not SCALE_RANGE[0] <= scale <= SCALE_RANGE[1]:
            continue
        tol = ASSOC_TOL_PITCH * pitch_pt
        bin_ = max(0.1 * pitch_pt, 0.3)
        for orient in ORIENTATIONS:
            votes: dict[tuple[int, int], int] = defaultdict(int)
            for p in pads:
                px, py = _orient(p.x, p.y, *orient)
                for g in group:
                    votes[(round((g.x - px * scale) / bin_), round((g.y - py * scale) / bin_))] += 1
            top = [(kx * bin_, ky * bin_) for (kx, ky), _n in sorted(votes.items(), key=lambda kv: -kv[1])[:5]]
            # also the midpoints between strong bins: rows drawn further apart or closer than ours vote for two translations
            top += [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for i, a in enumerate(top) for b in top[i + 1:]]
            for t in top:
                placed = [_place(p, scale, orient, t) for p in pads]
                assoc = _associate(placed, shapes, tol)
                if not assoc:
                    continue
                # refine the translation with the mean residual of the matches
                dx = sum(shapes[j].x - placed[i].x for i, j in assoc.items()) / len(assoc)
                dy = sum(shapes[j].y - placed[i].y for i, j in assoc.items()) / len(assoc)
                t = (t[0] + dx, t[1] + dy)
                placed = [_place(p, scale, orient, t) for p in pads]
                assoc = _associate(placed, shapes, tol)
                resid = sum(math.hypot(placed[i].x - shapes[j].x, placed[i].y - shapes[j].y) for i, j in assoc.items()) / max(len(assoc), 1)
                cands.append((len(assoc), -resid / scale, scale, orient, t, placed, assoc))
    cands.sort(key=lambda c: (c[0], c[1]), reverse=True)
    return cands


def _extra_shapes(shapes: list[Shape], placed: list[Shape], assoc: dict[int, int], scale: float, pitch_mm: float) -> list[Shape]:
    """Drawn shapes shaped like our matched pads, lying next to the pattern, that no pad of ours accounts for."""
    matched = [shapes[j] for j in assoc.values()]
    if not matched:
        return []
    margin = 1.5 * pitch_mm * scale
    x0, x1 = min(p.x - p.w / 2 for p in placed) - margin, max(p.x + p.w / 2 for p in placed) + margin
    y0, y1 = min(p.y - p.h / 2 for p in placed) - margin, max(p.y + p.h / 2 for p in placed) + margin
    used = set(assoc.values())
    out = []
    for j, sh in enumerate(shapes):
        if j in used or not (x0 <= sh.x <= x1 and y0 <= sh.y <= y1):
            continue
        a, b = min(sh.w, sh.h), max(sh.w, sh.h)
        if any(abs(a - min(m.w, m.h)) <= 0.1 * min(m.w, m.h) and abs(b - max(m.w, m.h)) <= 0.1 * max(m.w, m.h) for m in matched):
            out.append(sh)
    return out


def check_page(fp: Footprint, page: fitz.Page, index: int = 0) -> dict:
    """Compare footprint `fp` with the land pattern drawn on `page`. Always returns a dict; `found` says whether a pattern matched."""
    pads = _numbered(fp)
    page_info = {"page": index, "page_size": [round(page.rect.width, 2), round(page.rect.height, 2)]}
    notes = [
        "Checked relative to the pad pitch: a wrong pitch is not caught here.",
        "Many datasheets do not draw the land pattern to scale, so a difference means 'look', not 'error'.",
        "Pin 1 cannot be confirmed automatically: compare the numbered overlay with the drawing yourself.",
    ]
    base = {**page_info, "found": False, "notes": notes, "pads": [], "findings": []}
    if len(pads) < 2:
        return {**base, "reason": "The footprint has fewer than two numbered pads."}
    pitch = _our_pitch(pads)
    if pitch is None:
        return {**base, "reason": "The footprint has no two pads of equal size to take a pitch from."}
    shapes = drawn_shapes(page)
    if len(shapes) < 3:
        return {**base, "reason": "No vector pad shapes on this page (a scanned or image-only drawing cannot be checked)."}
    cands = _candidates(pads, shapes, pitch)
    if not cands or cands[0][0] < max(3, math.ceil(MIN_MATCH_FRACTION * len(pads))):
        got = cands[0][0] if cands else 0
        return {**base, "reason": f"No drawn pattern on this page lines up with the {len(pads)} pads (best: {got} matched)."}
    matched_n, _neg, scale, orient, t, placed, assoc = cands[0]
    rows, findings = [], []
    max_pos = max_size = 0.0
    for i, p in enumerate(pads):
        pl = placed[i]
        row = {"number": p.number, "matched": i in assoc,
               "ours": {"x": round(pl.x, 2), "y": round(pl.y, 2), "w": round(pl.w, 2), "h": round(pl.h, 2)}, "drawn": None}
        if i in assoc:
            dr = shapes[assoc[i]]
            dpos = math.hypot(pl.x - dr.x, pl.y - dr.y) / scale
            dw, dh = (dr.w - pl.w) / scale, (dr.h - pl.h) / scale   # placed pads are already rotated like the drawing
            worst = max(dpos, abs(dw), abs(dh))
            status = "ok" if worst <= OK_MM else "differs" if worst <= WARN_MM else "far"
            row["drawn"] = {"x": round(dr.x, 2), "y": round(dr.y, 2), "w": round(dr.w, 2), "h": round(dr.h, 2)}
            row.update({"dpos_mm": round(dpos, 3), "dw_mm": round(dw, 3), "dh_mm": round(dh, 3), "status": status})
            max_pos, max_size = max(max_pos, dpos), max(max_size, abs(dw), abs(dh))
        else:
            row["status"] = "missing"
        rows.append(row)
    extras = _extra_shapes(shapes, placed, assoc, scale, pitch)
    missing = [r["number"] for r in rows if r["status"] == "missing"]
    off = [r["number"] for r in rows if r["status"] in ("differs", "far")]
    if missing:
        findings.append(f"No drawn pad found for pad(s) {', '.join(missing)}.")
    if off:
        findings.append(f"Pad(s) {', '.join(off)} differ from the drawing by more than {OK_MM:.2f} mm (largest position difference {max_pos:.2f} mm, size {max_size:.2f} mm).")
    if extras:
        findings.append(f"The drawing has {len(extras)} more pad-sized shape(s) next to the pattern than the footprint has pads: the pin count or the pad layout may differ.")
    if not missing and not off and not extras:
        findings.append(f"All {len(rows)} pads agree with the drawing within {OK_MM:.2f} mm (position {max_pos:.2f} mm, size {max_size:.2f} mm).")
    pw, ph = page.rect.width, page.rect.height
    return {**page_info, "found": True, "scale_pt_per_mm": round(scale, 3), "orientation": {"rotation": orient[0], "mirror": orient[1]},
            "matched": len(assoc), "total": len(pads), "max_position_mm": round(max_pos, 3), "max_size_mm": round(max_size, 3),
            "extra_drawn": len(extras), "verdict": "agrees" if not missing and not off and not extras else "differs", "pads": rows, "findings": findings, "notes": notes,
            "page_width": round(pw, 2), "page_height": round(ph, 2)}


def check_pdf(fp: Footprint, path: str, index: int | None = None) -> dict:
    """Check one page (`index`) or scan the pages and return the best match (the first perfect one wins)."""
    with fitz.open(path) as doc:
        if index is not None:
            if not 0 <= index < doc.page_count:
                raise IndexError(index)
            return check_page(fp, doc[index], index)
        best = None
        for i in range(min(doc.page_count, MAX_SCAN_PAGES)):
            r = check_page(fp, doc[i], i)
            if r["found"] and r["verdict"] == "agrees":
                return r
            if r["found"] and (best is None or r["matched"] > best["matched"]):
                best = r
        if best:
            return best
        return {"found": False, "page": None, "pads": [], "findings": [], "notes": [], "reason": f"No page of the datasheet has a vector land pattern matching the footprint (scanned {min(doc.page_count, MAX_SCAN_PAGES)} pages)."}
