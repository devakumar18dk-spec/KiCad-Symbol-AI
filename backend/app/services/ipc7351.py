"""
IPC-7351 land-pattern calculator (pure maths, no I/O).

Given the *toleranced* package dimensions from a datasheet it returns the pad
envelope for a chosen density level, the way IPC-7351 prescribes:

    Zmax = Lmin  + 2*toe  + sqrt(Ltol^2 + F^2 + P^2)     outer edge of the pads
    Gmin = Smax  - 2*heel - sqrt(Stol^2 + F^2 + P^2)     gap between the pads
    Xmax = Wmin  + 2*side + sqrt(Wtol^2 + F^2 + P^2)     pad width

where L = lead span (tip to tip), S = inner span, W = lead width,
F = fabrication tolerance, P = placement tolerance. Tolerances of values
derived from others (S = L - 2T) are combined root-sum-square, which is what
the IPC RMS method and KiCad's footprint generator do.

The fillet-goal tables are the published IPC-7351B numbers. The tests check the
result against footprints from KiCad's official library.

Pad centre / size from the envelope:
    centre = (Zmax + Gmin) / 4        (distance from the package centre)
    length = (Zmax - Gmin) / 2
    width  = Xmax
"""

from __future__ import annotations

import math
from dataclasses import dataclass

EP_CLEARANCE = 0.20   # minimum copper gap between an exposed pad and the lead pads, mm
FAB_TOL = 0.10        # F: fabrication tolerance, mm
PLACE_TOL = 0.05      # P: placement tolerance, mm
DENSITIES = ("least", "nominal", "most")   # IPC levels C, B, A

# toe / heel / side fillet goals, courtyard excess; "round" = rounding grid
FILLETS: dict[str, dict] = {
    "gullwing_coarse": {  # pitch > 0.625 mm
        "least":   dict(toe=0.15, heel=0.25, side=0.01, courtyard=0.10),
        "nominal": dict(toe=0.35, heel=0.35, side=0.03, courtyard=0.25),
        "most":    dict(toe=0.55, heel=0.45, side=0.05, courtyard=0.50),
        "round": dict(toe=0.05, heel=0.05, side=0.05),
    },
    "gullwing_fine": {    # pitch <= 0.625 mm
        "least":   dict(toe=0.15, heel=0.25, side=-0.04, courtyard=0.10),
        "nominal": dict(toe=0.35, heel=0.35, side=-0.02, courtyard=0.25),
        "most":    dict(toe=0.55, heel=0.45, side=0.01, courtyard=0.50),
        "round": dict(toe=0.05, heel=0.05, side=0.05),
    },
    "j_lead": {
        "least":   dict(toe=-0.10, heel=0.15, side=0.01, courtyard=0.10),
        "nominal": dict(toe=0.00, heel=0.35, side=0.03, courtyard=0.25),
        "most":    dict(toe=0.10, heel=0.25, side=0.05, courtyard=0.50),
        "round": dict(toe=0.05, heel=0.05, side=0.05),
    },
    "no_lead": {          # DFN / QFN, toe fillet on the package edge
        "least":   dict(toe=0.20, heel=0.0, side=-0.04, courtyard=0.10),
        "nominal": dict(toe=0.30, heel=0.0, side=-0.04, courtyard=0.25),
        "most":    dict(toe=0.40, heel=0.0, side=-0.04, courtyard=0.50),
        "round": dict(toe=0.05, heel=0.05, side=0.05),
    },
    "chip_small": {       # chip parts smaller than 0603 (1608 metric)
        "least":   dict(toe=0.10, heel=0.0, side=-0.05, courtyard=0.10),
        "nominal": dict(toe=0.20, heel=0.0, side=0.00, courtyard=0.15),
        "most":    dict(toe=0.30, heel=0.0, side=0.05, courtyard=0.20),
        "round": dict(toe=0.02, heel=0.02, side=0.02),
    },
    "chip": {             # 0603 and larger
        "least":   dict(toe=0.15, heel=0.0, side=-0.05, courtyard=0.10),
        "nominal": dict(toe=0.35, heel=0.0, side=0.00, courtyard=0.25),
        "most":    dict(toe=0.55, heel=0.0, side=0.05, courtyard=0.50),
        "round": dict(toe=0.05, heel=0.05, side=0.05),
    },
}


class IpcError(ValueError):
    """Raised for dimensions that cannot describe a physical package."""


@dataclass(frozen=True)
class Tol:
    """A dimension with minimum / maximum from the datasheet."""
    min: float
    max: float

    def __post_init__(self):
        if not (self.min > 0 and self.max > 0):
            raise IpcError(f"dimension must be positive (min {self.min}, max {self.max})")
        if self.max < self.min:
            raise IpcError(f"max {self.max} is smaller than min {self.min}")

    @property
    def nominal(self) -> float:
        return (self.min + self.max) / 2

    @property
    def spread(self) -> float:
        return self.max - self.min

    @staticmethod
    def of(nominal: float, plus_minus: float = 0.0) -> "Tol":
        if plus_minus < 0:
            raise IpcError("tolerance must not be negative")
        return Tol(nominal - plus_minus, nominal + plus_minus)


@dataclass(frozen=True)
class Land:
    """Pad envelope from the IPC equations (all mm)."""
    z: float          # outer-to-outer extent
    g: float          # gap between the two pad rows
    x: float          # pad width
    courtyard: float  # courtyard excess for the density used

    @property
    def centre(self) -> float:
        return (self.z + self.g) / 4

    @property
    def length(self) -> float:
        return (self.z - self.g) / 2


def _base(value: float, base: float) -> float:
    return round(value / base) * base


def _rss(*values: float) -> float:
    return math.sqrt(sum(v * v for v in values))


def _check_density(density: str) -> None:
    if density not in DENSITIES:
        raise IpcError(f"density must be one of {', '.join(DENSITIES)} (got {density!r})")


def fillet_table(kind: str, density: str = "nominal") -> dict:
    _check_density(density)
    if kind not in FILLETS:
        raise IpcError(f"unknown lead type {kind!r}")
    return dict(FILLETS[kind][density])


def gullwing_kind(pitch: float) -> str:
    return "gullwing_coarse" if pitch > 0.625 else "gullwing_fine"


def _land(kind: str, density: str, outer: Tol, inner: Tol, inner_tol_rss: float, width: Tol,
          fab: float, place: float, heel_reduction: float = 0.0, ep: float | None = None) -> Land:
    f = fillet_table(kind, density)
    rnd = FILLETS[kind]["round"]
    outer_rss = outer.spread
    outer_mid = outer.min + (outer.spread - outer_rss) / 2
    z = outer_mid + 2 * f["toe"] + _rss(outer_rss, fab, place)
    # RSS method: S is shrunk toward its middle, so take the maximum minus the saved part
    inner_max = inner.max - (inner.spread - inner_tol_rss) / 2
    g = inner_max - 2 * f["heel"] + 2 * heel_reduction - _rss(inner_tol_rss, fab, place)
    x = width.min + 2 * f["side"] + _rss(width.spread, fab, place)
    z, g, x = _base(z, rnd["toe"]), _base(g, rnd["heel"]), _base(x, rnd["side"])
    if ep and g - 2 * EP_CLEARANCE < ep:   # keep clear of the exposed pad: pull the heel back
        g = round(ep + 2 * EP_CLEARANCE, 4)
    if g <= 0:
        raise IpcError("the computed gap between the pad rows is not positive -- check the lead dimensions")
    if z <= g:
        raise IpcError("the pads would have no length -- check the lead dimensions")
    return Land(z=round(z, 4), g=round(g, 4), x=round(x, 4), courtyard=f["courtyard"])


def inner_from_lead_length(span: Tol, lead_len: Tol) -> tuple[Tol, float]:
    """S = L - 2T with its RSS tolerance (T counts twice, as in IPC)."""
    inner = Tol(span.min - 2 * lead_len.max, span.max - 2 * lead_len.min)
    if inner.min <= 0:
        raise IpcError("lead length is longer than half the lead span -- check the datasheet values")
    return inner, _rss(span.spread, lead_len.spread * math.sqrt(2))


def gullwing(span: Tol, width: Tol, *, lead_len: Tol | None = None, inner: Tol | None = None,
             pitch: float = 1.27, density: str = "nominal", fab: float = FAB_TOL,
             place: float = PLACE_TOL, kind: str | None = None, heel_reduction: float = 0.0,
             ep: float | None = None) -> Land:
    """Gull-wing leads (SOIC, SSOP, TSSOP, QFP, SOT-23 ...)."""
    if (lead_len is None) == (inner is None):
        raise IpcError("give either the lead length or the inner span, not both and not neither")
    if inner is not None:
        inner_rss = inner.spread
    else:
        inner, inner_rss = inner_from_lead_length(span, lead_len)
    return _land(kind or gullwing_kind(pitch), density, span, inner, inner_rss, width, fab, place,
                 heel_reduction, ep)


def j_lead(span: Tol, width: Tol, *, lead_len: Tol | None = None, inner: Tol | None = None,
           density: str = "nominal", fab: float = FAB_TOL, place: float = PLACE_TOL) -> Land:
    return gullwing(span, width, lead_len=lead_len, inner=inner, density=density, fab=fab, place=place,
                    kind="j_lead")


def no_lead(body: Tol, width: Tol, lead_len: Tol, *, pull_back: float = 0.0, density: str = "nominal",
            fab: float = FAB_TOL, place: float = PLACE_TOL, heel_reduction: float = 0.0,
            ep: float | None = None) -> Land:
    """Flat no-lead (QFN, DFN, SON): terminals end at (or just inside) the body edge."""
    if pull_back < 0:
        raise IpcError("pull-back must not be negative")
    outer = Tol(body.min - 2 * pull_back, body.max - 2 * pull_back)
    inner, inner_rss = inner_from_lead_length(outer, lead_len)
    return _land("no_lead", density, outer, inner, inner_rss, width, fab, place, heel_reduction, ep)


def chip(length: Tol, width: Tol, terminal: Tol | None = None, *, inner: Tol | None = None,
         metric_code: int = 1608, density: str = "nominal", fab: float = FAB_TOL,
         place: float = PLACE_TOL) -> Land:
    """Two-terminal chip parts (R, C, L, diodes in chip form).

    Give either the terminal length or the datasheet's gap between the terminals (``inner``).
    ``metric_code`` selects the "smaller than 0603" fillet table.
    """
    if (terminal is None) == (inner is None):
        raise IpcError("give either the terminal length or the terminal gap, not both and not neither")
    kind = "chip_small" if metric_code < 1608 else "chip"
    if inner is not None:
        return _land(kind, density, length, inner, inner.spread, width, fab, place)
    inner, inner_rss = inner_from_lead_length(length, terminal)
    return _land(kind, density, length, inner, inner_rss, width, fab, place)
