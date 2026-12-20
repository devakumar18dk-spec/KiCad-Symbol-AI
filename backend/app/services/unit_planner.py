"""Suggest how to split a part into units (gates). PURE: it only returns a plan
({pin number -> unit}); the editor applies it to its local copy, so nothing is saved
until the user presses Save and the user can always switch back.

Strategies
  gates   repeated identical gates (dual/quad op-amp, 74xx logic, dual LDO ...):
          pins named by gate index, e.g. IN1+ IN1- OUT1 / IN2+ IN2- OUT2, or 1A 1B 1Y / 2A 2B 2Y.
          Shared pins (power, ground, anything without a gate index) go in one extra last unit.
          Conservative: the gates must be STRUCTURALLY IDENTICAL, otherwise no plan is made.
  power   all power and ground pins in their own last unit, everything else in unit 1.
  chunks  large parts (FPGAs, connectors): consecutive pin numbers, at most `max_pins` per unit,
          sizes balanced.
  none    everything back in unit 1.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

from app.models.domain import PinType
from app.services.symbol_generator import CLASS_GROUND, CLASS_POWER, _base_name, _natural_sort_key, classify_pin
from app.models.domain import Pin

STRATEGIES = ("gates", "power", "chunks", "none")
MAX_UNITS = 64
MAX_GATES_LEADING_DIGIT = 8  # 1A 1B 1Y ... style
MAX_GATES_TRAILING_DIGIT = 4  # IN1+ OUT1 ... style (more than that is almost always a bus: A1..A8)

_LEADING = re.compile(r"^(\d{1,2})([A-Z].*)$")  # 1A, 2Y, 1OUT, 1IN+
_LETTER = re.compile(r"^([A-Z]{2,6})([+\-]?)[ _]([A-D])([+\-]?)$")  # TL072 style: "OUT A", "IN_B+", "IN- A" (separator required)
_TRAILING = re.compile(r"^([A-Z]{1,6}?)(\d{1,2})([+\-]?)$")  # IN1+, OUT2, VOUT1


class PlanError(ValueError):
    pass


@dataclass
class PinInfo:
    number: str
    name: str
    type: PinType = PinType.UNSPECIFIED


@dataclass
class UnitPlan:
    strategy: str
    assignments: dict[str, int] = field(default_factory=dict)  # pin number -> unit (1-based)
    unit_count: int = 1
    changed: bool = False  # False = no split found / nothing to do
    note: str = ""


def _as_pin(p: PinInfo) -> Pin:
    return Pin(number=p.number, name=p.name, type=p.type)


def _is_shared(p: PinInfo) -> bool:
    cls, _ = classify_pin(_as_pin(p))
    return cls in (CLASS_POWER, CLASS_GROUND)


def _parse_gate(name: str, pattern: str) -> tuple[int, str, str] | None:
    """(gate index, template, prefix) or None. Template = the name with the gate index removed."""
    if pattern == "letter":
        m = _LETTER.match(name.strip().upper())
        return (ord(m.group(3)) - 64, m.group(1) + m.group(2) + m.group(4), m.group(1)) if m else None
    base = _base_name(name)
    if pattern == "leading":
        m = _LEADING.match(base)
        return (int(m.group(1)), m.group(2), "") if m else None
    m = _TRAILING.match(base)
    return (int(m.group(2)), m.group(1) + m.group(3), m.group(1)) if m else None


def _detect_gates(pins: list[PinInfo]) -> tuple[dict[str, int], int, str] | None:
    """Returns ({pin number: gate index}, gate count, pattern) or None."""
    for pattern, max_gates in (("leading", MAX_GATES_LEADING_DIGIT), ("trailing", MAX_GATES_TRAILING_DIGIT), ("letter", 4)):
        groups: dict[int, list[tuple[PinInfo, str, str]]] = {}
        for p in pins:
            if _is_shared(p):
                continue
            parsed = _parse_gate(p.name, pattern)
            if parsed:
                groups.setdefault(parsed[0], []).append((p, parsed[1], parsed[2]))
        n = len(groups)
        if n < 2 or n > max_gates or sorted(groups) != list(range(1, n + 1)):
            continue  # gate indexes must be exactly 1..N
        templates = {g: Counter(t for _, t, _ in members) for g, members in groups.items()}
        first = templates[1]
        if any(t != first for t in templates.values()):
            continue  # gates differ -> not repeated identical gates
        if any(len(members) < 2 for members in groups.values()):
            continue  # one pin per "gate" is a bus (A1, A2, ...), not gates
        if any(c > 1 for c in first.values()):
            continue  # same template twice inside one gate: indexes are not gate numbers
        if pattern == "trailing" and not any(len(pre) >= 2 or t[-1:] in "+-" for _, t, pre in groups[1]):
            continue  # single-letter names (A1, B1, D1) look like a bus
        return {p.number: g for g, members in groups.items() for p, _, _ in members}, n, pattern
    return None


def plan_units(pins: list[PinInfo], strategy: str, max_pins: int = 32) -> UnitPlan:
    if strategy not in STRATEGIES:
        raise PlanError(f"Unknown strategy '{strategy}'. Choose one of: {', '.join(STRATEGIES)}")
    if not pins:
        raise PlanError("No pins to split")
    numbers = [p.number for p in pins]
    if len(set(numbers)) != len(numbers):
        raise PlanError("Pin numbers must be unique")
    plan = UnitPlan(strategy=strategy, assignments={n: 1 for n in numbers})

    if strategy == "none":
        plan.note = "All pins in one unit."
        return plan

    if strategy == "power":
        shared = [p for p in pins if _is_shared(p)]
        rest = [p for p in pins if not _is_shared(p)]
        if not shared or not rest:
            plan.note = "No separate power unit needed: " + ("there are no power/ground pins." if not shared else "every pin is a power/ground pin.")
            return plan
        for p in shared:
            plan.assignments[p.number] = 2
        plan.unit_count, plan.changed = 2, True
        plan.note = f"Unit 1: {len(rest)} signal pin(s). Unit 2: {len(shared)} power/ground pin(s)."
        return plan

    if strategy == "gates":
        found = _detect_gates(pins)
        if not found:
            plan.note = "No repeated identical gates found (needs names like IN1+/IN2+, OUT1/OUT2, 1A/2A or OUT A/OUT B). Assign units by hand or try another split."
            return plan
        gate_of, n, _ = found
        extra = [p for p in pins if p.number not in gate_of]
        for number, g in gate_of.items():
            plan.assignments[number] = g
        for p in extra:
            plan.assignments[p.number] = n + 1
        plan.unit_count = n + (1 if extra else 0)
        plan.changed = True
        plan.note = f"{n} identical gates" + (f" + one shared unit with {len(extra)} pin(s) (power, ground, common)." if extra else ".")
        return plan

    # chunks
    if max_pins < 2:
        raise PlanError("max_pins must be at least 2")
    ordered = sorted(pins, key=lambda p: _natural_sort_key(p.number))
    count = math.ceil(len(ordered) / max_pins)
    if count < 2:
        plan.note = f"Only {len(ordered)} pins: already fits in one unit of {max_pins}."
        return plan
    if count > MAX_UNITS:
        raise PlanError(f"That would need {count} units (maximum {MAX_UNITS}); raise max_pins")
    per = math.ceil(len(ordered) / count)  # balanced sizes
    for index, p in enumerate(ordered):
        plan.assignments[p.number] = index // per + 1
    plan.unit_count = max(plan.assignments.values())
    plan.changed = True
    plan.note = f"{plan.unit_count} units of up to {per} pins, by pin number."
    return plan
