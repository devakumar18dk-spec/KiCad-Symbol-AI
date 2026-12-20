"""Part library logic: tag normalisation, search/ranking and summaries. Pure functions over plain
data (no DB, no HTTP), so they are easy to test. Everything is computed from the saved symbol, so
re-downloading a part never needs an AI call."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

MAX_TAGS = 20
MAX_TAG_LEN = 32
_TAG_OK = re.compile(r"^[a-z0-9][a-z0-9 _.+\-/]*$")


class LibraryError(ValueError):
    pass


def normalize_tags(raw: list[str]) -> list[str]:
    """Trim, lowercase, collapse spaces, drop empties and duplicates (order kept)."""
    out: list[str] = []
    for item in raw:
        tag = re.sub(r"\s+", " ", str(item).strip().lower())
        if not tag:
            continue
        if len(tag) > MAX_TAG_LEN:
            raise LibraryError(f"Tag '{tag[:12]}...' is longer than {MAX_TAG_LEN} characters")
        if not _TAG_OK.match(tag):
            raise LibraryError(f"Tag '{tag}' has unsupported characters (use letters, digits, space, _ . + - /)")
        if tag not in out:
            out.append(tag)
    if len(out) > MAX_TAGS:
        raise LibraryError(f"At most {MAX_TAGS} tags per part")
    return out


@dataclass
class LibraryRecord:
    """What search needs to know about one saved part."""

    id: str
    part_number: str
    status: str
    tags: list[str]
    created_at: datetime
    updated_at: datetime
    component: str = ""
    description: str = ""
    manufacturer: str = ""
    footprint: str = ""
    pin_names: list[str] = field(default_factory=list)
    pin_count: int = 0
    unit_count: int = 0  # 0 = no symbol yet
    has_symbol: bool = False


def record_from_project(project) -> LibraryRecord:
    sym = project.symbol_json or {}
    pins = sym.get("pins") or []
    units = {int(p.get("unit") or 1) for p in pins}
    return LibraryRecord(
        id=project.id,
        part_number=project.part_number,
        status=getattr(project.status, "value", str(project.status)),
        tags=list(project.tags_json or []),
        created_at=project.created_at,
        updated_at=project.updated_at,
        component=str(sym.get("component") or ""),
        description=str(sym.get("description") or ""),
        manufacturer=str(sym.get("manufacturer") or ""),
        footprint=str(sym.get("footprint") or ""),
        pin_names=[str(p.get("name") or "") for p in pins],
        pin_count=len(pins),
        unit_count=len(units),
        has_symbol=bool(pins),
    )


def _tokens(query: str) -> list[str]:
    return [t for t in re.split(r"[\s,]+", query.strip().lower()) if t]


def score(record: LibraryRecord, tokens: list[str]) -> int | None:
    """None = does not match. Every token must match somewhere (AND); the score ranks the result:
    part number match beats tag, tag beats text fields, text beats pin names."""
    if not tokens:
        return 0
    part = record.part_number.lower()
    component = record.component.lower()
    tags = [t.lower() for t in record.tags]
    text = " ".join([record.description, record.manufacturer, record.footprint]).lower()
    pins = [n.lower() for n in record.pin_names]
    total = 0
    for tok in tokens:
        best = 0
        if part == tok or component == tok:
            best = 100
        elif part.startswith(tok) or component.startswith(tok):
            best = 80
        elif tok in part or tok in component:
            best = 60
        elif tok in tags:
            best = 50
        elif any(tok in t for t in tags):
            best = 40
        elif tok in text:
            best = 30
        elif any(tok == n or tok in n.split("/") for n in pins):
            best = 20
        elif any(tok in n for n in pins):
            best = 10
        if best == 0:
            return None
        total += best
    return total


SORTS = ("recent", "name", "updated")


def search(records: list[LibraryRecord], query: str = "", tag: str | None = None, status: str | None = None,
           sort: str = "recent") -> list[LibraryRecord]:
    if sort not in SORTS:
        raise LibraryError(f"Unknown sort '{sort}'. Choose one of: {', '.join(SORTS)}")
    tokens = _tokens(query)
    tag = tag.strip().lower() if tag else None
    scored: list[tuple[int, LibraryRecord]] = []
    for r in records:
        if tag and tag not in r.tags:
            continue
        if status and r.status != status:
            continue
        s = score(r, tokens)
        if s is not None:
            scored.append((s, r))
    if tokens:  # relevance first, newest as tie-break
        scored.sort(key=lambda x: (-x[0], -x[1].updated_at.timestamp(), x[1].part_number.lower()))
    elif sort == "name":
        scored.sort(key=lambda x: (x[1].part_number.lower(), x[1].id))
    elif sort == "updated":
        scored.sort(key=lambda x: (-x[1].updated_at.timestamp(), x[1].id))
    else:
        scored.sort(key=lambda x: (-x[1].created_at.timestamp(), x[1].id))
    return [r for _, r in scored]


def tag_counts(records: list[LibraryRecord]) -> list[tuple[str, int]]:
    counts: dict[str, int] = {}
    for r in records:
        for t in r.tags:
            counts[t] = counts.get(t, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
