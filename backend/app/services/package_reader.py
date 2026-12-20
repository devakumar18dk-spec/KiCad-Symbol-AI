"""Read the package (family, pin count, pitch, body size) from datasheet text -- as SUGGESTIONS the user confirms.

Two independent readers, then cross-checked:
  1. a deterministic scanner for package names ("SOIC-8", "8-TSSOP", "SOT-23-5"...) and "<n> mm pitch";
  2. an AI reader for what a regex cannot see (body width/length, which package a table row belongs to).

Safety rules (same philosophy as ai_reviewer.py):
  * Every AI value must come with an `evidence` quote that literally occurs in the datasheet text we sent AND contains
    the claimed number / package name. Anything else is dropped and counted -- never shown.
  * Package pin count must agree with the symbol (QFN may have one extra exposed-pad pin); otherwise the candidate is rejected.
  * Pitch and body size must be physically plausible for the family.
  * A candidate is only offered if the footprint generator can actually build it.
  * Nothing is applied by read_package(); select_candidate() only picks one when the evidence leaves no real doubt.
    Several packages in one datasheet -> several candidates, the person picks.

Deterministic dimension reading (datasheet_dims.py) works offline: JEDEC-style outline tables (D, E, E1, e, L, b, E2/D2) and
"SOIC (8) 4.9 mm x 3.9 mm" size lines feed pitch / body / lead / exposed-pad values, each with its quote. For packages that
are in the dimension catalog the table is used to CONFIRM the catalog entry (a disagreement is a failed check, not an
override); for packages that are not, the table's own lead dimensions drive the IPC-7351 calculation.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Callable

from app.services import datasheet_dims, package_catalog
from app.services.footprint_generator import (
    CHIP_SIZES, FAMILIES, FootprintError, FootprintSpec, build_footprint, template_leads,
)
from app.services.vision_providers.parsing import parse_json_text

MAX_TEXT_CHARS = 7000
MAX_CANDIDATES = 6

# NOTE: names are matched case-sensitively (datasheets print them in capitals; 'so 8' in prose must not match)
# datasheet package name -> (generator family, note)
NAME_TO_FAMILY: dict[str, tuple[str, str]] = {
    "DIP": ("dip", ""), "PDIP": ("dip", ""), "CDIP": ("dip", ""),
    "SOIC": ("soic", ""), "SOP": ("soic", ""), "SO": ("soic", ""),
    "TSSOP": ("tssop", ""), "HTSSOP": ("tssop", "exposed pad not drawn"),
    "SSOP": ("ssop", ""), "QSOP": ("ssop", ""),
    "MSOP": ("msop", ""), "VSSOP": ("msop", ""),
    "SOT-23": ("sot23", ""), "SOT23": ("sot23", ""),
    "QFP": ("qfp", ""), "LQFP": ("qfp", ""), "TQFP": ("qfp", ""), "PQFP": ("qfp", ""), "VQFP": ("qfp", ""),
    "QFN": ("qfn", ""), "VQFN": ("qfn", ""), "WQFN": ("qfn", ""), "UQFN": ("qfn", ""),
    "DFN": ("dfn", ""), "SON": ("dfn", ""), "WSON": ("dfn", ""), "VSON": ("dfn", ""), "UDFN": ("dfn", ""),
}
QFP_VARIANT = {"LQFP": "lqfp", "TQFP": "tqfp", "PQFP": "pqfp", "VQFP": "vqfp"}
UNSUPPORTED = ("BGA", "WLCSP", "LGA", "CSP")
# package names that map to a fixed template (diode / power families): (regex, family, template key)
TEMPLATE_NAMES: list[tuple[str, str, str]] = [
    (r"SOD[-\s]?123F", "diode", "sod123f"), (r"SOD[-\s]?123", "diode", "sod123"),
    (r"SOD[-\s]?323", "diode", "sod323"), (r"SOD[-\s]?523", "diode", "sod523"),
    (r"SMA|DO-214AC", "diode", "sma"), (r"SMB|DO-214AA", "diode", "smb"), (r"SMC|DO-214AB", "diode", "smc"),
    (r"SOT[-\s]?223[-\s]?5", "power", "sot223-5"), (r"SOT[-\s]?223", "power", "sot223"),
    (r"SOT[-\s]?89", "power", "sot89"), (r"SOT[-\s]?363|SC[-\s]?70[-\s]?6", "power", "sot363"),
    (r"SOT[-\s]?323|SC[-\s]?70", "power", "sot323"), (r"TO[-\s]?252|DPAK", "power", "to252"),
    (r"TO[-\s]?263|D2PAK", "power", "to263"), (r"TO[-\s]?220", "power", "to220"),
    (r"TO[-\s]?92L", "power", "to92l"), (r"TO[-\s]?92", "power", "to92"),
]
PITCHES = {"dip": (2.54, 1.778), "soic": (1.27, 1.0, 2.54), "tssop": (0.65, 0.5, 0.4, 0.8, 0.635, 0.3),
           "ssop": (0.65, 0.635, 0.5, 0.8, 0.4, 1.27, 1.0), "msop": (0.5, 0.65, 0.4, 0.8),
           "sot23": (0.95, 0.5, 0.65), "qfp": (0.4, 0.5, 0.65, 0.8, 1.0, 0.8128),
           "qfn": (0.3, 0.4, 0.5, 0.65, 0.8, 0.9, 0.35, 0.45), "dfn": (0.3, 0.4, 0.5, 0.65, 0.8, 0.9, 0.35, 0.45)}
BODY_RANGE = {"dip": ((5.0, 12.0), (5.0, 45.0)), "soic": ((2.5, 9.0), (2.5, 20.0)), "tssop": ((1.5, 8.5), (2.0, 20.0)),
              "ssop": ((2.5, 9.0), (2.5, 20.0)), "msop": ((1.5, 5.5), (1.5, 6.0)),
              "sot23": ((0.8, 3.5), (1.4, 3.5)), "qfp": ((4.0, 30.0), (4.0, 30.0)), "qfn": ((1.0, 12.0), (1.0, 12.0)),
              "dfn": ((1.0, 6.0), (1.0, 8.0))}  # (width, length)

GULL = ("soic", "ssop", "tssop", "msop")
NOLEAD = ("qfn", "dfn")
EXTRA_KEYS = ("lead_span", "span_tol", "lead_len", "lead_len_tol", "lead_width", "lead_width_tol", "ep_width", "ep_height")  # optional refinements
TEMPLATE_KEYS_ALLOWED_EXTRA_PIN = {"power": 1}   # a tab / heat-slug is often drawn as one more symbol pin

_NAMES = "|".join(sorted((re.escape(n) for n in NAME_TO_FAMILY), key=len, reverse=True))
RE_NAME_FIRST = re.compile(r"(?<![A-Za-z0-9])(%s)[-_ ]?\(?(\d{1,3})(?!\d|\.\d|\s*(?:mm|mil|V\b))" % _NAMES)
RE_COUNT_FIRST = re.compile(r"(?<![A-Za-z0-9.])(\d{1,3})[-_ ]?(?:pin[-_ ])?(%s)(?![A-Za-z0-9])" % _NAMES)
RE_NAME_PAREN = re.compile(r"\(\s*(%s)\s*[,\s-]\s*(\d{1,3})\s*\)" % _NAMES)   # TI style: "D (SOIC, 8)"
RE_SOT = re.compile(r"(?<![A-Za-z0-9])SOT-?23-?(\d)?(?![0-9])")
RE_PITCH = [re.compile(r"(\d\.\d{1,3})\s*-?\s*mm\s*(?:lead\s*)?pitch", re.I), re.compile(r"pitch\s*(?:of|=|:)?\s*(\d\.\d{1,3})\s*-?\s*mm", re.I)]

SYSTEM_PROMPT = """You read a component datasheet's package information and report the package of ONE specific part.

You receive the PART NUMBER, the symbol's PIN COUNT, and DATASHEET TEXT (roughly extracted from the PDF; tables may be broken).
Report only what the text states. Respond with ONLY JSON (no markdown):
{"packages":[{"name":"SOIC-8","family":"soic","pin_count":8,"pitch_mm":1.27,"body_width_mm":3.9,"body_length_mm":4.9,
 "evidence":{"name":"quote","pitch":"quote","body_width":"quote","body_length":"quote"}}]}

Rules:
- "family" must be one of: dip, soic, ssop, tssop, msop, sot23, qfp, qfn, dfn. Omit packages of any other kind (BGA, TO-220...).
- Use null for any number the text does not state. NEVER estimate or use typical values.
- body_width_mm is the dimension ACROSS the pin rows (for SOIC the 3.90 mm one, not the 6.0 mm lead span); body_length_mm is ALONG the rows.
- Every non-null value needs an "evidence" quote copied character-for-character from the DATASHEET TEXT that contains that number or name.
- List each distinct package the datasheet offers for this pin count. If there is none, return {"packages":[]}."""


@dataclass
class Candidate:
    family: str
    pin_count: int
    label: str
    spec: dict
    sources: dict = field(default_factory=dict)   # field -> "text" | "ai" | "text+ai"
    evidence: dict = field(default_factory=dict)  # field -> quote
    notes: list[str] = field(default_factory=list)
    confidence: str = "low"                         # high | medium | low  (see grade())
    checks: list[dict] = field(default_factory=list)  # {"name", "ok": True|False|None, "detail"}
    dims_source: str = ""                           # catalog | estimated  (what the generator used)
    footprint_name: str = ""
    package_pins: int = 0


@dataclass
class Reading:
    candidates: list[Candidate] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    dropped: int = 0
    provider: str | None = None

    def as_dict(self) -> dict:
        return {"candidates": [asdict(c) for c in self.candidates], "notes": self.notes, "dropped": self.dropped, "provider": self.provider}


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _num_in(value: float, quote: str) -> bool:
    """Is `value` written in `quote`? (3.9 matches '3.90' and '3.9'; 0.65 matches '0.65'.)"""
    for m in re.finditer(r"\d+(?:\.\d+)?", quote):
        try:
            if abs(float(m.group()) - value) < 1e-9:
                return True
        except ValueError:
            continue
    return False


def pin_count_ok(symbol_pins: int, package_pins: int, family: str) -> bool:
    return package_pins == symbol_pins or (family == "qfn" and symbol_pins == package_pins + 1)  # exposed-pad pin


# ----------------------------------------------------------------- selecting the text
PACKAGE_WORDS = ("package", "pitch", "soic", "tssop", "qfn", "qfp", "sot-23", "dip", "mechanical", "dimension", "ordering",
                 "outline", "bsc", "land pattern", "msop", "ssop", "dfn")


def package_text(pages: list[str], limit: int = MAX_TEXT_CHARS, top: int = 4) -> str:
    """The pages most likely to describe packaging, in document order, trimmed to `limit` characters (the AI budget by default)."""
    scored = []
    for i, text in enumerate(pages):
        low = text.lower()
        score = sum(low.count(w) for w in PACKAGE_WORDS) + 5 * low.count("package")
        if score:
            scored.append((score, i))
    chosen = sorted(i for _, i in sorted(scored, reverse=True)[:top])
    return "\n\f".join(pages[i] for i in chosen)[:limit]


# ----------------------------------------------------------------- reader 1: deterministic
def scan_text(text: str) -> tuple[dict[tuple[str, int], str], list[tuple[float, str]], list[str]]:
    """({(family, pin_count): quote}, [(pitch_mm, quote)], [unsupported package names seen])."""
    found: dict[tuple[str, int], str] = {}
    for m in RE_NAME_FIRST.finditer(text):
        found.setdefault((NAME_TO_FAMILY[m.group(1).upper()][0], int(m.group(2))), m.group(0).strip())
    for m in RE_COUNT_FIRST.finditer(text):
        found.setdefault((NAME_TO_FAMILY[m.group(2).upper()][0], int(m.group(1))), m.group(0).strip())
    for m in RE_NAME_PAREN.finditer(text):
        found.setdefault((NAME_TO_FAMILY[m.group(1).upper()][0], int(m.group(2))), re.sub(r"\s+", " ", m.group(0)).strip())
    for m in RE_SOT.finditer(text):
        if m.group(1):
            found.setdefault(("sot23", int(m.group(1))), m.group(0).strip())
    pitches = []
    for rx in RE_PITCH:
        for m in rx.finditer(text):
            pitches.append((float(m.group(1)), m.group(0).strip()))
    unsupported = sorted({u for u in UNSUPPORTED if re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(u), text, re.I)})
    return found, pitches, unsupported


# ----------------------------------------------------------------- reader 2: AI, verified
def parse_ai(raw: str, text: str) -> tuple[list[dict], int, str | None]:
    """(verified package dicts, number of values dropped, note). Values without a verifiable quote are removed."""
    try:
        data = parse_json_text(raw)
    except ValueError as exc:
        return [], 0, f"The AI package reader returned unreadable output ({exc})"
    items = data.get("packages") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return [], 0, "The AI package reader returned no package list"
    hay = _squash(text)
    out, dropped = [], 0
    for item in items[:MAX_CANDIDATES]:
        if not isinstance(item, dict):
            dropped += 1
            continue
        family = str(item.get("family") or "").lower()
        try:
            pins = int(item.get("pin_count"))
        except (TypeError, ValueError):
            dropped += 1
            continue
        ev = item.get("evidence") if isinstance(item.get("evidence"), dict) else {}
        pkg = {"family": family, "pin_count": pins, "name": str(item.get("name") or "")[:40], "values": {}, "evidence": {}}
        if family not in FAMILIES:
            dropped += 1
            continue
        for key, field_name in (("pitch", "pitch_mm"), ("body_width", "body_width_mm"), ("body_length", "body_length_mm")):
            v = item.get(field_name)
            if v is None:
                continue
            quote = str(ev.get(key) or "")
            try:
                v = float(v)
            except (TypeError, ValueError):
                dropped += 1
                continue
            if len(_squash(quote)) < 3 or _squash(quote) not in hay or not _num_in(v, quote):
                dropped += 1  # no literal support in the datasheet -> do not show it
                continue
            pkg["values"][key] = v
            pkg["evidence"][key] = quote.strip()[:120]
        nq = str(ev.get("name") or "")
        if len(_squash(nq)) >= 3 and _squash(nq) in hay:
            pkg["evidence"]["name"] = nq.strip()[:120]
        elif nq:
            dropped += 1
        out.append(pkg)
    return out, dropped, None



# ----------------------------------------------------------------- templates, chips, ordering codes
def scan_templates(text: str, symbol_pins: int) -> list[tuple[str, str, int, str]]:
    """[(family, template key, pins, quote)] for fixed-geometry packages (SOD-123, SOT-223, TO-220 ...) named in the text."""
    out, seen = [], set()
    for rx, family, key in TEMPLATE_NAMES:
        m = re.search(r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % rx, text)
        if not m or key in seen:
            continue
        leads = template_leads(key)
        if symbol_pins == leads or symbol_pins == leads + TEMPLATE_KEYS_ALLOWED_EXTRA_PIN.get(family, 0):
            seen.add(key)
            out.append((family, key, leads, m.group(0)))
    return out


_CHIP_RE = re.compile(r"(?<!\d)(%s)(?!\d)" % "|".join(sorted(CHIP_SIZES, key=len, reverse=True)))
_VARIANT_BY_REF = {"R": "r", "C": "c", "L": "l", "D": "d"}


def scan_chips(part_number: str, text: str, symbol_pins: int, reference: str) -> list[tuple[str, str, str, bool]]:
    """[(size, variant, quote, from_part_number)]: a chip size written in the part number is decisive; sizes only mentioned in the
    datasheet are listed as weak alternatives (a series datasheet covers many)."""
    if symbol_pins != 2:
        return []
    variant = _VARIANT_BY_REF.get((reference or "").upper()[:1], "")
    if variant == "d" and "LED" in part_number.upper():
        variant = "led"
    m = _CHIP_RE.search(part_number)
    if m:
        return [(m.group(1), variant, part_number, True)]
    sizes = []
    for m in _CHIP_RE.finditer(text):
        if m.group(1) not in [x[0] for x in sizes]:
            sizes.append((m.group(1), variant, m.group(0), False))
    return sizes[:4]


RE_ORDER_CODE = re.compile(r"(?<![A-Za-z0-9])([A-Z]{1,4})\s*\(\s*(%s)\s*[,\s-]\s*(\d{1,3})\s*\)" % _NAMES)
_REEL = r"(?:R|T|G4|E4|G3|TR|T1|/NOPB|NOPB|-?TR)?"


def ordering_codes(text: str) -> list[tuple[str, str, int, str]]:
    """TI-style package-code table rows: 'D (SOIC, 8)' -> ('D', 'soic', 8, quote)."""
    out = []
    for m in RE_ORDER_CODE.finditer(text):
        out.append((m.group(1), NAME_TO_FAMILY[m.group(2).upper()][0], int(m.group(3)), re.sub(r"\s+", " ", m.group(0))))
    return out


def part_has_code(part_number: str, code: str) -> bool:
    """LM358DR carries package code D (digit, code, optional tape-and-reel suffix, end); LM358PWR carries PW, not P."""
    return re.search(r"\d%s%s(?:[^A-Z0-9]|$)" % (re.escape(code), _REEL), re.sub(r"\s+", "", part_number).upper()) is not None


# ----------------------------------------------------------------- combining
def _plausible(family: str, key: str, v: float) -> bool:
    if key == "pitch":
        return any(abs(v - p) < 0.011 for p in PITCHES[family])
    lo, hi = BODY_RANGE[family][0 if key == "body_width" else 1]
    return lo <= v <= hi



# ----------------------------------------------------------------- dimensions from the datasheet
def _words(family: str) -> tuple[str, ...]:
    return tuple(n for n, (f, _) in NAME_TO_FAMILY.items() if f == family)


def _check(c: Candidate, name: str, ok: bool | None, detail: str) -> None:
    c.checks.append({"name": name, "ok": ok, "detail": detail})


def _put(c: Candidate, key: str, value: float, quote: str) -> None:
    """Record a datasheet-text value; if another reader already supplied one, agreement upgrades the source and a clash drops both."""
    prev = c.spec.get(key)
    if prev is not None and key not in c.sources:
        prev = None
    if prev is not None:
        if abs(prev - value) <= 0.011:
            if c.sources.get(key) != "text":
                c.sources[key] = "text+ai"
            return
        _check(c, key.replace("_", " "), False, f"another reading says {prev} mm but the datasheet text says {round(value, 3)} mm; neither used")
        c.spec.pop(key); c.sources.pop(key, None); c.evidence.pop(key, None)
        return
    c.spec[key] = round(value, 3)
    c.sources[key] = "text"
    c.evidence[key] = quote[:120]


def _table_values(family: str, tab) -> tuple[dict[str, tuple[float, str]], dict[str, tuple[float, str]]]:
    """({selection values}, {lead-geometry values}) as spec_key -> (value, quote) from one outline table."""
    r = tab.rows.get
    main: dict[str, tuple[float, str]] = {}
    lead: dict[str, tuple[float, str]] = {}

    def take(dst, key, row, mid=False):
        if row is not None:
            dst[key] = (round(row.mid if mid else row.nom, 3), row.quote)

    take(main, "pitch", r("e"))
    if family in GULL:
        take(main, "body_width", r("E1")); take(main, "body_length", r("D"))
        take(lead, "lead_span", r("E"))
        if r("E") is not None and r("E").tol:
            lead["span_tol"] = (r("E").tol, r("E").quote)
    elif family == "qfp":
        take(main, "body_width", r("E1")); take(main, "body_length", r("D1"))
        if r("E") is not None and (r("D") is None or abs(r("D").nom - r("E").nom) < 0.05):
            take(lead, "lead_span", r("E"))   # rectangular parts have two spans; only the square case maps to one value
    else:  # no-lead: D/E are the body, D2/E2 the exposed pad
        take(main, "body_width", r("E")); take(main, "body_length", r("D"))
        take(main, "ep_width", r("E2")); take(main, "ep_height", r("D2"))
    take(lead, "lead_len", r("L"), mid=True)
    take(lead, "lead_width", r("b"), mid=True)
    for key, sym in (("lead_len_tol", "L"), ("lead_width_tol", "b")):
        if r(sym) is not None and r(sym).tol:
            lead[key] = (r(sym).tol, r(sym).quote)
    return main, lead


def _height_values(tab) -> dict[str, tuple[float, str]]:
    """Package height (A, the maximum when a range is printed) and standoff (A1, middle of its range) for the 3D model.

    Only plausible values are returned: 0.3-6 mm height, 0-0.7 mm standoff, standoff below height. A value that fails
    these checks is dropped (the model then uses its typical values and says so)."""
    out: dict[str, tuple[float, str]] = {}
    a, a1 = tab.row("A"), tab.row("A1")
    if a is not None:
        h = a.hi if a.hi is not None else a.nom
        if 0.3 <= h <= 6.0:
            out["body_height"] = (round(h, 3), a.quote)
    if a1 is not None:
        st = a1.mid
        height = out.get("body_height", (None,))[0]
        if 0.0 <= st <= 0.7 and (height is None or st < height):
            out["standoff"] = (round(st, 3), a1.quote)
    return out


def _range_differs(pair, value: float, tol: float | None) -> bool:
    """Does the datasheet's value (centre +/- tol, or just the centre when it states no tolerance) differ from the catalog's min..max?"""
    lo, hi = pair
    if tol is None:
        return abs(value - (lo + hi) / 2) > 0.011
    return abs((value - tol) - lo) > 0.011 or abs((value + tol) - hi) > 0.011


def attach_dims(c: Candidate, tables: list, sizes: list) -> None:
    """Fill pitch / body / lead / exposed-pad values for gull-wing, QFP and no-lead candidates from the datasheet text."""
    fam = c.family
    if fam not in GULL + NOLEAD + ("qfp",):
        return
    main: dict[str, tuple[float, str]] = {}
    lead: dict[str, tuple[float, str]] = {}
    tab, _score = datasheet_dims.pick_table(tables, words=_words(fam), pins=c.package_pins, pitch=c.spec.get("pitch"))
    if tab is not None:
        main, lead = _table_values(fam, tab)
        for key, (v, quote) in _height_values(tab).items():   # 3D model inputs only; they never change the pads
            _put(c, key, v, quote)
        _check(c, "outline table", True, f"dimension table found: {tab.quote[:90]}")
    else:
        for sl in sizes:
            if NAME_TO_FAMILY.get(sl.name.upper(), (None,))[0] == fam and sl.pins == c.package_pins:
                main = {"body_width": (sl.width, sl.quote), "body_length": (sl.length, sl.quote)}
                _check(c, "package size line", True, f"size statement: {sl.quote}")
                break
    if not main and not lead:
        return
    if tab is not None and fam in NOLEAD and "ep_width" not in main and tab.row("E2") is None and tab.row("D2") is None:
        main["ep_width"] = (0.0, "no E2 / D2 rows in the outline table")
        main["ep_height"] = (0.0, "no E2 / D2 rows in the outline table")
        _check(c, "exposed pad", None, "the outline table lists no exposed-pad (E2/D2) rows, so none is drawn")
    for key, (v, quote) in list(main.items()):
        if key == "pitch":
            if not _plausible(fam, "pitch", v):
                c.notes.append(f"{c.label}: ignored table pitch {v} mm (implausible for this package).")
                continue
            if "pitch" in c.spec and abs(c.spec["pitch"] - v) > 0.011:
                _check(c, "pitch", False, f"the text says {c.spec['pitch']} mm but the table says {v} mm; neither used")
                c.spec.pop("pitch"); c.sources.pop("pitch", None); c.evidence.pop("pitch", None)
                continue
        elif key in ("body_width", "body_length"):
            if not _plausible(fam, key, v):
                c.notes.append(f"{c.label}: ignored {key.replace('_', ' ')} {v} mm (implausible for this package).")
                continue
        elif key in ("ep_width", "ep_height") and v != 0.0 and not 0.2 <= v <= 11:
            continue
        _put(c, key, v, quote)
    # lead geometry: confirm the catalog entry when there is one, otherwise let the datasheet drive the calculation
    base = {k: v for k, v in c.spec.items() if k not in EXTRA_KEYS or k in ("ep_width", "ep_height")}
    try:
        ref = build_footprint(FootprintSpec(**base))
    except (FootprintError, TypeError):
        return
    if ref.calc and ref.calc.get("source") == "catalog":
        # the catalog entry matched the body and pitch; the datasheet's own lead values must agree with it (a guard against a
        # mis-read table). When they do, they are used: two official footprints can share a body and differ in lead sizes.
        inp = ref.calc["inputs"]
        mid = lambda pair: (pair[0] + pair[1]) / 2
        tests = (("lead_span", "lead span", mid(inp["lead_span"]), 0.35), ("lead_len", "foot length", mid(inp["lead_length"]), 0.25),
                 ("lead_width", "lead width", mid(inp["lead_width"]), 0.10))
        for key, label, cat_v, tol in tests:
            if key == "lead_span" and fam in NOLEAD or key not in lead:
                continue
            v, quote = lead[key]
            ok = abs(v - cat_v) <= tol
            _check(c, f"{label} vs catalog", ok,
                   f"datasheet {v} mm, catalog entry {ref.calc.get('reference') or ref.name} {round(cat_v, 3)} mm"
                   + (" -- agree, the datasheet value is used" if ok else " -- they disagree; the catalog value was kept, verify against the datasheet"))
            tkey = {"lead_span": "span_tol", "lead_len": "lead_len_tol", "lead_width": "lead_width_tol"}[key]
            if ok and _range_differs(inp[{"lead_span": "lead_span", "lead_len": "lead_length", "lead_width": "lead_width"}[key]],
                                     v, lead[tkey][0] if tkey in lead else None):
                _put(c, key, v, quote)      # a sibling entry (same body, other lead sizes): the part's own datasheet decides
                if tkey in lead:
                    _put(c, tkey, *lead[tkey])
    else:
        applied = []
        for key, (v, quote) in lead.items():
            if key == "lead_span" and fam in NOLEAD:
                continue
            _put(c, key, v, quote)
            if not key.endswith("_tol"):
                applied.append(key.replace("_", " "))
        c.notes.append(
            "Not in the dimension catalog; used from this datasheet: " + ", ".join(applied) + "." if applied else
            "Not in the dimension catalog and the datasheet table has no lead dimensions: lead sizes are scaled from similar packages.")


def grade(c: Candidate) -> str:
    """high: name, pitch and body all read from the datasheet AND the catalog (or the datasheet's own lead dimensions) backs them,
    no failed check.  medium: package and body (or pitch) read.  low: only the package name / pin count."""
    failed = any(x["ok"] is False for x in c.checks)
    has = lambda k: k in c.sources
    if failed or "family" not in c.sources:
        return "low"
    if c.family == "chip":
        return "high" if c.sources.get("size") == "part number" else "low"
    if c.family in ("diode", "power"):
        return "medium"   # fixed template: name and pin count match, but no dimensions were checked
    backed = c.dims_source == "catalog" or any(k in c.sources for k in ("lead_len", "lead_width", "lead_span"))
    if has("pitch") and has("body_width") and backed:
        return "high"
    if has("body_width") or has("pitch"):
        return "medium"
    return "low"


def select_candidate(reading: "Reading", part_number: str, text: str) -> tuple[int | None, list[str]]:
    """Index of the candidate to apply automatically (or None when the evidence leaves a real choice), and why."""
    cands = reading.candidates
    if not cands:
        return None, ["no usable package candidate"]
    reasons: list[str] = []
    pool = list(range(len(cands)))
    codes = [(code, fam, pins, quote) for code, fam, pins, quote in ordering_codes(text) if part_has_code(part_number, code)]
    if codes:
        matched = [i for i in pool for code, fam, pins, quote in codes
                   if cands[i].family == fam and (cands[i].package_pins or cands[i].pin_count) == pins]
        matched = sorted(set(matched))
        if len(matched) == 1:
            i = matched[0]
            code, fam, pins, quote = next(x for x in codes if x[1] == cands[i].family)
            return i, [f"the part number {part_number} carries package code {code}; the datasheet says '{quote}'"]
    if len(pool) == 1:
        c = cands[0]
        if c.confidence in ("medium", "high"):
            return 0, ["the datasheet names a single package for this pin count"]
        return None, ["only the package name matched; the datasheet gave no dimensions to confirm it (confirm below)"]
    rank = {"high": 2, "medium": 1, "low": 0}
    best = max(rank[c.confidence] for c in cands)
    top = [i for i, c in enumerate(cands) if rank[c.confidence] == best]
    if len(top) == 1 and best >= 1:
        return top[0], [f"{cands[top[0]].label} is the only candidate with {cands[top[0]].confidence} confidence"]
    return None, [f"{len(cands)} packages fit this pin count and the part number does not pick one: choose below"]

def _buildable(spec: dict) -> str | None:
    try:
        build_footprint(FootprintSpec(**spec))
    except (FootprintError, TypeError) as exc:
        return str(exc)
    return None


def read_package(part_number: str, symbol_pins: int, text: str,
                 ask: Callable[[str, str], tuple[str, str]] | None = None, reference: str = "") -> Reading:
    """Suggest footprint specs. `ask(system, user) -> (text, provider)` is injected (None = deterministic reading only)."""
    res = Reading()
    if not text.strip():
        res.notes.append("The datasheet has no readable text (scanned PDF?), so the package could not be read.")
        return res
    found, pitches, unsupported = scan_text(text)
    cands: dict[tuple[str, int, str], Candidate] = {}

    def candidate(family: str, pins: int, size: str = "") -> Candidate:
        key = (family, pins, size)
        if key not in cands:
            label = f"{FAMILIES[family]['label'].split(' (')[0]}-{pins}"
            spec = {"family": family, "pin_count": pins, "part_number": part_number}
            if size:
                spec["size"] = size
            cands[key] = Candidate(family, pins, label, spec, package_pins=pins)
        return cands[key]

    for (family, pins), quote in found.items():
        if pin_count_ok(symbol_pins, pins, family):
            c = candidate(family, pins)
            c.sources["family"], c.evidence["family"] = "text", quote
            name = re.search(_NAMES, quote.upper())
            if family == "qfp" and name and name.group() in QFP_VARIANT:
                c.spec["variant"] = QFP_VARIANT[name.group()]
    # fixed-geometry packages (diodes, SOT-223, DPAK, TO-220 ...) and chip sizes
    for family, key, pins, quote in scan_templates(text, symbol_pins):
        c = candidate(family, pins, key)
        c.label = key.upper()
        c.sources["family"], c.evidence["family"] = "text", quote
        c.sources["size"], c.evidence["size"] = "text", quote
    for size, variant, quote, from_part in scan_chips(part_number, text, symbol_pins, reference):
        c = candidate("chip", 2, size)
        c.label = f"{CHIP_LABEL.get(variant, 'Chip')} {size}"
        if variant:
            c.spec["variant"] = variant
        c.sources["family"] = "text"
        c.evidence["family"] = quote[:120]
        c.sources["size"] = "part number" if from_part else "text"
        c.evidence["size"] = quote[:120]
        if not variant:
            c.notes.append("The component type (R / C / L / LED / diode) could not be told from the reference designator.")
    # a single, family-consistent pitch statement can be attached to the candidates it fits
    for pitch, quote in pitches:
        for c in cands.values():
            if c.family in PITCHES and _plausible(c.family, "pitch", pitch) and "pitch" not in c.spec:
                fits = [x for x in cands.values() if x.family in PITCHES and _plausible(x.family, "pitch", pitch)]
                if len(fits) == 1:  # ambiguous when several packages could own that pitch: stay silent
                    c.spec["pitch"], c.sources["pitch"], c.evidence["pitch"] = pitch, "text", quote

    if ask is not None:
        try:
            raw, res.provider = ask(SYSTEM_PROMPT, f"Part number: {part_number}\nPIN COUNT: {symbol_pins}\n\nDATASHEET TEXT:\n{text[:MAX_TEXT_CHARS]}")
            ai, res.dropped, note = parse_ai(raw, text[:MAX_TEXT_CHARS])
            if note:
                res.notes.append(note)
        except Exception as exc:  # no provider, quota, network: the deterministic reading still stands
            ai = []
            res.notes.append(f"The AI package reader was unavailable ({exc}); showing what the text scan found.")
        for pkg in ai:
            fam, pins = pkg["family"], pkg["pin_count"]
            if not pin_count_ok(symbol_pins, pins, fam):
                res.notes.append(f"Ignored {pkg['name'] or fam}-{pins}: the symbol has {symbol_pins} pins.")
                continue
            c = candidate(fam, pins)
            if "family" in c.sources:
                c.sources["family"] = "text+ai"
            else:
                c.sources["family"] = "ai"
                c.evidence["family"] = pkg["evidence"].get("name", "")
            for key, v in pkg["values"].items():
                if not _plausible(fam, key, v):
                    res.dropped += 1
                    res.notes.append(f"{c.label}: ignored {key.replace('_', ' ')} {v} mm (implausible for this package).")
                    continue
                spec_key = key
                if spec_key in c.spec and abs(c.spec[spec_key] - v) > 1e-9:  # the two readers disagree: trust neither
                    res.notes.append(f"{c.label}: the text says {spec_key.replace('_', ' ')} {c.spec[spec_key]} mm but the AI read {v} mm; left at the default.")
                    c.spec.pop(spec_key)
                    c.sources.pop(spec_key, None)
                    c.evidence.pop(spec_key, None)
                    continue
                if spec_key in c.spec:
                    c.sources[spec_key] = "text+ai"
                else:
                    c.spec[spec_key], c.sources[spec_key], c.evidence[spec_key] = v, "ai", pkg["evidence"][key]

    tables = datasheet_dims.parse_tables(text)
    sizes = datasheet_dims.size_lines(text)
    for c in cands.values():
        attach_dims(c, tables, sizes)

    for c in sorted(cands.values(), key=lambda c: (c.family, c.pin_count, c.spec.get("size", ""))):
        fp = _try_build(c)
        if fp is None:
            continue
        c.footprint_name = fp.name
        c.dims_source = (fp.calc or {}).get("source", "")
        if c.dims_source == "estimated" and c.family in GULL + NOLEAD + ("qfp",) and not any(k in c.sources for k in ("lead_len", "lead_width", "lead_span")):
            _check(c, "dimensions", None, "package not in the catalog: dimensions are estimated from similar packages")
        fam_note = next((n for name, (f, n) in NAME_TO_FAMILY.items() if f == c.family and n and re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % name, c.evidence.get("family", "") or "", re.I)), "")
        if fam_note:
            c.notes.append(fam_note)
        c.confidence = grade(c)
        res.candidates.append(c)
    order = {"high": 0, "medium": 1, "low": 2}
    res.candidates.sort(key=lambda c: (order[c.confidence], c.family, c.pin_count))
    if unsupported:
        res.notes.append("The datasheet also mentions packages this tool cannot draw: " + ", ".join(unsupported) + ".")
    if not res.candidates:
        res.notes.append(f"No supported {symbol_pins}-pin package was found in the datasheet text; choose the footprint by hand.")
    return res


CHIP_LABEL = {"r": "Resistor", "c": "Capacitor", "l": "Inductor", "led": "LED", "d": "Diode"}


def _try_build(c: Candidate):
    """Build the candidate; if the optional numbers break it, drop them step by step (family + pin count alone must work)."""
    attempts = [dict(c.spec)]
    no_extra = {k: v for k, v in c.spec.items() if k not in EXTRA_KEYS}
    attempts.append(no_extra)
    attempts.append({k: v for k, v in no_extra.items() if k not in ("body_width", "body_length", "pitch")})
    last = None
    for n, spec in enumerate(attempts):
        try:
            fp = build_footprint(FootprintSpec(**spec))
        except (FootprintError, TypeError) as exc:
            last = exc
            continue
        if n:
            dropped = sorted(set(c.spec) - set(spec))
            for k in dropped:
                c.spec.pop(k, None); c.sources.pop(k, None); c.evidence.pop(k, None)
            c.notes.append(f"Some dimensions were not usable ({last}); dropped: {', '.join(dropped)}.")
        return fp
    return None
