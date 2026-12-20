"""Tamper-evident audit log: a hash chain (the idea behind git commits and certificate transparency logs).

Every entry stores prev_hash (the previous entry's hash) and its own hash = SHA-256 over prev_hash and the entry's
canonical JSON. Editing, deleting, inserting or reordering any past row breaks every hash after it, which
`verify` finds and reports precisely. The table also forbids two rows extending the same predecessor (no forks).

Limit: someone who controls the database AND recomputes every later hash can rewrite history; `head()` is
the value to copy somewhere else (print it, email it) to make that detectable too.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.db_models import AuditEntry

GENESIS = "0" * 64
_lock = threading.Lock()


def _canonical(ts: str, actor: str, action: str, subject: str, detail: dict) -> str:
    return json.dumps([ts, actor, action, subject, detail], sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def entry_hash(prev_hash: str, ts: str, actor: str, action: str, subject: str, detail: dict) -> str:
    return hashlib.sha256((prev_hash + "\n" + _canonical(ts, actor, action, subject, detail)).encode()).hexdigest()


def _clip(detail: dict | None) -> dict:
    out = {}
    for k, v in (detail or {}).items():
        out[str(k)[:40]] = v if isinstance(v, (int, float, bool)) or v is None else str(v)[:300]
    return out


def record(db: Session, actor: str, action: str, subject: str = "", detail: dict | None = None, now: datetime | None = None) -> AuditEntry:
    """Append an entry and commit. Serialised so the chain cannot fork inside one process."""
    ts = (now or datetime.now(timezone.utc)).isoformat()
    detail = _clip(detail)
    with _lock:
        last = db.query(AuditEntry).order_by(AuditEntry.seq.desc()).first()
        prev = last.hash if last else GENESIS
        row = AuditEntry(ts=ts, actor=actor[:64], action=action[:40], subject=subject[:64], detail_json=detail,
                         prev_hash=prev, hash=entry_hash(prev, ts, actor[:64], action[:40], subject[:64], detail))
        db.add(row)
        db.commit()
    return row


@dataclass
class Verification:
    ok: bool
    entries: int
    head: str
    broken_at: int | None = None  # seq of the first bad entry
    reason: str = ""


def verify(db: Session) -> Verification:
    prev, n = GENESIS, 0
    for row in db.query(AuditEntry).order_by(AuditEntry.seq).yield_per(500):
        n += 1
        if row.prev_hash != prev:
            return Verification(False, n, prev, row.seq, "an entry was removed, inserted or reordered before this one")
        if entry_hash(row.prev_hash, row.ts, row.actor, row.action, row.subject, row.detail_json or {}) != row.hash:
            return Verification(False, n, prev, row.seq, "this entry was modified after it was written")
        prev = row.hash
    return Verification(True, n, prev)


def head(db: Session) -> str:
    last = db.query(AuditEntry).order_by(AuditEntry.seq.desc()).first()
    return last.hash if last else GENESIS


def entries(db: Session, limit: int = 100, offset: int = 0, subject: str | None = None) -> list[AuditEntry]:
    q = db.query(AuditEntry)
    if subject:
        q = q.filter(AuditEntry.subject == subject)
    return q.order_by(AuditEntry.seq.desc()).offset(offset).limit(limit).all()
