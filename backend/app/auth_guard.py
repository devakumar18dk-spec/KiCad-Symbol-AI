"""HTTP guard (ASGI middleware). Inactive unless AUTH_ENABLED=true.

For every /api request except the public ones: identify the user from the session cookie or `Authorization: Bearer`,
put them in the access context (which also activates the ORM visibility filter), and for any path that names a part
(a 32-hex id after /projects/, /library/ or /package/) check it is visible (else 404 -- existence is not revealed)
and, for writes, that the user may edit it (role + draft state).
"""

from __future__ import annotations

import json
import re

from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import get_settings
from app.database import SessionLocal
from app.services import accounts, access

COOKIE = "ksa_session"
PUBLIC_EXACT = {"/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/register", "/api/plugin/download"}
PROJECT_PATH = re.compile(r"^/api/(projects|library|package|review)/([0-9a-f]{32})(?:/|$)")
# POST/PUT on a part that only READ data or compute something stay allowed on a frozen part:
READ_ONLY_POSTS = re.compile(r"^/api/(?:projects/[0-9a-f]{32}/(?:self-check|export)|package/[0-9a-f]{32}/read-footprint)$")
ADMIN_PREFIXES = ("/api/learning", "/api/admin")


def _json(status: int, detail: str):
    body = json.dumps({"detail": detail}).encode()
    return status, body


async def _send(send: Send, status: int, body: bytes, extra=()):
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), *extra]})
    await send({"type": "http.response.body", "body": body})


def token_from_scope(scope: Scope) -> str | None:
    headers = {k.lower(): v for k, v in scope.get("headers", [])}
    auth_h = headers.get(b"authorization", b"").decode("latin-1")
    if auth_h.lower().startswith("bearer "):
        return auth_h[7:].strip() or None
    for part in headers.get(b"cookie", b"").decode("latin-1").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE and v:
            return v
    return None


class AuthGuard:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not get_settings().auth_enabled or not path.startswith("/api/") \
                or path in PUBLIC_EXACT or scope.get("method") == "OPTIONS":
            return await self.app(scope, receive, send)
        method = scope.get("method", "GET")
        token = token_from_scope(scope)
        db = SessionLocal()
        try:
            user = accounts.user_for_token(db, token)
            if user is None:
                s, b = _json(401, "Sign in required")
                return await _send(send, s, b)
            principal = access.principal_for(db, user)
            if path.startswith(ADMIN_PREFIXES) and not user.is_admin:
                s, b = _json(403, "Administrators only")
                return await _send(send, s, b)
            m = PROJECT_PATH.match(path)
            if m:
                project = access.lookup_project(db, m.group(2))
                if project is not None:
                    if access.project_role(principal, project) is None:
                        s, b = _json(404, "Project not found")
                        return await _send(send, s, b)
                    if m.group(1) != "review" and method not in ("GET", "HEAD") and not READ_ONLY_POSTS.match(path):  # review has its own rules
                        if method == "DELETE" and path == "/api/projects/" + project.id:
                            ok = access.can(principal, project, "owner")
                            why = "Only the owner can delete a part"
                        else:
                            ok = access.may_edit(principal, project)
                            why = ("This part is %s and cannot be edited" % project.review_state.replace("_", " ")) \
                                if project.review_state != "draft" else "You have read-only access to this part"
                        if not ok:
                            s, b = _json(403, why)
                            return await _send(send, s, b)
        finally:
            db.close()
        scope.setdefault("state", {})["user_id"] = user.id
        ctx = access.current.set(principal)
        try:
            await self.app(scope, receive, send)
        finally:
            access.current.reset(ctx)
