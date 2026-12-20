"""Self-check pass, part 1: deterministic review of extracted pins.

Compares the final pin list against the datasheet's pin table (as parsed by
merge_service.parse_pdf_pin_table) and runs sanity checks. The merge step already
cross-checks Vision vs OCR and adds PDF-only pins, but nothing compared a Vision
NAME against the PDF NAME for the same pin number -- that is the gap this fills.

RULES (project rule 1 + the roadmap): the review NEVER edits a pin's number, name,
type or side. It may only (a) lower a flagged pin's confidence, so the editor shows
it as "check me", and (b) emit findings / warnings. The image stays the source of truth.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from app.models.domain import Pin, PinType

NAME_MATCH_THRESHOLD = 0.6
CAPS = {"error": 0.3, "warn": 0.5, "info": 0.7}  # max confidence of a flagged pin
MIN_PDF_ROWS = 3  # a "table" with fewer rows is not trustworthy enough to call pins extra

_POWER_NAME = re.compile(r"^(A|D|P)?(GND|VSS|VCC|VDD|VEE|VBAT|VBUS)[A-Z]?\d*$")
_NC_NAME = re.compile(r"^N\.?C\.?\d*$")
_NOT_POWER_TYPES = {PinType.OUTPUT, PinType.INPUT, PinType.BIDIRECTIONAL, PinType.TRISTATE,
                    PinType.OPEN_COLLECTOR, PinType.OPEN_EMITTER}


@dataclass
class Finding:
    kind: str  # name_mismatch | missing_pin | extra_pin | duplicate_number | number_gap | type_conflict | empty_name | ai_*
    severity: str  # error | warn | info
    pin: str | None  # pin number it is about (None = whole part)
    message: str
    source: str = "rules"  # "rules" | "ai"

    def as_dict(self) -> dict:
        return {"kind": self.kind, "severity": self.severity, "pin": self.pin, "message": self.message, "source": self.source}


def _norm(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", name.upper())


def _tokens(name: str) -> set[str]:
    """'PA0/ADC0' -> {'PA0ADC0','PA0','ADC0'}: multi-function pins are written either way."""
    parts = [t for t in re.split(r"[/,;|\s]+", name.upper()) if t]
    out = {_norm(t) for t in parts} | {_norm(name)}
    return {t for t in out if t}


def names_agree(a: str, b: str) -> bool:
    """Tolerant name comparison: case, overbars (~ # / _N), spaces, and alternate-function lists."""
    if not a.strip() or not b.strip():
        return True  # nothing to compare -- empty names are reported separately
    ta, tb = _tokens(a), _tokens(b)
    if ta & tb:
        return True
    return any(SequenceMatcher(None, x, y).ratio() >= NAME_MATCH_THRESHOLD for x in ta for y in tb)


def _key(number: str) -> str:
    return number.strip().upper()


def review_pins(pins: list[Pin], pdf_pins: list[Pin] | None = None) -> list[Finding]:
    findings: list[Finding] = []
    pdf_pins = pdf_pins or []

    # --- duplicates / blank names -------------------------------------------------
    seen: dict[str, int] = {}
    for p in pins:
        seen[_key(p.number)] = seen.get(_key(p.number), 0) + 1
    for k, n in seen.items():
        if n > 1:
            findings.append(Finding("duplicate_number", "error", k, f"Pin number {k} appears {n} times"))
    for p in pins:
        if not p.name.strip():
            findings.append(Finding("empty_name", "warn", p.number, f"Pin {p.number} has no name"))

    # --- compare with the datasheet table -----------------------------------------
    if pdf_pins:
        pdf_by = {_key(p.number): p for p in pdf_pins}
        mine = {_key(p.number): p for p in pins}
        for k, pdf in pdf_by.items():
            pin = mine.get(k)
            if pin is None:
                findings.append(Finding("missing_pin", "warn", pdf.number,
                                        f"Datasheet table lists pin {pdf.number} ('{pdf.name}') but it is not in the symbol"))
            elif not names_agree(pin.name, pdf.name):
                findings.append(Finding("name_mismatch", "warn", pin.number,
                                        f"Pin {pin.number}: symbol says '{pin.name}' but the datasheet table says '{pdf.name}'"))
        if len(pdf_pins) >= MIN_PDF_ROWS and len(pdf_pins) >= 0.5 * len(pins):
            for k, pin in mine.items():
                if k not in pdf_by:
                    findings.append(Finding("extra_pin", "info", pin.number,
                                            f"Pin {pin.number} ('{pin.name}') is not in the datasheet pin table"))

    # --- numbering gaps (only for plain 1..N numbering) ---------------------------
    nums = [int(p.number) for p in pins if p.number.strip().isdigit()]
    if len(nums) == len(pins) and len(pins) >= 4 and max(nums) <= 400:
        missing = sorted(set(range(1, max(nums) + 1)) - set(nums))
        if missing and len(missing) <= 20:
            findings.append(Finding("number_gap", "info", None,
                                    f"Pin numbers {', '.join(map(str, missing))} are missing from 1..{max(nums)} "
                                    f"(fine if those leads genuinely do not exist)"))

    # --- name vs electrical type ---------------------------------------------------
    for p in pins:
        n = _norm(p.name)
        if _POWER_NAME.match(n) and p.type in _NOT_POWER_TYPES:
            findings.append(Finding("type_conflict", "warn", p.number,
                                    f"Pin {p.number} is named '{p.name}' (a power pin) but its type is '{p.type.value}'"))
        elif _NC_NAME.match(n) and p.type not in {PinType.NOT_CONNECTED, PinType.UNSPECIFIED, PinType.PASSIVE}:
            findings.append(Finding("type_conflict", "warn", p.number,
                                    f"Pin {p.number} is named '{p.name}' (no-connect) but its type is '{p.type.value}'"))
    return findings


def apply_findings(pins: list[Pin], findings: list[Finding]) -> list[str]:
    """Lower confidence of flagged pins (never raises it, never edits values) and
    return human-readable warning lines for the existing warnings list."""
    by_key = {_key(p.number): p for p in pins}
    for f in findings:
        if f.pin is None:
            continue
        pin = by_key.get(_key(f.pin))
        if pin is not None:
            cap = CAPS.get(f.severity, 0.7)
            if pin.confidence > cap:  # strictly lowers; no rounding that could nudge it up
                pin.confidence = cap
    order = {"error": 0, "warn": 1, "info": 2}
    ordered = sorted(findings, key=lambda f: order.get(f.severity, 3))
    return [f"Self-check ({'AI, ' if f.source == 'ai' else ''}{f.severity}): {f.message}" for f in ordered]
