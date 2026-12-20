"""Small shared helper used when a part has multiple pinout images -- the
same physical pin can get read more than once, and we only want to carry
the best read forward into the merge stage."""

from __future__ import annotations

from app.models.domain import Pin


def dedupe_pins_keep_highest_confidence(pins: list[Pin]) -> list[Pin]:
    best: dict[str, Pin] = {}
    for pin in pins:
        key = pin.key()
        if not key:
            continue
        current = best.get(key)
        if current is None or pin.confidence > current.confidence:
            best[key] = pin
    return list(best.values())
