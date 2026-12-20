"""
Datasheet-level package dimensions for the IPC footprint calculator.

``app/data/gullwing_catalog.json`` (143 packages) and ``noload_catalog.json`` (223 packages) hold real
JEDEC / manufacturer min-max values for body, lead span, lead width and lead length, mined from KiCad's
open footprint generator. The IPC calculator needs those toleranced numbers, so:

* ``find`` / ``find_noload`` return the exact catalog entry for a pin count / pitch / body width;
* ``estimate`` / ``estimate_noload`` scale from the nearest relatives for a package that is not listed.
  Estimates are flagged so the UI can tell the user to confirm them against the datasheet.
"""

from __future__ import annotations

import json
import re
import statistics
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.services.ipc7351 import Tol

DATA = Path(__file__).resolve().parent.parent / "data" / "gullwing_catalog.json"
NOLEAD = Path(__file__).resolve().parent.parent / "data" / "noload_catalog.json"

GROUPS: dict[str, tuple[str, ...]] = {
    "soic": ("soic", "so", "sop"),
    "ssop": ("ssop",),
    "tssop": ("tssop",),
    "msop": ("msop",),
    "qfp": ("lqfp", "tqfp", "pqfp", "vqfp", "mqfp"),
}
PRIMARY = {"soic": "soic", "ssop": "ssop", "tssop": "tssop", "msop": "msop", "qfp": "lqfp"}
TYPICAL_BODY = {"soic": 3.9, "ssop": 5.3, "tssop": 4.4, "msop": 3.0}


@dataclass(frozen=True)
class Dims:
    group: str
    pins: int
    pitch: float
    body_x: float
    body_y: float
    span_x: Tol
    span_y: Tol
    lead_width: Tol
    lead_len: Tol
    source: str            # "catalog" | "estimated"
    reference: str = ""    # name of the catalog entry used


@lru_cache(maxsize=1)
def _entries() -> tuple[dict, ...]:
    return tuple(json.loads(DATA.read_text())["entries"])


def catalog_size() -> int:
    return len(_entries())


def _mid(pair) -> float:
    return (pair[0] + pair[1]) / 2


def _rank(group: str, e: dict) -> tuple:
    """Prefer the group's own family name, then the typical body width."""
    body = _mid(e["body_x"]) if e["body_x"] else 0.0
    typical = TYPICAL_BODY.get(group)
    return (e["family"] != PRIMARY.get(group), abs(body - typical) if typical else 0.0, e["name"])


def _group(group: str) -> list[dict]:
    fams = GROUPS.get(group, (group,))
    return sorted((e for e in _entries() if e["family"] in fams), key=lambda e: _rank(group, e))


def _dims(e: dict, source: str, pins: int | None = None, body_x=None, body_y=None) -> Dims:
    span_y = e["span_y"] or e["span_x"]
    return Dims(
        group=next((g for g, fams in GROUPS.items() if e["family"] in fams), e["family"]),
        pins=pins or e["pins"], pitch=e["pitch"],
        body_x=body_x if body_x is not None else round(_mid(e["body_x"] or e["span_x"]), 3),
        body_y=body_y if body_y is not None else round(_mid(e["body_y"] or e["body_x"] or e["span_x"]), 3),
        span_x=Tol(*e["span_x"]), span_y=Tol(*span_y),
        lead_width=Tol(*e["lead_width"]), lead_len=Tol(*e["lead_len"]),
        source=source, reference=e["name"])


def find(group: str, pins: int, pitch: float | None = None, body_x: float | None = None,
         variant: str | None = None) -> Dims | None:
    """Exact catalog entry. ``variant`` (e.g. ``tqfp``) prefers that family name."""
    hits = [e for e in _group(group) if e["pins"] == pins and (pitch is None or abs(e["pitch"] - pitch) < 1e-6)
            and e["body_x"]]
    if body_x is not None:
        hits = [e for e in hits if abs(_mid(e["body_x"]) - body_x) < 0.15]
    if variant:
        hits = [e for e in hits if e["family"] == variant.lower()] or hits
    return _dims(hits[0], "catalog") if hits else None


def known_pitches(group: str) -> list[float]:
    return sorted({e["pitch"] for e in _group(group)})


def estimate(group: str, pins: int, pitch: float | None = None, body_x: float | None = None,
             variant: str | None = None) -> Dims | None:
    """Dimensions for a package that is not in the catalog (scaled from relatives)."""
    rows = [e for e in _group(group) if e["body_x"] and e["lead_len"] and e["lead_width"]]
    if variant:
        rows = [e for e in rows if e["family"] == variant.lower()] or rows
    if not rows:
        return None
    if pitch is None:
        pitch = statistics.mode([e["pitch"] for e in rows])
    same = [e for e in rows if abs(e["pitch"] - pitch) < 1e-6]
    if not same:  # nearest pitch available
        nearest = min(rows, key=lambda e: abs(e["pitch"] - pitch))["pitch"]
        same = [e for e in rows if e["pitch"] == nearest]
    if body_x is not None:
        same = [e for e in same if abs(_mid(e["body_x"]) - body_x) < 0.5] or same
    ref = min(same, key=lambda e: abs(e["pins"] - pins))
    square = group == "qfp"
    per = pins // 4 if square else pins // 2
    offsets = []   # body length along the pins, relative to (pins per side - 1) * pitch
    for e in same:
        p = e["pins"] // 4 if square else e["pins"] // 2
        along = _mid(e["body_x"]) if square else _mid(e["body_y"] or e["body_x"])
        offsets.append(along - (p - 1) * e["pitch"])
    along = round((per - 1) * pitch + statistics.median(offsets), 2)
    body_x_v = body_x if body_x is not None else round(along if square else _mid(ref["body_x"]), 3)
    if square:
        body_y_v = body_x_v
        span = body_x_v + (_mid(ref["span_x"]) - _mid(ref["body_x"]))
        span_x = Tol.of(round(span, 2), (ref["span_x"][1] - ref["span_x"][0]) / 2)
        span_y = span_x
    else:
        body_y_v = along
        span_x = Tol(*ref["span_x"])
        span_y = Tol(*(ref["span_y"] or ref["span_x"]))
    d = _dims(ref, "estimated", pins=pins, body_x=round(body_x_v, 3), body_y=round(body_y_v, 3))
    return Dims(group=d.group, pins=pins, pitch=pitch, body_x=d.body_x, body_y=d.body_y, span_x=span_x,
                span_y=span_y, lead_width=d.lead_width, lead_len=d.lead_len, source="estimated",
                reference=ref["name"])


def resolve(group: str, pins: int, pitch: float | None = None, body_x: float | None = None,
            variant: str | None = None) -> Dims | None:
    return find(group, pins, pitch, body_x, variant) or estimate(group, pins, pitch, body_x, variant)


# ------------------------------------------------------------------ no-lead (QFN / DFN / SON)

@dataclass(frozen=True)
class NoLeadDims:
    pins: int
    pins_x: int            # pins on each top/bottom side (0 for DFN)
    pins_y: int            # pins on each left/right side
    pitch: float
    body_x: float
    body_y: float
    body_x_tol: Tol
    body_y_tol: Tol
    lead_width: Tol
    lead_len_x: Tol
    lead_len_y: Tol
    pull_back: float
    ep_x: float | None
    ep_y: float | None
    source: str
    reference: str = ""


@lru_cache(maxsize=1)
def _noload() -> tuple[dict, ...]:
    return tuple(json.loads(NOLEAD.read_text())["entries"])


def noload_size() -> int:
    return len(_noload())


def _mid_or_none(pair) -> float | None:
    return None if not pair else round(_mid(pair), 3)


def _nl_dims(e: dict, source: str) -> NoLeadDims:
    return NoLeadDims(
        pins=e["pins"], pins_x=e["pins_x"], pins_y=e["pins_y"], pitch=e["pitch"],
        body_x=round(_mid(e["body_x"]), 3), body_y=round(_mid(e["body_y"]), 3),
        body_x_tol=Tol(*e["body_x"]), body_y_tol=Tol(*e["body_y"]),
        lead_width=Tol(*e["lead_width"]), lead_len_x=Tol(*e["lead_len_x"]),
        lead_len_y=Tol(*(e["lead_len_y"] or e["lead_len_x"])),
        pull_back=round(_mid(e["pull_back"]), 3) if e["pull_back"] else 0.0,
        ep_x=_mid_or_none(e["ep_x"]), ep_y=_mid_or_none(e["ep_y"]), source=source, reference=e["name"])


def _name_ep(e: dict) -> float:
    m = re.search(r"_EP([\d.]+)x", e["name"])
    return float(m.group(1)) if m else (_mid(e["ep_x"]) if e["ep_x"] else 0.0)


def find_noload(pins: int, pitch: float | None = None, body_x: float | None = None,
                body_y: float | None = None, dual: bool = False, want_ep: float | None = None) -> NoLeadDims | None:
    hits = [e for e in _noload() if e["pins"] == pins and (e["pins_x"] == 0) == dual
            and (pitch is None or abs(e["pitch"] - pitch) < 1e-6)]
    if body_x is not None:
        hits = [e for e in hits if abs(_mid(e["body_x"]) - body_x) < 0.15]
    if body_y is not None:
        hits = [e for e in hits if abs(_mid(e["body_y"]) - body_y) < 0.15]
    if want_ep is not None:   # match by the exposed-pad size in the package name (the data field is a range)
        exact = [e for e in hits if abs(_name_ep(e) - want_ep) < 0.03]
        near = [e for e in hits if abs(_name_ep(e) - want_ep) < 0.15]
        hits = exact or near or hits
    if not hits:
        return None
    hits.sort(key=lambda e: (not e["name"].startswith(("QFN-", "DFN-")), e["ep_x"] is None, e["name"]))
    return _nl_dims(hits[0], "catalog")


def estimate_noload(pins: int, pitch: float, body_x: float, body_y: float, dual: bool,
                    ep: float | None) -> NoLeadDims | None:
    rows = [e for e in _noload() if (e["pins_x"] == 0) == dual and abs(e["pitch"] - pitch) < 0.051] \
        or [e for e in _noload() if (e["pins_x"] == 0) == dual]
    if not rows:
        return None
    widths = [e["lead_width"] for e in rows]
    lens = [e["lead_len_x"] for e in rows]
    mid_w = statistics.median(_mid(w) for w in widths)
    mid_l = statistics.median(_mid(l) for l in lens)
    sw = statistics.median(w[1] - w[0] for w in widths) / 2
    sl = statistics.median(l[1] - l[0] for l in lens) / 2
    half = pins // 2
    px = 0 if dual else half // 2
    py = half if dual else half - px
    lead_len = Tol.of(round(mid_l, 3), round(sl, 3))
    return NoLeadDims(pins=pins, pins_x=px, pins_y=py, pitch=pitch, body_x=body_x, body_y=body_y,
                      body_x_tol=Tol.of(body_x, 0.1), body_y_tol=Tol.of(body_y, 0.1),
                      lead_width=Tol.of(round(mid_w, 3), round(sw, 3)), lead_len_x=lead_len, lead_len_y=lead_len,
                      pull_back=0.0, ep_x=ep, ep_y=ep, source="estimated", reference=rows[0]["name"])
