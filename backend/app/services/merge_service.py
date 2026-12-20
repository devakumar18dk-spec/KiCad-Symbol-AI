"""
Extraction merge service.

Three independent, imperfect sources feed into one canonical pin list:

  1. Vision AI (any configured provider -- OpenAI/Anthropic/Google, see
     app.services.vision_providers) looking at the pinout image(s) --
     highest trust, because it reasons about the whole diagram at once.
  2. OCR (PaddleOCR) reading raw text off the same image(s) -- good at
     exact characters, bad at understanding layout/grouping.
  3. The datasheet PDF's pin table (plain text, roughly parsed) -- used
     only as a cross-check, since PDF table text extraction is unreliable.

Conflict resolution rule (documented because it's the crux of milestone 6):
  - A pin number found by Vision is authoritative for that pin's name/type
    UNLESS OCR disagrees strongly on the *name text*, in which case
    confidence is lowered (not silently overridden) so the human verifies it.
  - A pin number seen ONLY by OCR or ONLY in the PDF table (Vision missed it)
    is still added, but flagged with lower confidence -- dense packages are
    exactly where Vision under-counts, so we don't want to silently drop
    real pins.
  - Numbers are compared case-insensitively; names are compared with a
    normalized similarity ratio so "SCL" vs "SCL " or "Vcc" vs "VCC" don't
    trigger false conflict warnings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from app.models.domain import Component, Pin, PinSide, PinType, SymbolModel
from app.services.symbol_generator import infer_side_from_pin

VISION_BASE_CONFIDENCE_FLOOR = 0.55
PDF_ONLY_CONFIDENCE = 0.3
NAME_AGREEMENT_THRESHOLD = 0.6
MAX_OCR_PAIR_DISTANCE = 0.22  # normalized (0-1) diagonal fraction


@dataclass
class OcrToken:
    """One text detection from PaddleOCR on a pinout image."""

    text: str
    confidence: float
    x: float  # normalized center, 0-1 across image width
    y: float  # normalized center, 0-1 across image height


@dataclass
class MergeResult:
    symbol: SymbolModel
    warnings: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)


_NUMBER_TOKEN_RE = re.compile(r"^[A-Za-z]{0,2}\d{1,3}$")


def _looks_like_pin_number(text: str) -> bool:
    return bool(_NUMBER_TOKEN_RE.match(text.strip()))


def infer_type_from_name(name: str) -> PinType:
    """Best-effort electrical type from the pin's text label alone."""
    n = name.strip().upper().strip("~{}#/")
    if n in {"GND", "VSS", "AGND", "DGND", "VEE", "VSSA"} or n.startswith(("GND", "VSS")):
        return PinType.POWER_INPUT
    if n in {"VCC", "VDD", "AVDD", "AVCC", "VBAT", "VPP", "VBUS"} or re.match(r"^A?V(CC|DD)\d*$", n):
        return PinType.POWER_INPUT
    if n in {"NC", "N.C.", "NC1", "NC2"} or n.startswith("NC"):
        return PinType.NOT_CONNECTED
    if n in {"OE", "WE", "CS", "RESET", "RST", "EN", "CE"}:
        return PinType.INPUT
    if re.match(r"^(OUT|OUTPUT|DOUT|Q|QN|TX|TXD|SDO|MISO)\d*$", n):
        return PinType.OUTPUT
    if re.match(r"^(IN|INPUT|DIN|TRIG|TRIGGER|THRES|THRESHOLD|CLK|SCK|SCL|RX|RXD|SDI|MOSI|CTRL|CONTROL)\d*$", n):
        return PinType.INPUT
    return PinType.UNSPECIFIED


def pair_ocr_tokens_into_pins(tokens: list[OcrToken]) -> list[Pin]:
    """
    Greedy nearest-neighbour pairing of numeric tokens with the nearest
    unclaimed label token, then infer a side from which quadrant of the
    image the pair sits in. Works well for the common two-column
    (DIP/SOIC) and four-side (QFP/BGA) pinout diagram styles.
    """
    number_tokens = [t for t in tokens if _looks_like_pin_number(t.text)]
    label_tokens = [t for t in tokens if not _looks_like_pin_number(t.text)]

    candidate_pairs: list[tuple[float, OcrToken, OcrToken]] = []
    for num_tok in number_tokens:
        for label_tok in label_tokens:
            dist = ((num_tok.x - label_tok.x) ** 2 + (num_tok.y - label_tok.y) ** 2) ** 0.5
            if dist <= MAX_OCR_PAIR_DISTANCE:
                candidate_pairs.append((dist, num_tok, label_tok))
    candidate_pairs.sort(key=lambda c: c[0])

    claimed_numbers: set[int] = set()
    claimed_labels: set[int] = set()
    pins: list[Pin] = []
    for dist, num_tok, label_tok in candidate_pairs:
        ni, li = id(num_tok), id(label_tok)
        if ni in claimed_numbers or li in claimed_labels:
            continue
        claimed_numbers.add(ni)
        claimed_labels.add(li)

        dx, dy = num_tok.x - 0.5, num_tok.y - 0.5
        side = (PinSide.LEFT if dx < 0 else PinSide.RIGHT) if abs(dx) >= abs(dy) else (
            PinSide.TOP if dy < 0 else PinSide.BOTTOM
        )

        distance_penalty = max(0.5, 1 - dist / MAX_OCR_PAIR_DISTANCE)
        confidence = min(num_tok.confidence, label_tok.confidence) * distance_penalty
        name = label_tok.text.strip()
        pins.append(
            Pin(
                number=num_tok.text.strip(),
                name=name,
                type=infer_type_from_name(name),
                side=side,
                source="ocr",
                confidence=round(confidence, 3),
            )
        )

    unpaired_numbers = [t for t in number_tokens if id(t) not in claimed_numbers]
    for tok in unpaired_numbers:
        dx, dy = tok.x - 0.5, tok.y - 0.5
        side = (PinSide.LEFT if dx < 0 else PinSide.RIGHT) if abs(dx) >= abs(dy) else (
            PinSide.TOP if dy < 0 else PinSide.BOTTOM
        )
        pins.append(
            Pin(
                number=tok.text.strip(),
                name="",
                type=PinType.UNSPECIFIED,
                side=side,
                source="ocr",
                confidence=round(tok.confidence * 0.4, 3),
            )
        )
    return pins


_PDF_PIN_ROW_RE = re.compile(
    # Real pin numbers are plain digits ("1", "23") or ONE letter + 1-2 digits
    # (BGA-style "A1"). Deliberately NOT two letters + digits ("NE555"), which
    # matches part numbers / datasheet title lines.
    r"^\s*(?P<num>[A-Za-z]?\d{1,2}|\d{1,3})[\s,:|\t]{1,6}(?P<name>[A-Za-z][A-Za-z0-9_/#\.]{0,9})\b"
)

_NON_PIN_SECTION_WORDS = {
    "FEATURES", "APPLICATION", "APPLICATIONS", "DESCRIPTION", "DETAILED",
    "GENERAL", "OVERVIEW", "INTRODUCTION", "ORDERING", "INFORMATION",
    "REVISION", "HISTORY", "MECHANICAL", "PACKAGE", "PACKAGING", "DEVICE",
    "DEVICES", "PIN", "PINOUT", "PINS", "CONFIGURATION", "CONFIGURATIONS",
    "ABSOLUTE", "MAXIMUM", "RATINGS", "ELECTRICAL", "CHARACTERISTICS",
    "PARAMETER", "PARAMETERS", "TYPICAL", "FUNCTIONAL", "BLOCK", "DIAGRAM",
    "DIAGRAMS", "TIMING", "TRUTH", "TABLE", "OPERATION", "OPERATING",
    "PHYSICAL", "DIMENSIONS", "NOTES", "NOTE", "WARNING", "CAUTION",
    "SUMMARY", "CONTENTS", "APPENDIX", "REFERENCES", "REVISION1",
}


def parse_pdf_pin_table(raw_text: str) -> list[Pin]:
    """
    Rough, line-oriented parse of a datasheet's pin table from PyMuPDF's
    plain-text extraction. Deliberately conservative -- requires the line
    to start with something that looks like "<pin> <NAME>" -- since PDF
    text extraction interleaves headers/footers/prose with the actual
    table and we'd rather miss a row than invent a fake pin. Used only to
    cross-check counts and names against Vision/OCR, never as the sole
    source.
    """
    pins: list[Pin] = []
    seen_numbers: set[str] = set()
    for line in raw_text.splitlines():
        match = _PDF_PIN_ROW_RE.match(line)
        if not match:
            continue
        number = match.group("num").strip()
        name = match.group("name").strip()
        if name.upper() in _NON_PIN_SECTION_WORDS:
            continue
        key = number.upper()
        if key in seen_numbers:
            continue
        seen_numbers.add(key)
        pins.append(
            Pin(number=number, name=name, type=infer_type_from_name(name), side=PinSide.LEFT, source="pdf", confidence=PDF_ONLY_CONFIDENCE)
        )
    return pins


def _name_similarity(a: str, b: str) -> float:
    na = re.sub(r"[^A-Z0-9]", "", a.strip().upper())
    nb = re.sub(r"[^A-Z0-9]", "", b.strip().upper())
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb).ratio()


def _natural_key(value: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", value)]


def _finalize_sides(pins: list[Pin], origin: dict[str, str], warnings: list[str]) -> None:
    """
    Decide each pin's side when the sources couldn't.

    PDF text has no spatial information, so PDF-only pins used to all be
    hard-coded LEFT (everything stacked on one edge). Now:
      1. PDF-only pins get a function-based side (power top/bottom, outputs
         right, inputs left) via infer_side_from_pin.
      2. If, after that, *every* pin still sits on one side (typical when
         Vision returned no side info), fall back to the physical package
         convention for dual-in-line parts: first half down the left edge
         (pin 1 at top), second half up the right edge (last pin at top).
    """
    if not pins:
        return

    for pin in pins:
        if origin.get(pin.key()) == "pdf":
            pin.side = infer_side_from_pin(pin)

    sides_used = {p.side for p in pins}
    if len(pins) >= 4 and len(sides_used) == 1:
        ordered = sorted(pins, key=lambda p: _natural_key(p.number))
        half = (len(ordered) + 1) // 2
        left, right = ordered[:half], ordered[half:]
        for i, pin in enumerate(left):
            pin.side, pin.order = PinSide.LEFT, i
        for i, pin in enumerate(reversed(right)):
            pin.side, pin.order = PinSide.RIGHT, i
        warnings.append(
            "No pin-side information could be read from the pinout image, so pins were "
            "placed using standard dual-in-line package order (pin 1 top-left, counter-"
            "clockwise). Use the editor's Side dropdown to adjust any pin."
        )


def merge_extraction(
    component: Component,
    vision_pins: list[Pin],
    ocr_pins: list[Pin],
    pdf_pins: list[Pin],
) -> MergeResult:
    """Combine the three sources into one canonical SymbolModel. See module
    docstring for the conflict-resolution rules."""
    warnings: list[str] = []
    by_number: dict[str, Pin] = {}
    origin: dict[str, str] = {}

    for pin in vision_pins:
        key = pin.key()
        if key in by_number:
            warnings.append(f"Vision AI returned pin '{pin.number}' more than once; kept the first")
            continue
        pin.confidence = max(pin.confidence, VISION_BASE_CONFIDENCE_FLOOR)
        by_number[key] = pin
        origin[key] = "vision"

    ocr_by_number: dict[str, Pin] = {}
    for pin in ocr_pins:
        key = pin.key()
        if key not in ocr_by_number or pin.confidence > ocr_by_number[key].confidence:
            ocr_by_number[key] = pin

    for key, ocr_pin in ocr_by_number.items():
        if key in by_number:
            vision_pin = by_number[key]
            similarity = _name_similarity(vision_pin.name, ocr_pin.name) if ocr_pin.name else 1.0
            if ocr_pin.name and similarity < NAME_AGREEMENT_THRESHOLD:
                warnings.append(
                    f"Pin {vision_pin.number}: Vision AI read the name as "
                    f"'{vision_pin.name}' but OCR read '{ocr_pin.name}' -- please verify"
                )
                vision_pin.confidence = round(min(vision_pin.confidence, 0.5), 3)
                vision_pin.source = "merged"
            else:
                # Agreement is only ever good news -- additive bonus so a
                # confirming OCR read can never pull confidence below what
                # Vision alone already earned.
                bonus = 0.05 + 0.10 * ocr_pin.confidence
                vision_pin.confidence = round(min(1.0, vision_pin.confidence + bonus), 3)
                vision_pin.source = "merged"
        else:
            if not ocr_pin.name:
                warnings.append(
                    f"Pin {ocr_pin.number} was detected by OCR but its label couldn't be "
                    f"paired confidently -- name left blank for manual entry"
                )
            else:
                warnings.append(
                    f"Pin {ocr_pin.number} ('{ocr_pin.name}') was found by OCR but not "
                    f"confirmed by Vision AI -- double check it's a real pin"
                )
            by_number[key] = ocr_pin
            origin[key] = "ocr"

    pdf_by_number = {p.key(): p for p in pdf_pins}
    for key, pdf_pin in pdf_by_number.items():
        if key not in by_number:
            warnings.append(
                f"Pin {pdf_pin.number} ('{pdf_pin.name}') appears in the datasheet's pin "
                f"table but wasn't detected in any pinout image -- verify manually"
            )
            by_number[key] = pdf_pin
            origin[key] = "pdf"

    merged_pins = list(by_number.values())
    for pin in merged_pins:
        if pin.type == PinType.UNSPECIFIED and pin.name:
            inferred = infer_type_from_name(pin.name)
            if inferred != PinType.UNSPECIFIED:
                pin.type = inferred

    _finalize_sides(merged_pins, origin, warnings)

    symbol = SymbolModel(component=component, pins=merged_pins)

    stats = {
        "total_pins": len(merged_pins),
        "from_vision": sum(1 for v in origin.values() if v == "vision"),
        "from_ocr_only": sum(1 for v in origin.values() if v == "ocr"),
        "from_pdf_only": sum(1 for v in origin.values() if v == "pdf"),
        "low_confidence_count": sum(1 for p in merged_pins if p.confidence < 0.6),
        "warning_count": len(warnings),
    }

    low_conf = [p.number for p in merged_pins if p.confidence < 0.6]
    if low_conf:
        warnings.append(
            f"{len(low_conf)} pin(s) have low confidence and should be checked in the editor: "
            + ", ".join(sorted(low_conf)[:15])
        )

    return MergeResult(symbol=symbol, warnings=warnings, stats=stats)
