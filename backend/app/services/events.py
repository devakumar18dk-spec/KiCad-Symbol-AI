"""Live updates to the browser: Server-Sent Events (SSE) over plain HTTP -- no WebSocket server, no extra service.

A tiny in-process publish/subscribe bus. Each open /api/events connection owns a bounded queue; `publish` is safe to call
from ordinary (threaded) route code. A subscriber only receives events about parts they are allowed to see
(decided with the same rule as the REST API), so the live stream cannot leak what the REST API would hide.
A slow client whose queue fills is dropped rather than allowed to stall everybody else.
Single-process by design (fine for SQLite/expo scale); a multi-process deployment would swap this for Redis pub/sub.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import threading
from dataclasses import dataclass, field

from app.services.access import Principal

MAX_QUEUE = 100
MAX_PER_USER = 5


@dataclass(eq=False)  # compared by identity so it can live in a set
class Subscriber:
    principal: Principal
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(MAX_QUEUE))
    dropped: bool = False


_subs: set[Subscriber] = set()
_lock = threading.Lock()
_ids = itertools.count(1)


def subscribe(principal: Principal, loop: asyncio.AbstractEventLoop) -> Subscriber | None:
    """None when the user already has MAX_PER_USER open streams."""
    with _lock:
        if sum(1 for s in _subs if s.principal.user_id == principal.user_id) >= MAX_PER_USER:
            return None
        sub = Subscriber(principal, loop)
        _subs.add(sub)
        return sub


def unsubscribe(sub: Subscriber) -> None:
    with _lock:
        _subs.discard(sub)


def count() -> int:
    with _lock:
        return len(_subs)


def may_receive(p: Principal, ev: dict) -> bool:
    if p.is_admin or ev.get("owner_id") == p.user_id:
        return True
    if ev.get("team_id") and ev["team_id"] in p.teams:
        return True
    return ev.get("state") == "published"


def _put(sub: Subscriber, ev: dict) -> None:
    try:
        sub.queue.put_nowait(ev)
    except asyncio.QueueFull:
        sub.dropped = True


def publish(kind: str, project_id: str, owner_id: str | None, team_id: str | None, state: str, **extra) -> int:
    """Fan an event out to everyone allowed to see it. Returns how many subscribers received it."""
    ev = {"id": next(_ids), "kind": kind, "project_id": project_id, "owner_id": owner_id, "team_id": team_id, "state": state, **extra}
    with _lock:
        targets = [s for s in _subs if may_receive(s.principal, ev)]
    for s in targets:
        try:
            s.loop.call_soon_threadsafe(_put, s, ev)
        except RuntimeError:  # that connection's loop is gone
            unsubscribe(s)
    return len(targets)


def wire(ev: dict) -> bytes:
    """One SSE frame. Internal routing fields (owner/team) are not sent to the browser."""
    public = {k: v for k, v in ev.items() if k not in ("owner_id", "team_id")}
    return ("id: %d\nevent: %s\ndata: %s\n\n" % (ev["id"], ev["kind"], json.dumps(public, separators=(",", ":")))).encode()
