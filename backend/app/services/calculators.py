"""
PCB / RF / embedded design calculators.

Every calculator is a small pure function with declared inputs, so the API can describe it to the UI
(``catalog()``) and run it (``run()``). Formulas are the published ones named in each ``formula`` string;
approximations (IPC-2141 impedance, IPC-2221 current) say so. Results are engineering estimates --
confirm critical values with your fabricator's stackup / field solver.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable

MU0 = 4e-7 * math.pi
OZ_MM = {"0.5": 0.0175, "1": 0.035, "2": 0.070}          # copper thickness per weight, mm
MM_PER_MIL = 0.0254


class CalcError(ValueError):
    """Raised for an input the formula cannot handle."""


@dataclass(frozen=True)
class Field_:
    key: str
    label: str
    unit: str = ""
    default: float | str = 0
    options: tuple[tuple[str, str], ...] = ()   # (value, label) for a select
    min: float | None = None
    max: float | None = None
    step: float | str = "any"
    hint: str = ""

    @property
    def is_select(self) -> bool:
        return bool(self.options)


@dataclass
class Out:
    label: str
    value: float | str
    unit: str = ""
    status: str | None = None     # pass | warn | fail
    note: str = ""


@dataclass(frozen=True)
class Calc:
    id: str
    title: str
    category: str        # rf | embedded | pcb
    standard: str
    summary: str
    formula: str
    inputs: tuple[Field_, ...]
    fn: Callable[[dict], list[Out]] = field(repr=False, compare=False)


CATEGORIES = {"rf": "RF & Signal", "embedded": "Embedded Systems", "pcb": "PCB & Library"}


def _num(v: dict, key: str, *, positive: bool = True, allow_zero: bool = False) -> float:
    try:
        x = float(v[key])
    except (KeyError, TypeError, ValueError):
        raise CalcError(f"'{key}' must be a number") from None
    if not math.isfinite(x):
        raise CalcError(f"'{key}' must be a finite number")
    if positive and (x < 0 or (x == 0 and not allow_zero)):
        raise CalcError(f"'{key}' must be greater than 0" if not allow_zero else f"'{key}' must not be negative")
    return x


def _choice(v: dict, key: str, allowed: dict):
    k = str(v.get(key, ""))
    if k not in allowed:
        raise CalcError(f"'{key}' must be one of: {', '.join(allowed)}")
    return allowed[k]


def _r(x: float, digits: int = 4) -> float:
    return round(x, digits) + 0.0


# --------------------------------------------------------------------------------------------- RF & signal

def microstrip(v: dict) -> list[Out]:
    w, h, t, er = _num(v, "w"), _num(v, "h"), _num(v, "t"), _num(v, "er")
    if er < 1:
        raise CalcError("dielectric constant must be at least 1")
    arg = 5.98 * h / (0.8 * w + t)
    if arg <= 1:
        raise CalcError("trace is too wide for this dielectric height (the IPC-2141 formula does not apply)")
    z0 = 87 / math.sqrt(er + 1.41) * math.log(arg)
    ratio = w / h
    tpd_ns_ft = 1.017 * math.sqrt(0.475 * er + 0.67)
    ok = 0.1 <= ratio <= 2.0 and 1 < er < 15
    return [Out("Characteristic impedance Z0", _r(z0, 2), "Ω", "pass" if ok else "warn",
                "" if ok else "outside the formula's validity range (0.1 < W/H < 2, 1 < εr < 15): treat as rough"),
            Out("W/H ratio", _r(ratio, 3)),
            Out("Propagation delay", _r(tpd_ns_ft * 1000 / 304.8, 2), "ps/mm")]


def power_convert(v: dict) -> list[Out]:
    x = _num(v, "value", positive=False)
    unit = str(v.get("unit", ""))
    z = _num(v, "z")
    if unit == "dbm":
        p = 10 ** (x / 10) / 1000
    elif unit == "w":
        p = x
    elif unit == "mw":
        p = x / 1000
    elif unit == "vrms":
        p = x * x / z
    else:
        raise CalcError("unit must be one of: dbm, w, mw, vrms")
    if p <= 0:
        raise CalcError("power must be greater than 0")
    vrms = math.sqrt(p * z)
    return [Out("Power", _r(p * 1000, 6), "mW"), Out("Power", _r(p, 9), "W"),
            Out("Level", _r(10 * math.log10(p * 1000), 3), "dBm"),
            Out("Voltage (RMS)", _r(vrms, 5), "V"), Out("Voltage (peak-to-peak)", _r(vrms * 2 * math.sqrt(2), 5), "V")]


RESISTIVITY = {"copper": 1.68e-8, "silver": 1.59e-8, "aluminum": 2.82e-8, "gold": 2.44e-8}
FREQ_UNIT = {"khz": 1e3, "mhz": 1e6, "ghz": 1e9}


def skin_depth(v: dict) -> list[Out]:
    f = _num(v, "f") * _choice(v, "f_unit", FREQ_UNIT)
    rho = _choice(v, "material", RESISTIVITY)
    mur = _num(v, "mur")
    delta = math.sqrt(rho / (math.pi * f * MU0 * mur))
    return [Out("Skin depth δ", _r(delta * 1e6, 3), "µm"),
            Out("Conductor thickness for 5δ (≈99% of current)", _r(5 * delta * 1e6, 2), "µm")]


def lc_resonance(v: dict) -> list[Out]:
    l, c = _num(v, "l") * 1e-6, _num(v, "c") * 1e-9
    f = 1 / (2 * math.pi * math.sqrt(l * c))
    z = math.sqrt(l / c)
    return [Out("Resonant frequency", _r(f / 1e3, 4), "kHz"), Out("Characteristic impedance √(L/C)", _r(z, 3), "Ω")]


def stackup_impedance(v: dict) -> list[Out]:
    kind = str(v.get("kind", ""))
    w, h, er = _num(v, "w"), _num(v, "h"), _num(v, "er")
    t = _choice(v, "oz", OZ_MM)
    s = _num(v, "s")
    if kind == "microstrip":
        arg = 5.98 * h / (0.8 * w + t)
        if arg <= 1:
            raise CalcError("trace is too wide for this height")
        z0 = 87 / math.sqrt(er + 1.41) * math.log(arg)
        zd = 2 * z0 * (1 - 0.48 * math.exp(-0.96 * s / h))
    elif kind == "stripline":
        arg = 4 * h / (0.67 * math.pi * (0.8 * w + t))
        if arg <= 1:
            raise CalcError("trace is too wide for this plane spacing")
        z0 = 60 / math.sqrt(er) * math.log(arg)
        zd = 2 * z0 * (1 - 0.347 * math.exp(-2.9 * s / h))
    else:
        raise CalcError("kind must be microstrip or stripline")
    return [Out("Single-ended impedance", _r(z0, 2), "Ω", note="IPC-2141 approximation"),
            Out("Differential impedance", _r(zd, 2), "Ω", note="edge-coupled pair; approximation"),
            Out("Deviation of Zdiff from 100 Ω", _r((zd - 100) / 100 * 100, 1), "%",
                "pass" if abs(zd - 100) <= 10 else "warn")]


# ------------------------------------------------------------------------------------------------ embedded

def voltage_divider(v: dict) -> list[Out]:
    vin, r1, r2 = _num(v, "vin", positive=False), _num(v, "r1") * 1e3, _num(v, "r2") * 1e3
    vout = vin * r2 / (r1 + r2)
    i = vin / (r1 + r2)
    return [Out("Output voltage", _r(vout, 4), "V"), Out("Divider current", _r(i * 1e3, 4), "mA"),
            Out("Power dissipated", _r(vin * i * 1e3, 4), "mW"), Out("Ratio Vout/Vin", _r(r2 / (r1 + r2), 5))]


def rc_filter(v: dict) -> list[Out]:
    r, c = _num(v, "r") * 1e3, _num(v, "c") * 1e-9
    return [Out("Cut-off frequency fc", _r(1 / (2 * math.pi * r * c), 3), "Hz"),
            Out("Time constant τ", _r(r * c * 1e3, 6), "ms"),
            Out("10-90% rise time (2.2 τ)", _r(2.2 * r * c * 1e3, 6), "ms")]


def uart_baud(v: dict) -> list[Out]:
    clk = _num(v, "clk") * 1e6
    baud = _num(v, "baud")
    os_ = _choice(v, "oversampling", {"16": 16, "8": 8})
    div = round(clk / (os_ * baud))
    if div < 1:
        raise CalcError("clock is too slow for this baud rate and oversampling")
    actual = clk / (os_ * div)
    err = (actual - baud) / baud * 100
    status = "pass" if abs(err) <= 2.0 else "warn" if abs(err) <= 3.0 else "fail"
    return [Out("Divisor", div), Out("Actual baud rate", _r(actual, 1), "baud"),
            Out("Error", _r(err, 2), "%", status, "rule of thumb: keep |error| below 2 % (3 % is the absolute limit)")]


def decoupling(v: dict) -> list[Out]:
    vcc, di, drop, f = _num(v, "vcc"), _num(v, "di") / 1000, _num(v, "drop"), _num(v, "f") * 1e6
    dv = vcc * drop / 100
    dt = 1 / (2 * f)
    c = di * dt / dv
    return [Out("Minimum capacitance", _r(c * 1e6, 4), "µF"), Out("Allowed supply droop", _r(dv * 1000, 2), "mV"),
            Out("Charge window Δt = 1/(2f)", _r(dt * 1e9, 2), "ns", note="C = ΔI·Δt / ΔV")]


# ------------------------------------------------------------------------------------------------ PCB / library

def annular_ring(v: dict) -> list[Out]:
    pad, hole = _num(v, "pad"), _num(v, "hole")
    tol, reg, floor = _num(v, "hole_tol", allow_zero=True), _num(v, "registration", allow_zero=True), _num(v, "min_ring")
    if pad <= hole:
        raise CalcError("pad diameter must be larger than the hole")
    ring = (pad - hole) / 2
    worst = round(ring - tol - reg, 9)
    status = "pass" if worst >= round(floor, 9) else "fail"
    return [Out("Nominal annular ring", _r(ring, 3), "mm"), Out("Worst-case ring", _r(worst, 3), "mm", status),
            Out("Margin over your fab's minimum", _r(round(worst - floor, 9), 3), "mm", status)]


def solder_mask(v: dict) -> list[Out]:
    pad, pitch, exp = _num(v, "pad"), _num(v, "pitch"), _num(v, "expansion", allow_zero=True)
    style = str(v.get("style", ""))
    dam_min = _num(v, "min_dam")
    if style == "nsmd":
        aperture = pad + 2 * exp
    elif style == "smd":
        aperture = pad - 2 * exp
    else:
        raise CalcError("style must be nsmd or smd")
    dam = round(pitch - aperture if style == "nsmd" else pitch - pad, 9)
    return [Out("Mask aperture", _r(aperture, 3), "mm"),
            Out("Mask dam between pads", _r(dam, 3), "mm", "pass" if dam >= round(dam_min, 9) else "fail",
                f"your fab's minimum dam: {dam_min:g} mm")]


def paste_reduction(v: dict) -> list[Out]:
    length, width, cov = _num(v, "length"), _num(v, "width"), _num(v, "coverage")
    k = int(_choice(v, "grid", {"1": 1, "2": 2, "3": 3, "4": 4}))
    thick = _num(v, "stencil")
    if cov > 100:
        raise CalcError("coverage cannot exceed 100 %")
    total = length * width * cov / 100
    per = total / (k * k)
    side = math.sqrt(per)
    ar = (side * side) / (4 * side * thick)    # area ratio of a square aperture = side / (4 t)
    return [Out("Aperture (square window)", _r(side, 3), "mm"), Out("Window pitch (x / y)", f"{length / k:.3f} / {width / k:.3f}", "mm"),
            Out("Total paste coverage", _r(total / (length * width) * 100, 2), "%"),
            Out("Area ratio", _r(ar, 3), "", "pass" if ar >= 0.66 else "warn", "IPC-7525: ≥ 0.66 releases reliably")]


def copper_balance(v: dict) -> list[Out]:
    d = [_num(v, f"l{i}", positive=False) for i in range(1, 7)]
    if any(x < 0 or x > 100 for x in d):
        raise CalcError("copper density must be between 0 and 100 %")
    pairs = [(d[0], d[5]), (d[1], d[4]), (d[2], d[3])]
    worst = max(abs(a - b) for a, b in pairs)
    status = "pass" if worst <= 10 else "warn" if worst <= 20 else "fail"
    risk = {"pass": "Low risk", "warn": "Medium risk", "fail": "High risk (bow / twist)"}[status]
    return [Out("Largest mirror-pair difference", _r(worst, 1), "%", status, "rule of thumb: ≤ 10 % low, ≤ 20 % medium"),
            Out("Warp risk", risk, "", status), Out("Average copper", _r(sum(d) / 6, 1), "%")]


def drill_aspect(v: dict) -> list[Out]:
    thick, drill = _num(v, "thickness"), _num(v, "drill")
    kind = str(v.get("via", ""))
    ratio = thick / drill
    if kind == "pth":
        limit, adv = 8.0, 10.0
        status = "pass" if ratio <= limit else "warn" if ratio <= adv else "fail"
    elif kind == "microvia":
        limit = adv = 0.75
        status = "pass" if ratio <= limit else "fail"
    else:
        raise CalcError("via must be pth or microvia")
    return [Out("Aspect ratio", f"{ratio:.2f}:1", "", status, f"typical standard limit {limit:g}:1"),
            Out("Largest board thickness at this drill", _r(drill * limit, 3), "mm")]


def trace_width(v: dict) -> list[Out]:
    i, dt = _num(v, "i"), _num(v, "dt")
    t_mm = _choice(v, "oz", OZ_MM)
    k = _choice(v, "layer", {"external": 0.048, "internal": 0.024})
    area_mil2 = (i / (k * dt ** 0.44)) ** (1 / 0.725)
    t_mil = t_mm / MM_PER_MIL
    w_mil = area_mil2 / t_mil
    rho = 1.68e-8
    r_per_cm = rho * 0.01 / ((w_mil * MM_PER_MIL * 1e-3) * (t_mm * 1e-3)) * 1000
    return [Out("Minimum trace width", _r(w_mil * MM_PER_MIL, 3), "mm"), Out("Minimum trace width", _r(w_mil, 2), "mil"),
            Out("Cross-section", _r(area_mil2, 2), "mil²"), Out("Resistance per cm (20 °C)", _r(r_per_cm, 3), "mΩ/cm")]


def via_current(v: dict) -> list[Out]:
    d, t, dt, length = _num(v, "drill"), _num(v, "plating"), _num(v, "dt"), _num(v, "length")
    area_mm2 = math.pi * t * (d + t)
    area_mil2 = area_mm2 / MM_PER_MIL ** 2
    imax = 0.024 * dt ** 0.44 * area_mil2 ** 0.725
    r = 1.68e-8 * (length * 1e-3) / (area_mm2 * 1e-6)
    return [Out("Maximum current", _r(imax, 3), "A", note="IPC-2221 internal-layer constant (conservative)"),
            Out("Barrel cross-section", _r(area_mm2, 5), "mm²"), Out("Barrel resistance", _r(r * 1000, 3), "mΩ")]


def _i(key, label, unit="", default=0, **kw):
    return Field_(key, label, unit, default, **kw)


def _sel(key, label, options, default):
    return Field_(key, label, "", default, options=tuple(options))


OZ_OPTS = (("0.5", "0.5 oz"), ("1", "1 oz"), ("2", "2 oz"))

CALCULATORS: tuple[Calc, ...] = (
    Calc("microstrip", "Microstrip Impedance", "rf", "IPC-2141", "Single-ended trace over a ground plane.",
         "Z0 = 87 / √(εr + 1.41) · ln(5.98·H / (0.8·W + T))",
         (_i("w", "Trace width W", "mm", 0.35), _i("h", "Dielectric height H", "mm", 0.2),
          _i("t", "Copper thickness T", "mm", 0.035), _i("er", "Dielectric constant εr", "", 4.5)), microstrip),
    Calc("power", "Power Converter", "rf", "—", "Convert between dBm, W, mW and Vrms at a system impedance.",
         "P = 10^(dBm/10) mW;  P = V² / Z",
         (_i("value", "Value", "", 0), _sel("unit", "Unit", (("dbm", "dBm"), ("w", "W"), ("mw", "mW"), ("vrms", "Vrms")), "dbm"),
          _i("z", "System impedance", "Ω", 50)), power_convert),
    Calc("skin", "Skin Depth", "rf", "—", "How deep RF current penetrates a conductor.",
         "δ = √(ρ / (π · f · μ0 · μr))",
         (_i("f", "Frequency", "", 1), _sel("f_unit", "Unit", (("khz", "kHz"), ("mhz", "MHz"), ("ghz", "GHz")), "mhz"),
          _sel("material", "Material", tuple((k, k.title()) for k in RESISTIVITY), "copper"),
          _i("mur", "Relative permeability μr", "", 1)), skin_depth),
    Calc("lc", "LC Resonant Frequency", "rf", "—", "Resonance of an ideal LC tank.", "f = 1 / (2π √(L·C))",
         (_i("l", "Inductance L", "µH", 1000), _i("c", "Capacitance C", "nF", 10)), lc_resonance),
    Calc("stackup", "Stackup Impedance", "pcb", "IPC-2141", "Single-ended and differential impedance, microstrip or stripline.",
         "Microstrip: Zd = 2·Z0·(1 − 0.48·e^(−0.96 s/H));  stripline: Z0 = 60/√εr · ln(4b / (0.67π(0.8W + T)))",
         (_sel("kind", "Structure", (("microstrip", "Microstrip"), ("stripline", "Stripline")), "microstrip"),
          _i("w", "Trace width", "mm", 0.15), _i("h", "Height to plane (b for stripline)", "mm", 0.1),
          _sel("oz", "Copper weight", OZ_OPTS, "1"), _i("er", "Dielectric constant εr", "", 4.2),
          _i("s", "Pair spacing", "mm", 0.15)), stackup_impedance),
    Calc("divider", "Voltage Divider", "embedded", "—", "Two-resistor divider.", "Vout = Vin · R2 / (R1 + R2)",
         (_i("vin", "Vin", "V", 5), _i("r1", "R1", "kΩ", 10), _i("r2", "R2", "kΩ", 10)), voltage_divider),
    Calc("rc", "RC Filter", "embedded", "—", "First-order low-pass.", "fc = 1 / (2π R C);  τ = R C",
         (_i("r", "R", "kΩ", 1), _i("c", "C", "nF", 1000)), rc_filter),
    Calc("uart", "UART Baud-Rate Error", "embedded", "—", "Will your MCU clock hit the baud rate?",
         "divisor = round(fclk / (N · baud));  error = actual / baud − 1",
         (_i("clk", "MCU clock", "MHz", 16), _i("baud", "Desired baud rate", "baud", 115200),
          _sel("oversampling", "Oversampling N", (("16", "16×"), ("8", "8×")), "16")), uart_baud),
    Calc("decoupling", "Decoupling Capacitor", "pcb", "—", "Local capacitance to ride through a current step.",
         "C = ΔI · Δt / ΔV,  Δt = 1 / (2f),  ΔV = Vcc · droop%",
         (_i("vcc", "Vcc", "V", 3.3), _i("di", "Transient current ΔI", "mA", 100),
          _i("drop", "Allowed drop", "%", 5), _i("f", "Switching frequency", "MHz", 10)), decoupling),
    Calc("annular", "Annular Ring", "pcb", "IPC-2221", "Copper left around a drilled hole.",
         "ring = (pad − hole) / 2;  worst case = ring − hole tolerance − registration",
         (_i("pad", "Pad diameter", "mm", 0.6), _i("hole", "Finished hole", "mm", 0.3),
          _i("hole_tol", "Drill tolerance", "mm", 0.05, hint="your fab's drill tolerance"),
          _i("registration", "Layer registration", "mm", 0.05), _i("min_ring", "Fab minimum ring", "mm", 0.1,
                                                                    hint="set your fabricator's value")), annular_ring),
    Calc("mask", "Solder Mask Expansion", "pcb", "IPC-7351", "Mask opening and the dam left between pads.",
         "NSMD aperture = pad + 2·expansion;  dam = pitch − aperture",
         (_i("pad", "Pad width", "mm", 0.3), _i("pitch", "Pad pitch", "mm", 0.5),
          _sel("style", "Mask style", (("nsmd", "NSMD"), ("smd", "SMD")), "nsmd"),
          _i("expansion", "Expansion per side", "mm", 0.05), _i("min_dam", "Fab minimum dam", "mm", 0.1)), solder_mask),
    Calc("paste", "Paste Mask Reduction", "pcb", "IPC-7525", "Window pattern for an exposed thermal pad.",
         "aperture area = coverage · L · W / n²;  area ratio = side / (4 · stencil thickness)",
         (_i("length", "Thermal pad L", "mm", 3.2), _i("width", "Thermal pad W", "mm", 3.2),
          _i("coverage", "Target coverage", "%", 65), _sel("grid", "Window grid", (("1", "1×1"), ("2", "2×2"), ("3", "3×3"), ("4", "4×4")), "3"),
          _i("stencil", "Stencil thickness", "mm", 0.125)), paste_reduction),
    Calc("copper", "Copper Balance", "pcb", "—", "Mirror-pair copper density on a 6-layer stack-up.",
         "max |Ln − L(7−n)|; ≤ 10 % low risk, ≤ 20 % medium",
         tuple(_i(f"l{i}", f"Layer {i} density", "%", 50, min=0, max=100) for i in range(1, 7)), copper_balance),
    Calc("aspect", "Drill Aspect Ratio", "pcb", "IPC-6012", "Board thickness over drill diameter.",
         "ratio = board thickness / drill;  typical limit 8:1 (PTH)",
         (_sel("via", "Via type", (("pth", "Plated through hole"), ("microvia", "Microvia")), "pth"),
          _i("thickness", "Board thickness", "mm", 1.6), _i("drill", "Drill diameter", "mm", 0.2)), drill_aspect),
    Calc("trace", "Trace Width", "pcb", "IPC-2221", "Minimum width for a current and temperature rise.",
         "A = (I / (k · ΔT^0.44))^(1/0.725) mil²;  width = A / thickness;  k = 0.048 external, 0.024 internal",
         (_i("i", "Current", "A", 1), _i("dt", "Temperature rise", "°C", 10), _sel("oz", "Copper weight", OZ_OPTS, "1"),
          _sel("layer", "Layer", (("external", "External"), ("internal", "Internal")), "external")), trace_width),
    Calc("via", "Via Current Capacity", "pcb", "IPC-2221", "Current a plated barrel can carry.",
         "A = π·t·(d + t);  I = 0.024 · ΔT^0.44 · A^0.725 (A in mil²)",
         (_i("drill", "Drill diameter", "mm", 0.3), _i("plating", "Plating thickness", "mm", 0.025),
          _i("dt", "Temperature rise", "°C", 10), _i("length", "Barrel length (board thickness)", "mm", 1.6)), via_current),
)

BY_ID = {c.id: c for c in CALCULATORS}
assert len(BY_ID) == len(CALCULATORS)


def catalog() -> list[dict]:
    out = []
    for c in CALCULATORS:
        out.append({
            "id": c.id, "title": c.title, "category": c.category, "standard": c.standard, "summary": c.summary,
            "formula": c.formula,
            "inputs": [{"key": f.key, "label": f.label, "unit": f.unit, "default": f.default, "hint": f.hint,
                        "options": [{"value": a, "label": b} for a, b in f.options], "min": f.min, "max": f.max}
                       for f in c.inputs],
        })
    return out


def run(calc_id: str, values: dict) -> list[dict]:
    calc = BY_ID.get(calc_id)
    if calc is None:
        raise CalcError(f"unknown calculator '{calc_id}'")
    try:
        outs = calc.fn(values)
    except ZeroDivisionError as exc:
        raise CalcError("a value of zero makes this formula undefined") from exc
    return [{"label": o.label, "value": o.value, "unit": o.unit, "status": o.status, "note": o.note} for o in outs]
