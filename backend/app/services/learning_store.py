"""Database side of learning: record what a person changed, read it back as hints, export it."""

from __future__ import annotations

import csv
import io
import json
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.db_models import CorrectionRow, LearningStat, Project
from app.services import learning as L

SNAPSHOT_KEYS = ("number", "name", "type", "source", "confidence")


def snapshot_original(pins: list[dict], hinted: bool) -> dict:
    """The AI's own output, reduced to what learning needs (no layout data)."""
    return {"pins": [{k: p.get(k) for k in SNAPSHOT_KEYS} for p in pins], "hinted": bool(hinted)}


def _provider_label(usage: dict | None) -> str:
    names = sorted({v for v in (usage or {}).values() if v})
    return "+".join(names) if names else "unknown"


def _row_to_correction(r: CorrectionRow) -> L.Correction:
    return L.Correction(r.kind, r.pin_number, r.pin_name, r.pin_type, r.field, r.ai_value, r.corrected_value, r.ai_confidence, r.ai_source)


def record_save(db: Session, project: Project, current_pins: list[dict]) -> L.Accuracy | None:
    """Called whenever the person saves the symbol. Recomputes the project's corrections from (AI original, now),
    so an edit that was later reverted leaves nothing behind. Returns None if there is no AI original to compare to."""
    original = project.ai_original_json
    if not original or not original.get("pins"):
        return None
    new, acc = L.diff_pins(original["pins"], current_pins)
    old_rows = db.query(CorrectionRow).filter(CorrectionRow.project_id == project.id).all()
    final = L.carry_confirmed([_row_to_correction(r) for r in old_rows], new, current_pins) if original.get("hinted") else new
    for r in old_rows:
        db.delete(r)
    now = datetime.now(timezone.utc)
    for c in final:
        db.add(CorrectionRow(project_id=project.id, part_number=project.part_number, kind=c.kind, pin_number=c.pin_number[:32],
                             pin_name=c.pin_name[:128], pin_type=c.pin_type[:32], field=c.field, ai_value=c.ai_value[:128],
                             corrected_value=c.corrected_value[:128], ai_confidence=c.ai_confidence, ai_source=c.ai_source[:16], created_at=now))
    stat = db.get(LearningStat, project.id) or LearningStat(project_id=project.id, part_number=project.part_number)
    stat.part_number = project.part_number
    stat.provider = _provider_label(project.provider_usage_json)
    stat.hinted = bool(original.get("hinted"))
    stat.pins_ai, stat.pins_kept, stat.name_fixed, stat.type_fixed = acc.pins_ai, acc.pins_kept, acc.name_fixed, acc.type_fixed
    stat.missed, stat.extra, stat.renumbered = acc.missed, acc.extra, acc.renumbered
    stat.updated_at = now
    db.add(stat)
    return acc


def forget_project(db: Session, project_id: str) -> None:
    db.query(CorrectionRow).filter(CorrectionRow.project_id == project_id).delete()
    stat = db.get(LearningStat, project_id)
    if stat is not None:
        db.delete(stat)


def forget_all(db: Session) -> int:
    n = db.query(CorrectionRow).delete()
    db.query(LearningStat).delete()
    return n


def all_rows(db: Session) -> list[L.Row]:
    return [L.Row(r.project_id, r.part_number, r.kind, r.pin_number, r.pin_name, r.pin_type, r.field, r.ai_value, r.corrected_value,
                  r.created_at.timestamp() if r.created_at else 0.0) for r in db.query(CorrectionRow).all()]


def hints_for(db: Session, part_number: str) -> str:
    if not get_settings().learning_hints:
        return ""
    return L.build_hints(all_rows(db), part_number)


def summary(db: Session) -> dict:
    stats = db.query(LearningStat).all()
    total_ai = sum(s.pins_ai for s in stats)
    kept = sum(s.pins_kept for s in stats)

    def ratio(n: int, d: int) -> float | None:
        return round(n / d, 4) if d else None

    by_provider: dict[str, dict] = {}
    for s in stats:
        b = by_provider.setdefault(s.provider, {"provider": s.provider, "projects": 0, "pins": 0, "kept": 0})
        b["projects"] += 1
        b["pins"] += s.pins_ai
        b["kept"] += s.pins_kept
    providers = sorted(({**b, "accuracy": ratio(b["kept"], b["pins"])} for b in by_provider.values()), key=lambda b: -b["pins"])
    hinted = [s for s in stats if s.hinted]
    plain = [s for s in stats if not s.hinted]
    counts = Counter(r.kind for r in db.query(CorrectionRow).all())
    return {
        "projects_reviewed": len(stats),
        "pins_checked": total_ai,
        "pins_correct": kept,
        "accuracy": ratio(kept, total_ai),
        "name_accuracy": ratio(total_ai - sum(s.name_fixed for s in stats), total_ai),
        "type_accuracy": ratio(total_ai - sum(s.type_fixed for s in stats), total_ai),
        "missed_pins": sum(s.missed for s in stats),
        "extra_pins": sum(s.extra for s in stats),
        "corrections": dict(counts),
        "by_provider": providers,
        "with_hints": {"projects": len(hinted), "accuracy": ratio(sum(s.pins_kept for s in hinted), sum(s.pins_ai for s in hinted))},
        "without_hints": {"projects": len(plain), "accuracy": ratio(sum(s.pins_kept for s in plain), sum(s.pins_ai for s in plain))},
        "lessons": [t for _, t in L.general_lessons(all_rows(db))],
        "hints_enabled": get_settings().learning_hints,
    }


EXPORT_FIELDS = ["part_number", "kind", "pin_number", "pin_name", "pin_type", "field", "ai_value", "corrected_value", "ai_confidence", "ai_source"]


def export_rows(db: Session) -> list[dict]:
    return [{k: getattr(r, k) for k in EXPORT_FIELDS} for r in db.query(CorrectionRow).order_by(CorrectionRow.id).all()]


def export_jsonl(db: Session) -> str:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in export_rows(db))


def _csv_safe(value) -> str:
    """Spreadsheet formula injection: a cell starting with = + - @ is executed by Excel; prefix it."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def export_csv(db: Session) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(EXPORT_FIELDS)
    for r in export_rows(db):
        w.writerow([_csv_safe(r[k]) for k in EXPORT_FIELDS])
    return buf.getvalue()
