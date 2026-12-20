"""Who may see and change what (Step 13).

Roles are linear:  viewer < editor < reviewer < owner.
  viewer    read
  editor    create and edit drafts, submit for review
  reviewer  everything an editor can, plus approve/reject (never their own submission) and publish
  owner     everything, plus manage the team and delete
A project is visible to: its creator, every member of its team, an admin, and -- once published -- every signed-in user.
Edits are allowed only while a project is a draft (a submitted/approved/published project is frozen until sent back).

Row visibility is enforced twice: by the HTTP guard (middleware) and by an ORM filter that is added to EVERY query
on Project while a user is signed in, so a route that forgets to check still cannot leak or touch an invisible part.
When auth is off nothing here is active.
"""

from __future__ import annotations

import contextvars
from dataclasses import dataclass, field

from sqlalchemy import event, or_
from sqlalchemy.orm import Session, with_loader_criteria

from app.models.db_models import Membership, Project

ROLES = ("viewer", "editor", "reviewer", "owner")
RANK = {r: i + 1 for i, r in enumerate(ROLES)}


@dataclass(frozen=True)
class Principal:
    user_id: str
    is_admin: bool = False
    teams: dict = field(default_factory=dict)  # team_id -> role


current: contextvars.ContextVar[Principal | None] = contextvars.ContextVar("principal", default=None)
bypass: contextvars.ContextVar[bool] = contextvars.ContextVar("acl_bypass", default=False)


def role_rank(role: str | None) -> int:
    return RANK.get(role or "", 0)


def project_role(p: Principal | None, project: Project) -> str | None:
    """The principal's effective role on a project, or None for no access."""
    if p is None:
        return "owner"  # auth off
    if p.is_admin or project.owner_id == p.user_id:
        return "owner"
    role = p.teams.get(project.team_id) if project.team_id else None
    if role:
        return role
    return "viewer" if project.review_state == "published" else None


def can(p: Principal | None, project: Project, need: str) -> bool:
    return role_rank(project_role(p, project)) >= role_rank(need)


def may_edit(p: Principal | None, project: Project) -> bool:
    return project.review_state == "draft" and can(p, project, "editor")


def principal_for(db: Session, user) -> Principal:
    rows = db.query(Membership).filter(Membership.user_id == user.id).all()
    return Principal(user.id, bool(user.is_admin), {m.team_id: m.role for m in rows})


def lookup_project(db: Session, project_id: str) -> Project | None:
    """Fetch a project ignoring the visibility filter (the guard decides what to reveal)."""
    tok = bypass.set(True)
    try:
        return db.get(Project, project_id)
    finally:
        bypass.reset(tok)


def _visibility(p: Principal):
    if p.is_admin:
        return None
    conds = [Project.owner_id == p.user_id, Project.review_state == "published"]
    if p.teams:
        conds.append(Project.team_id.in_(list(p.teams)))
    return or_(*conds)


_installed = False


def install() -> None:
    """Register the ORM filter once (idempotent)."""
    global _installed
    if _installed:
        return
    _installed = True

    @event.listens_for(Session, "do_orm_execute")
    def _filter(state):
        p = current.get()
        if p is None or bypass.get() or not state.is_select:
            return
        cond = _visibility(p)
        if cond is not None:
            state.statement = state.statement.options(with_loader_criteria(Project, cond, include_aliases=True))

    @event.listens_for(Project, "before_insert")
    def _owner(mapper, connection, target):
        p = current.get()
        if p is not None and not target.owner_id:
            target.owner_id = p.user_id
