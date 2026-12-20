"""Accounts and teams: /api/auth/*  and  /api/teams/*  (active when AUTH_ENABLED=true; see auth_guard.py)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth_guard import COOKIE, token_from_scope
from app.config import get_settings
from app.database import get_db
from app.models.db_models import User
from app.services import accounts, audit

router = APIRouter(tags=["auth"])


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class Registration(Credentials):
    name: str = Field(max_length=100)


class TeamRequest(BaseModel):
    name: str = Field(max_length=100)


class MemberRequest(BaseModel):
    email: str = Field(max_length=254)
    role: str = Field(max_length=16)


def _fail(exc: accounts.AccountError):
    return HTTPException(status_code=exc.status, detail=str(exc))


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = accounts.user_for_token(db, token_from_scope(request.scope))
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in required")
    return user


def _public(user: User, db: Session) -> dict:
    return {"id": user.id, "email": user.email, "name": user.name, "is_admin": user.is_admin, "teams": accounts.my_teams(db, user)}


def _require_enabled():
    if not get_settings().auth_enabled:
        raise HTTPException(status_code=404, detail="Accounts are turned off (set AUTH_ENABLED=true)")


@router.get("/api/auth/status")
def status() -> dict:
    s = get_settings()
    return {"auth_enabled": s.auth_enabled, "registration_open": s.registration_open}


@router.post("/api/auth/register")
def register(body: Registration, response: Response, db: Session = Depends(get_db)) -> dict:
    _require_enabled()
    try:
        accounts.register(db, body.email, body.name, body.password, get_settings().registration_open)
        user, token = accounts.login(db, body.email, body.password, get_settings().session_days)
    except accounts.AccountError as exc:
        raise _fail(exc) from exc
    _set_cookie(response, token)
    return _public(user, db)


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(COOKIE, token, max_age=s.session_days * 86400, httponly=True, samesite="lax", secure=s.cookie_secure, path="/")


@router.post("/api/auth/login")
def login(body: Credentials, response: Response, db: Session = Depends(get_db)) -> dict:
    _require_enabled()
    try:
        user, token = accounts.login(db, body.email, body.password, get_settings().session_days)
    except accounts.AccountError as exc:
        raise _fail(exc) from exc
    _set_cookie(response, token)
    return {**_public(user, db), "token": token}  # token also returned for non-browser clients (the KiCad plugin / CLI)


@router.post("/api/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> None:
    accounts.logout(db, token_from_scope(request.scope))
    response.delete_cookie(COOKIE, path="/")


@router.get("/api/auth/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return _public(user, db)


@router.get("/api/auth/users")
def users(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Administrators only")
    return [{"id": u.id, "email": u.email, "name": u.name, "is_admin": u.is_admin, "disabled": u.disabled} for u in db.query(User).order_by(User.email)]


@router.put("/api/auth/users/{user_id}/disabled")
def set_disabled(user_id: str, body: dict, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Administrators only")
    try:
        u = accounts.set_disabled(db, user, user_id, bool(body.get("disabled", True)))
    except accounts.AccountError as exc:
        raise _fail(exc) from exc
    return {"id": u.id, "disabled": u.disabled}


@router.get("/api/teams")
def my_teams(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    return accounts.my_teams(db, user)


@router.post("/api/teams")
def create_team(body: TeamRequest, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    try:
        t = accounts.create_team(db, user, body.name)
    except accounts.AccountError as exc:
        raise _fail(exc) from exc
    return {"id": t.id, "name": t.name, "role": "owner"}


@router.get("/api/teams/{team_id}/members")
def team_members(team_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    try:
        return accounts.members(db, user, team_id)
    except accounts.AccountError as exc:
        raise _fail(exc) from exc


@router.put("/api/teams/{team_id}/members")
def set_member(team_id: str, body: MemberRequest, user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[dict]:
    try:
        accounts.set_member(db, user, team_id, body.email, body.role)
        return accounts.members(db, user, team_id)
    except accounts.AccountError as exc:
        raise _fail(exc) from exc


@router.delete("/api/teams/{team_id}/members/{user_id}")
def remove_member(team_id: str, user_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    try:
        accounts.remove_member(db, user, team_id, user_id)
    except accounts.AccountError as exc:
        raise _fail(exc) from exc
    return {"removed": user_id}


@router.get("/api/admin/audit")
def audit_log(limit: int = 100, offset: int = 0, subject: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Administrators only")
    v = audit.verify(db)
    rows = audit.entries(db, max(1, min(limit, 500)), max(0, offset), subject)
    return {"verified": v.ok, "entries": v.entries, "head": v.head, "broken_at": v.broken_at, "reason": v.reason,
            "items": [{"seq": r.seq, "ts": r.ts, "actor": r.actor, "action": r.action, "subject": r.subject, "detail": r.detail_json, "hash": r.hash} for r in rows]}
