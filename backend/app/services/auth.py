"""Pure authentication primitives (no database, no web framework): password hashing, password policy,
session tokens, and a login throttle. Everything time-dependent takes the clock as an argument so it is testable.

- Passwords: scrypt (memory-hard, in the standard library), per-password random salt, constant-time compare.
  Stored as  scrypt$N$r$p$salt_b64$hash_b64  so the cost can be raised later and old hashes still verify.
- Session tokens: 256 random bits handed to the browser; only their SHA-256 is stored, so a leaked database
  cannot be replayed as logins.
- Throttle: after MAX_FAILS wrong passwords for one email the account is locked for LOCK_SECONDS (per email, so one
  attacker cannot lock out everybody, and failures decay).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import unicodedata

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
MIN_PASSWORD, MAX_PASSWORD = 10, 128
MAX_FAILS, LOCK_SECONDS = 5, 60.0
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]{1,63}(\.[A-Za-z0-9\-]{1,63})+$")
COMMON = {"password", "password1", "1234567890", "qwertyuiop", "iloveyou12", "letmein123", "welcome123", "admin12345"}


class AuthError(ValueError):
    """A problem with user input (shown to the user as is)."""


def normalize_email(email: str) -> str:
    email = unicodedata.normalize("NFKC", (email or "")).strip().lower()
    if len(email) > 254 or not EMAIL_RE.match(email) or ".." in email:
        raise AuthError("Enter a valid email address")
    return email


def clean_name(name: str) -> str:
    name = " ".join(unicodedata.normalize("NFKC", name or "").split())
    if not name or len(name) > 60 or any(unicodedata.category(c).startswith("C") for c in name):
        raise AuthError("Name must be 1-60 printable characters")
    return name


def check_password_policy(password: str, email: str = "") -> None:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise AuthError("Password must be at least %d characters" % MIN_PASSWORD)
    if len(password) > MAX_PASSWORD:
        raise AuthError("Password must be at most %d characters" % MAX_PASSWORD)
    low = password.lower()
    if low in COMMON or len(set(low)) < 4:
        raise AuthError("That password is too easy to guess")
    local = email.split("@")[0].lower() if email else ""
    if local and len(local) >= 4 and local in low:
        raise AuthError("Password must not contain your email name")


def hash_password(password: str, salt: bytes | None = None, n: int = SCRYPT_N, r: int = SCRYPT_R, p: int = SCRYPT_P) -> str:
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.scrypt(unicodedata.normalize("NFKC", password).encode(), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=64 * 1024 * 1024)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return "scrypt$%d$%d$%d$%s$%s" % (n, r, p, b64(salt), b64(digest))


def verify_password(password: str, stored: str) -> bool:
    """False for a wrong password OR a malformed hash -- never raises."""
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        n, r, p = int(n), int(r), int(p)
        if n > 2**20 or r > 32 or p > 16:  # a tampered row must not become a CPU/memory bomb
            return False
        expect = base64.b64decode(salt), base64.b64decode(digest)
        got = hashlib.scrypt(unicodedata.normalize("NFKC", password or "").encode(), salt=expect[0], n=n, r=r, p=p, dklen=len(expect[1]), maxmem=256 * 1024 * 1024)
        return hmac.compare_digest(got, expect[1])
    except (ValueError, TypeError):
        return False


def needs_rehash(stored: str) -> bool:
    try:
        _, n, r, p, _, _ = stored.split("$")
        return (int(n), int(r), int(p)) < (SCRYPT_N, SCRYPT_R, SCRYPT_P)
    except ValueError:
        return True


# a hash of a random secret, verified against when the email is unknown so unknown/known emails cost the same time
DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Throttle:
    """Per-key failure counter with a lock window. `now` is injected (seconds)."""

    def __init__(self, max_fails: int = MAX_FAILS, lock_seconds: float = LOCK_SECONDS):
        self.max_fails, self.lock_seconds = max_fails, lock_seconds
        self._state: dict[str, tuple[int, float]] = {}  # key -> (fails, locked_until)

    def retry_after(self, key: str, now: float) -> float:
        fails, until = self._state.get(key, (0, 0.0))
        return max(0.0, until - now)

    def failure(self, key: str, now: float) -> None:
        fails, until = self._state.get(key, (0, 0.0))
        if until and now >= until:  # lock expired: start counting afresh
            fails = 0
        fails += 1
        until = now + self.lock_seconds if fails >= self.max_fails else 0.0
        self._state[key] = (fails, until)
        if len(self._state) > 10000:  # bound memory against key-spraying
            for k in sorted(self._state, key=lambda k: self._state[k][1])[:5000]:
                self._state.pop(k, None)

    def success(self, key: str) -> None:
        self._state.pop(key, None)
