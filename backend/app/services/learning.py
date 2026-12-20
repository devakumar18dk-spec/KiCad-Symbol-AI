"""Learning from corrections: pure logic (no DB, no HTTP).

What is learned: the NAME and TYPE a person fixed on a pin the AI got wrong, plus pins the AI missed,
invented or numbered differently. Sides/positions are NOT learned: the layout engine moves pins around on
its own (smart grouping), so a side change is not evidence the AI was wrong.

How it is used (build_hints): a short block in the extraction prompt, two parts:
  * part-specific: "for THIS part number a person already corrected pin 7 ..." (strongest, exact);
  * general lessons: a (pin-name pattern, wrong type -> right type) or (misread name -> right name) pair that
    was corrected in at least MIN_PROJECTS different parts with >= MIN_AGREEMENT agreement.
The image always stays the source of truth (the prompt says so), values are sanitised (user-typed text must
never be able to inject instructions) and the block is size-capped.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from app.models.domain import PinType

MIN_PROJECTS = 2
MIN_AGREEMENT = 0.7
MAX_GENERAL_LINES = 6
MAX_PART_LINES = 12
MAX_HINT_CHARS = 1200
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9_+\-./#~ ]{1,24}$")
_VALID_TYPES = {t.value for t in PinType}


@dataclass
class Correction:
    kind: str  # "edit" | "missed" | "extra" | "renumber"
    pin_number: str  # the number as the person left it (for "extra": the AI's number)
    pin_name: str = ""  # final name (for "extra": the AI's name)
    pin_type: str = ""  # final type
    field: str = ""  # "name" | "type" for kind "edit"
    ai_value: str = ""
    corrected_value: str = ""
    ai_confidence: float | None = None
    ai_source: str = ""


@dataclass
class Accuracy:
    pins_ai: int = 0
    pins_kept: int = 0  # matched by number with name AND type unchanged
    name_fixed: int = 0
    type_fixed: int = 0
    missed: int = 0
    extra: int = 0
    renumbered: int = 0

    @property
    def ratio(self) -> float:
        return self.pins_kept / self.pins_ai if self.pins_ai else 1.0


def _norm_name(name: str) -> str:
    return re.sub(r"\s+", "", str(name)).upper()


def name_pattern(name: str) -> str:
    """'IN1+' -> 'IN#+', 'PA10' -> 'PA#': pins that differ only by an index share one pattern."""
    return re.sub(r"\d+", "#", _norm_name(name))


def _by_number(pins: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in pins:
        out.setdefault(str(p.get("number", "")).strip(), p)  # first wins; duplicates cannot be matched reliably
    return out


def diff_pins(original: list[dict], current: list[dict]) -> tuple[list[Correction], Accuracy]:
    """Compare the AI's original pins with what the person saved. Pure and order-independent."""
    orig, cur = _by_number(original), _by_number(current)
    acc = Accuracy(pins_ai=len(orig))
    out: list[Correction] = []
    for number, o in orig.items():
        c = cur.get(number)
        if c is None:
            continue
        changed = False
        for fld in ("name", "type"):
            a, b = str(o.get(fld, "")).strip(), str(c.get(fld, "")).strip()
            if a != b:
                changed = True
                out.append(Correction("edit", number, str(c.get("name", "")), str(c.get("type", "")), fld, a, b,
                                      _conf(o), str(o.get("source", ""))))
                if fld == "name":
                    acc.name_fixed += 1
                else:
                    acc.type_fixed += 1
        if not changed:
            acc.pins_kept += 1
    gone = [n for n in orig if n not in cur]
    added = [n for n in cur if n not in orig]
    # a pin that only changed number: same (normalised) name on a vanished and an added number
    for g in list(gone):
        match = next((a for a in added if _norm_name(cur[a].get("name", "")) == _norm_name(orig[g].get("name", "")) and _norm_name(orig[g].get("name", ""))), None)
        if match is not None:
            added.remove(match)
            gone.remove(g)
            acc.renumbered += 1
            out.append(Correction("renumber", match, str(cur[match].get("name", "")), str(cur[match].get("type", "")), "number", g, match,
                                  _conf(orig[g]), str(orig[g].get("source", ""))))
    for g in gone:
        acc.extra += 1
        out.append(Correction("extra", g, str(orig[g].get("name", "")), str(orig[g].get("type", "")), "", "", "", _conf(orig[g]), str(orig[g].get("source", ""))))
    for a in added:
        acc.missed += 1
        out.append(Correction("missed", a, str(cur[a].get("name", "")), str(cur[a].get("type", "")), "", "", "", None, "manual"))
    return out, acc


def _conf(pin: dict) -> float | None:
    try:
        return float(pin["confidence"])
    except (KeyError, TypeError, ValueError):
        return None


# ---------------------------------------------------------------- hints
def safe_value(value: str) -> str | None:
    """User-typed text may end up in a prompt: allow only a conservative character set."""
    value = str(value).strip()
    return value if _SAFE_VALUE.match(value) else None


def normalize_part(part: str) -> str:
    return re.sub(r"\s+", "", str(part)).upper()


@dataclass
class Row:
    """One stored correction, as the hint builder needs it."""

    project_id: str
    part_number: str
    kind: str
    pin_number: str
    pin_name: str
    pin_type: str
    field: str
    ai_value: str
    corrected_value: str
    created_at: float = 0.0


def general_lessons(rows: list[Row]) -> list[tuple[str, str]]:
    """[(kind, sentence-text)] ranked by support. Needs MIN_PROJECTS distinct parts and MIN_AGREEMENT."""
    type_obs: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    name_obs: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for r in rows:
        if r.kind != "edit":
            continue
        if r.field == "type" and r.corrected_value in _VALID_TYPES and r.ai_value in _VALID_TYPES:
            pat = name_pattern(r.pin_name)
            if pat and safe_value(pat):
                type_obs[(pat, r.ai_value)][r.corrected_value].add(r.project_id)
        elif r.field == "name" and safe_value(r.ai_value) and safe_value(r.corrected_value):
            name_obs[_norm_name(r.ai_value)][r.corrected_value].add(r.project_id)
    lessons: list[tuple[int, str]] = []
    for (pat, wrong), targets in type_obs.items():
        total = sum(len(v) for v in targets.values())
        best, projects = max(targets.items(), key=lambda kv: len(kv[1]))
        if len(projects) >= MIN_PROJECTS and len(projects) / total >= MIN_AGREEMENT:
            lessons.append((len(projects), f'Pins named like "{pat}" were often given type {wrong} but are usually {best}.'))
    for wrong_name, targets in name_obs.items():
        total = sum(len(v) for v in targets.values())
        best, projects = max(targets.items(), key=lambda kv: len(kv[1]))
        if len(projects) >= MIN_PROJECTS and len(projects) / total >= MIN_AGREEMENT:
            lessons.append((len(projects), f'The label "{wrong_name}" was often misread; it is usually "{best}".'))
    lessons.sort(key=lambda x: (-x[0], x[1]))
    return [("general", text) for _, text in lessons[:MAX_GENERAL_LINES]]


def part_lines(rows: list[Row], part_number: str) -> list[str]:
    """What a person already fixed for exactly this part (latest value per pin number)."""
    want = normalize_part(part_number)
    latest: dict[str, Row] = {}
    for r in sorted((r for r in rows if normalize_part(r.part_number) == want), key=lambda r: r.created_at):
        latest[r.pin_number] = r
    lines: list[str] = []
    for number in sorted(latest, key=lambda n: (not n.isdigit(), int(n) if n.isdigit() else 0, n)):
        r = latest[number]
        num, name = safe_value(number), safe_value(r.pin_name)
        if not num or not name:
            continue
        if r.kind == "extra":
            lines.append(f"pin {num} ({name}) does not exist: do not list it")
            continue
        typ = r.pin_type if r.pin_type in _VALID_TYPES else None
        lines.append(f'pin {num} is named "{name}"' + (f" with type {typ}" if typ else ""))
    return lines[:MAX_PART_LINES]


def build_hints(rows: list[Row], part_number: str) -> str:
    """The prompt block ('' when there is nothing worth saying)."""
    general = [t for _, t in general_lessons(rows)]
    part = part_lines(rows, part_number)
    if not general and not part:
        return ""
    out = ["Hints from earlier human corrections. They are only hints: the IMAGE stays the source of truth and anything you can see in it wins."]
    if part:
        out.append("For this exact part a person previously corrected:")
        out += [f"- {line}" for line in part]
    if general:
        out.append("General patterns seen across parts:")
        out += [f"- {line}" for line in general]
    text = "\n".join(out)
    return text[:MAX_HINT_CHARS]


def carry_confirmed(old: list[Correction], new: list[Correction], current: list[dict]) -> list[Correction]:
    """When the AI was shown hints, it may now get a pin right BECAUSE of an old correction, so that pin has no
    diff any more. Keep the old correction if the saved symbol still agrees with it (a confirmation must not erase
    knowledge); drop it if the person has since changed the pin to something else."""
    cur = _by_number(current)
    touched = {c.pin_number for c in new}
    kept: list[Correction] = []
    for c in old:
        if c.pin_number in touched:
            continue
        pin = cur.get(c.pin_number)
        if c.kind == "extra":
            agrees = pin is None
        elif pin is None:
            agrees = False
        else:
            agrees = str(pin.get("name", "")).strip() == c.pin_name.strip() and (not c.pin_type or str(pin.get("type", "")).strip() == c.pin_type.strip())
        if agrees:
            kept.append(c)
    return new + kept
