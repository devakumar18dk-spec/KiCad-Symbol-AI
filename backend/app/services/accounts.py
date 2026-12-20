"""Users, sessions and teams (database layer over services/auth.py and services/access.py)."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.db_models import AuthSession, Membership, Team, User
from app.services import audit, auth
from app.services.access import ROLES

throttle = auth.Throttle()


class AccountError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)  # SQLite returns naive datetimes


# ------------------------------------------------------------------ users
def register(db: Session, email: str, name: str, password: str, registration_open: bool = True) -> User:
    try:
        email, name = auth.normalize_email(email), auth.clean_name(name)
        auth.check_password_policy(password, email)
    except auth.AuthError as exc:
        raise AccountError(str(exc), 422) from exc
    first = db.query(User).count() == 0
    if not first and not registration_open:
        raise AccountError("Registration is closed; ask an admin to add you", 403)
    if db.query(User).filter(User.email == email).first():
        raise AccountError("That email is already registered", 409)
    user = User(email=email, name=name, pw_hash=auth.hash_password(password), is_admin=first)
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:  # two sign-ups with one email at the same instant
        db.rollback()
        raise AccountError("That email is already registered", 409) from exc
    audit.record(db, user.id, "register", user.id, {"admin": first})
    return user


def login(db: Session, email: str, password: str, days: int = 14, now: float | None = None) -> tuple[User, str]:
    """Returns (user, session token). The SAME error for unknown email, wrong password and disabled account, and the
    same amount of hashing work, so the response does not reveal which emails exist."""
    now = time.monotonic() if now is None else now
    try:
        email = auth.normalize_email(email)
    except auth.AuthError:
        auth.verify_password(password or "", auth.DUMMY_HASH)
        raise AccountError("Wrong email or password", 401)
    wait = throttle.retry_after(email, now)
    if wait > 0:
        raise AccountError("Too many attempts. Try again in %d seconds" % (int(wait) + 1), 429)
    user = db.query(User).filter(User.email == email).first()
    ok = auth.verify_password(password or "", user.pw_hash if user else auth.DUMMY_HASH)
    if not user or not ok or user.disabled:
        throttle.failure(email, now)
        audit.record(db, user.id if user else "anonymous", "login_failed", user.id if user else "", {"email": email})
        raise AccountError("Wrong email or password", 401)
    throttle.success(email)
    if auth.needs_rehash(user.pw_hash):
        user.pw_hash = auth.hash_password(password)
    token = auth.new_token()
    n = datetime.now(timezone.utc)
    db.query(AuthSession).filter(AuthSession.expires_at < n).delete()  # tidy old sessions
    db.add(AuthSession(digest=auth.token_digest(token), user_id=user.id, expires_at=n + timedelta(days=days)))
    db.commit()
    audit.record(db, user.id, "login", user.id)
    return user, token


def user_for_token(db: Session, token: str | None) -> User | None:
    if not token or len(token) > 200:
        return None
    s = db.get(AuthSession, auth.token_digest(token))
    if s is None:
        return None
    if _utc(s.expires_at) < datetime.now(timezone.utc):
        db.delete(s)
        db.commit()
        return None
    user = db.get(User, s.user_id)
    return user if user and not user.disabled else None


def logout(db: Session, token: str | None) -> None:
    if token:
        db.query(AuthSession).filter(AuthSession.digest == auth.token_digest(token)).delete()
        db.commit()


def set_disabled(db: Session, actor: User, user_id: str, disabled: bool) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise AccountError("User not found", 404)
    if user.id == actor.id:
        raise AccountError("You cannot disable your own account", 409)
    user.disabled = disabled
    if disabled:
        db.query(AuthSession).filter(AuthSession.user_id == user.id).delete()  # kicked out immediately
    db.commit()
    audit.record(db, actor.id, "user_disabled" if disabled else "user_enabled", user.id)
    return user


# ------------------------------------------------------------------ teams
def _team_name(name: str) -> str:
    name = " ".join((name or "").split())
    if not name or len(name) > 60 or any(not c.isprintable() for c in name):
        raise AccountError("Team name must be 1-60 printable characters", 422)
    return name


def create_team(db: Session, actor: User, name: str) -> Team:
    name = _team_name(name)
    if db.query(Team).filter(Team.name == name).first():
        raise AccountError("A team with that name already exists", 409)
    team = Team(name=name, created_by=actor.id)
    db.add(team)
    db.flush()
    db.add(Membership(team_id=team.id, user_id=actor.id, role="owner"))
    db.commit()
    audit.record(db, actor.id, "team_created", team.id, {"name": name})
    return team


def member_role(db: Session, team_id: str, user_id: str) -> str | None:
    m = db.get(Membership, (team_id, user_id))
    return m.role if m else None


def require_team_owner(db: Session, actor: User, team_id: str) -> None:
    if db.get(Team, team_id) is None:
        raise AccountError("Team not found", 404)
    role = member_role(db, team_id, actor.id)
    if role is None and not actor.is_admin:
        raise AccountError("Team not found", 404)  # do not reveal teams you are not in
    if role != "owner" and not actor.is_admin:
        raise AccountError("Only a team owner can do that", 403)


def _owners(db: Session, team_id: str) -> int:
    return db.query(Membership).filter(Membership.team_id == team_id, Membership.role == "owner").count()


def set_member(db: Session, actor: User, team_id: str, email: str, role: str) -> Membership:
    require_team_owner(db, actor, team_id)
    if role not in ROLES:
        raise AccountError("Role must be one of: " + ", ".join(ROLES), 422)
    try:
        email = auth.normalize_email(email)
    except auth.AuthError as exc:
        raise AccountError(str(exc), 422) from exc
    user = db.query(User).filter(User.email == email).first()
    if user is None or user.disabled:
        raise AccountError("No active account with that email (they must register first)", 404)
    m = db.get(Membership, (team_id, user.id))
    if m is None:
        m = Membership(team_id=team_id, user_id=user.id, role=role)
        db.add(m)
    else:
        if m.role == "owner" and role != "owner" and _owners(db, team_id) <= 1:
            raise AccountError("A team needs at least one owner", 409)
        m.role = role
    db.commit()
    audit.record(db, actor.id, "member_set", team_id, {"user": user.id, "role": role})
    return m


def remove_member(db: Session, actor: User, team_id: str, user_id: str) -> None:
    if user_id != actor.id:  # leaving is always allowed; removing someone else needs ownership
        require_team_owner(db, actor, team_id)
    m = db.get(Membership, (team_id, user_id))
    if m is None:
        raise AccountError("That person is not in the team", 404)
    if m.role == "owner" and _owners(db, team_id) <= 1:
        raise AccountError("A team needs at least one owner", 409)
    db.delete(m)
    db.commit()
    audit.record(db, actor.id, "member_removed", team_id, {"user": user_id})


def my_teams(db: Session, user: User) -> list[dict]:
    rows = db.query(Membership, Team).join(Team, Team.id == Membership.team_id).filter(Membership.user_id == user.id).all()
    return [{"id": t.id, "name": t.name, "role": m.role} for m, t in rows]


def members(db: Session, actor: User, team_id: str) -> list[dict]:
    if db.get(Team, team_id) is None or (member_role(db, team_id, actor.id) is None and not actor.is_admin):
        raise AccountError("Team not found", 404)
    rows = db.query(Membership, User).join(User, User.id == Membership.user_id).filter(Membership.team_id == team_id).all()
    return sorted(({"user_id": u.id, "name": u.name, "email": u.email, "role": m.role} for m, u in rows), key=lambda r: r["email"])
