"""Review and publish workflow + live event stream.

  draft --submit--> in_review --approve--> approved --publish--> published
     ^                  |  \\--reject------> draft (with a required note)
     |                  \\--withdraw------> draft
     +-------------------------------------------------- unpublish (owner)
Approval is bound to the exact content (a SHA-256 of symbol + package): publishing re-checks it, so a part changed
after approval can never be published on the old approval. Four-eyes: whoever submitted cannot approve
(REVIEW_FOUR_EYES=false relaxes that for solo use).
"""

from __future__ import annotations

import asyncio
import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models.db_models import Membership, Project, Team, User
from app.routers.auth import current_user
from app.services import access, accounts, audit, events

router = APIRouter(tags=["review"])
STATES = ("draft", "in_review", "approved", "published")


class Note(BaseModel):
    note: str = Field("", max_length=500)


class TeamChoice(BaseModel):
    team_id: str | None = Field(None, max_length=32)


def content_hash(p: Project) -> str:
    blob = json.dumps({"part": p.part_number, "symbol": p.symbol_json, "package": p.package_json}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def _view(p: Project, db: Session, principal: access.Principal) -> dict:
    team = db.get(Team, p.team_id) if p.team_id else None
    role = access.project_role(principal, p)
    return {"id": p.id, "part_number": p.part_number, "state": p.review_state, "note": p.review_note or "",
            "team_id": p.team_id, "team_name": team.name if team else None, "owner_id": p.owner_id, "submitted_by": p.submitted_by,
            "your_role": role, "approved_content_current": bool(p.approved_hash) and p.approved_hash == content_hash(p),
            "can": {"edit": access.may_edit(principal, p), "submit": p.review_state == "draft" and access.can(principal, p, "editor") and bool(p.symbol_json),
                    "review": p.review_state == "in_review" and access.can(principal, p, "reviewer"),
                    "publish": p.review_state == "approved" and access.can(principal, p, "reviewer")}}


def _get(db: Session, project_id: str, principal: access.Principal) -> Project:
    p = access.lookup_project(db, project_id)
    if p is None or access.project_role(principal, p) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _need(principal, p, role: str, msg: str) -> None:
    if not access.can(principal, p, role):
        raise HTTPException(status_code=403, detail=msg)


def _expect(p: Project, *states: str) -> None:
    if p.review_state not in states:
        raise HTTPException(status_code=409, detail="This part is %s; that action needs it to be %s" % (p.review_state.replace("_", " "), " or ".join(s.replace("_", " ") for s in states)))


def _move(db: Session, user: User, p: Project, new_state: str, action: str, note: str = "") -> None:
    old = p.review_state
    p.review_state = new_state
    p.review_note = note or None
    db.commit()
    audit.record(db, user.id, action, p.id, {"from": old, "to": new_state, "note": note})
    events.publish("review", p.id, p.owner_id, p.team_id, new_state, part_number=p.part_number, action=action, actor=user.name)


@router.get("/api/review/queue")
def queue(state: str = "in_review", user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Parts waiting in a state that this person can act on (reviewers see in_review; publishers see approved)."""
    if state not in STATES:
        raise HTTPException(status_code=422, detail="state must be one of: " + ", ".join(STATES))
    pr = access.principal_for(db, user)
    rows = db.query(Project).filter(Project.review_state == state).order_by(Project.updated_at.desc()).limit(200).all()
    return [_view(p, db, pr) for p in rows if p.team_id and access.can(pr, p, "reviewer")]


@router.get("/api/review/{project_id}")
def status(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    pr = access.principal_for(db, user)
    return _view(_get(db, project_id, pr), db, pr)


@router.put("/api/review/{project_id}/team")
def set_team(project_id: str, body: TeamChoice, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    pr = access.principal_for(db, user)
    p = _get(db, project_id, pr)
    _need(pr, p, "owner", "Only the owner of a part can move it to a team")
    _expect(p, "draft")
    if body.team_id is not None:
        if db.get(Team, body.team_id) is None or (not user.is_admin and access.role_rank(pr.teams.get(body.team_id)) < access.RANK["editor"]):
            raise HTTPException(status_code=404, detail="Team not found")
    p.team_id = body.team_id
    db.commit()
    audit.record(db, user.id, "part_team_set", p.id, {"team": body.team_id})
    events.publish("review", p.id, p.owner_id, p.team_id, p.review_state, part_number=p.part_number, action="team_set", actor=user.name)
    return _view(p, db, access.principal_for(db, user))


@router.post("/api/review/{project_id}/submit")
def submit(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    pr = access.principal_for(db, user)
    p = _get(db, project_id, pr)
    _need(pr, p, "editor", "You need editor access to submit this part")
    _expect(p, "draft")
    if not p.team_id:
        raise HTTPException(status_code=422, detail="Move the part to a team before submitting it for review")
    if not p.symbol_json:
        raise HTTPException(status_code=422, detail="This part has no symbol yet; finish extraction first")
    p.submitted_by = user.id
    p.approved_hash = None
    _move(db, user, p, "in_review", "submitted")
    return _view(p, db, pr)


@router.post("/api/review/{project_id}/withdraw")
def withdraw(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    pr = access.principal_for(db, user)
    p = _get(db, project_id, pr)
    _expect(p, "in_review", "approved")
    if p.submitted_by != user.id:
        _need(pr, p, "owner", "Only the person who submitted it, or an owner, can withdraw this part")
    p.approved_hash = None
    _move(db, user, p, "draft", "withdrawn")
    return _view(p, db, pr)


def _check_reviewer(user: User, pr, p: Project) -> None:
    _need(pr, p, "reviewer", "You need reviewer access to do that")
    if get_settings().review_four_eyes and p.submitted_by == user.id:
        raise HTTPException(status_code=403, detail="You submitted this part, so someone else must approve it")


@router.post("/api/review/{project_id}/approve")
def approve(project_id: str, body: Note | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    pr = access.principal_for(db, user)
    p = _get(db, project_id, pr)
    _expect(p, "in_review")
    _check_reviewer(user, pr, p)
    p.approved_hash = content_hash(p)
    _move(db, user, p, "approved", "approved", (body.note if body else "").strip())
    return _view(p, db, pr)


@router.post("/api/review/{project_id}/reject")
def reject(project_id: str, body: Note, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    pr = access.principal_for(db, user)
    p = _get(db, project_id, pr)
    _expect(p, "in_review")
    _check_reviewer(user, pr, p)
    note = body.note.strip()
    if not note:
        raise HTTPException(status_code=422, detail="Say what needs fixing (a note is required)")
    p.approved_hash = None
    _move(db, user, p, "draft", "rejected", note)
    return _view(p, db, pr)


@router.post("/api/review/{project_id}/publish")
def publish(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    pr = access.principal_for(db, user)
    p = _get(db, project_id, pr)
    _expect(p, "approved")
    _need(pr, p, "reviewer", "You need reviewer access to publish")
    if not p.approved_hash or p.approved_hash != content_hash(p):
        p.approved_hash = None
        _move(db, user, p, "draft", "approval_invalidated", "The part changed after it was approved; review it again")
        raise HTTPException(status_code=409, detail="The part changed after approval; it was sent back to draft")
    _move(db, user, p, "published", "published")
    return _view(p, db, pr)


@router.post("/api/review/{project_id}/unpublish")
def unpublish(project_id: str, body: Note | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    pr = access.principal_for(db, user)
    p = _get(db, project_id, pr)
    _expect(p, "published")
    _need(pr, p, "owner", "Only an owner can take a published part back")
    p.approved_hash = None
    _move(db, user, p, "draft", "unpublished", (body.note if body else "").strip())
    return _view(p, db, pr)


@router.get("/api/events")
async def stream(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    pr = access.principal_for(db, user)
    db.close()  # do not hold a DB connection for the life of the stream
    sub = events.subscribe(pr, asyncio.get_running_loop())
    if sub is None:
        raise HTTPException(status_code=429, detail="Too many open live connections")

    async def gen():
        try:
            yield b"retry: 3000\n: connected\n\n"
            while not sub.dropped:
                try:
                    ev = await asyncio.wait_for(sub.queue.get(), timeout=15)
                    yield events.wire(ev)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        break
                    yield b": keep-alive\n\n"
        finally:
            events.unsubscribe(sub)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
