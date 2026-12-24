"""Accounts for the web app: passwords, sessions, API tokens, roles. Standard library only.

Only hashes are stored: scrypt for passwords, SHA-256 for session and API tokens (they are 256 random bits, so
there is nothing to guess). A copy of the database does not let anyone sign in.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time

ROLES = ["viewer", "analyst", "admin"]  # each can do everything the one before can
N, R, PAR = 2 ** 15, 8, 3               # OWASP's scrypt setting: about 0.2 s and 32 MB a try
IDLE, LONGEST = 24 * 3600, 7 * 86400    # signed out after a day unused, or a week in any case
COMMON = ("password", "123456", "qwerty", "letmein", "welcome", "admin", "iloveyou")
_slots = threading.Semaphore(2)         # a burst of sign-ins must not use up the memory


class AuthError(ValueError):
    """Shown to the person as is. wait: seconds until another try is worth it."""

    def __init__(self, text: str, wait: int = 0):
        super().__init__(text)
        self.wait = wait


def _scrypt(pw: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    with _slots:
        return hashlib.scrypt(pw.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${N}${R}${PAR}${salt.hex()}${_scrypt(pw, salt, N, R, PAR).hex()}"


def check_password(pw: str, stored: str) -> bool:
    _, n, r, p, salt, want = stored.split("$")
    return hmac.compare_digest(_scrypt(pw, bytes.fromhex(salt), int(n), int(r), int(p)).hex(), want)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def password_problem(pw: str, email: str) -> str:
    low = pw.lower()
    if len(pw) < 12:
        return "use at least 12 characters"
    if len(pw) > 200:
        return "use at most 200 characters"
    if len(set(pw)) < 5 or low.strip("0123456789!.") in COMMON or email.split("@")[0].lower() in (low, low.strip("0123456789!.")):
        return "that password is too easy to guess"
    return ""


class Auth:
    def __init__(self, db):
        self.db = db
        self._fails: dict = {}
        self._lock = threading.Lock()
        self._decoy = None

    # ------------------------------------------------------------ people
    def any_users(self) -> bool:
        return self.db.one("SELECT 1 x FROM users LIMIT 1") is not None

    def users(self) -> list[dict]:
        return self.db.all("SELECT id,email,name,role,disabled,must_change,created,last_login FROM users ORDER BY name COLLATE NOCASE")

    def add_user(self, email: str, name: str, role: str, password: str | None = None) -> str:
        """Returns the password: a generated one must be passed on, and changed at the first sign-in."""
        email, name = email.strip().lower(), name.strip()[:80]
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 200:
            raise AuthError("that is not an email address")
        if role not in ROLES:
            raise AuthError(f"roles are {', '.join(ROLES)}")
        if not self.any_users() and role != "admin":
            raise AuthError("the first person must be an admin, or nobody could add the others")
        if self.db.one("SELECT 1 x FROM users WHERE email=?", email):
            raise AuthError(f"{email} already has an account")
        made = password is None
        password = password or secrets.token_urlsafe(12)
        if password_problem(password, email):
            raise AuthError(password_problem(password, email))
        self.db.write("INSERT INTO users (email,name,role,pw,must_change,created) VALUES (?,?,?,?,?,?)",
                      email, name or email.split("@")[0], role, hash_password(password), int(made), time.time())
        return password

    def update_user(self, uid: int, role: str | None = None, disabled: bool | None = None) -> None:
        u = self.db.one("SELECT * FROM users WHERE id=?", uid)
        if not u:
            raise AuthError("unknown person")
        role = role or u["role"]
        off = u["disabled"] if disabled is None else int(disabled)
        if role not in ROLES:
            raise AuthError(f"roles are {', '.join(ROLES)}")
        with self.db.conn._l:  # two admins demoting each other must not leave none
            others = self.db.one("SELECT 1 x FROM users WHERE role='admin' AND disabled=0 AND id!=?", uid)
            if not others and u["role"] == "admin" and not u["disabled"] and (role != "admin" or off):
                raise AuthError("there must be at least one active admin")
            self.db.write("UPDATE users SET role=?, disabled=? WHERE id=?", role, off, uid)
        if off:
            self.sign_out_everywhere(uid)
            self.db.write("DELETE FROM tokens WHERE user_id=?", uid)

    def reset_password(self, uid: int) -> str:
        pw = secrets.token_urlsafe(12)
        self.db.write("UPDATE users SET pw=?, must_change=1 WHERE id=?", hash_password(pw), uid)
        self.sign_out_everywhere(uid)
        return pw

    def change_password(self, uid: int, old: str, new: str) -> None:
        u = self.db.one("SELECT * FROM users WHERE id=?", uid)
        self._throttle(("pw", uid))
        if not u or not check_password(old, u["pw"]):
            self._failed(("pw", uid))
            raise AuthError("the current password is not right")
        if new == old or password_problem(new, u["email"]):
            raise AuthError("choose a different password" if new == old else password_problem(new, u["email"]))
        self.db.write("UPDATE users SET pw=?, must_change=0 WHERE id=?", hash_password(new), uid)
        self.sign_out_everywhere(uid)

    # ------------------------------------------------------------ signing in
    def login(self, email: str, password: str, ip: str = "") -> tuple[dict, str]:
        email = email.strip().lower()[:200]
        keys = ((email, ip), ("ip", ip))
        for k, free in zip(keys, (5, 30)):
            self._throttle(k, free)
        u = self.db.one("SELECT * FROM users WHERE email=?", email)
        if not self._decoy:
            self._decoy = hash_password(secrets.token_hex(8))
        # unknown and disabled accounts take as long and read the same, so nobody can find out who has one
        ok = check_password(password[:200], u["pw"] if u else self._decoy) and u and not u["disabled"]
        if not ok:
            for k in keys:
                self._failed(k)
            raise AuthError("that email and password do not match")
        with self._lock:
            self._fails.pop(keys[0], None)
        self.db.write("UPDATE users SET last_login=? WHERE id=?", time.time(), u["id"])
        return self._public(u), self.start_session(u["id"])

    def start_session(self, uid: int) -> str:
        token, now = secrets.token_urlsafe(32), time.time()
        self.db.write("INSERT INTO sessions VALUES (?,?,?,?)", _digest(token), uid, now, now)
        return token

    def session(self, token: str) -> dict | None:
        if not token:
            return None
        now, h = time.time(), _digest(token)
        s = self.db.one("SELECT u.*, s.created started, s.seen FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.hash=? AND u.disabled=0", h)
        if not s or now - s["seen"] > IDLE or now - s["started"] > LONGEST:
            return None
        if now - s["seen"] > 60:
            self.db.write("UPDATE sessions SET seen=? WHERE hash=?", now, h)
        return self._public(s)

    def sign_out(self, token: str) -> None:
        self.db.write("DELETE FROM sessions WHERE hash=?", _digest(token))

    def sign_out_everywhere(self, uid: int) -> None:
        self.db.write("DELETE FROM sessions WHERE user_id=?", uid)

    @staticmethod
    def _public(u) -> dict:
        return {k: u[k] for k in ("id", "email", "name", "role")} | {"must_change": bool(u["must_change"])}

    def _throttle(self, key, free: int = 5) -> None:
        """After a few misses each new try has to wait: 30 s, 60 s, ... up to 15 minutes."""
        with self._lock:
            n, last = self._fails.get(key, (0, 0))
        wait = 0 if n < free else min(900, 30 * 2 ** min(n - free, 6)) - (time.monotonic() - last)
        if wait > 0:
            raise AuthError(f"too many tries. Wait {int(wait // 60) + 1} min and try again", int(wait) + 1)

    def _failed(self, key) -> None:
        now = time.monotonic()
        with self._lock:
            n, _ = self._fails.get(key, (0, 0))
            self._fails[key] = (n + 1, now)
            if len(self._fails) > 10_000:  # forget the oldest rather than grow without end
                self._fails = {k: v for k, v in self._fails.items() if now - v[1] < 3600}

    # ------------------------------------------------------------ API tokens
    def new_token(self, uid: int, name: str) -> str:
        name = name.strip()[:80]
        if not name:
            raise AuthError("give the token a name, so you know later what uses it")
        token = "levi_" + secrets.token_urlsafe(32)
        self.db.write("INSERT INTO tokens (hash,user_id,name,created) VALUES (?,?,?,?)", _digest(token), uid, name, time.time())
        return token

    def token_user(self, token: str) -> dict | None:
        t = self.db.one("SELECT u.*, t.id tid, t.used FROM tokens t JOIN users u ON u.id=t.user_id WHERE t.hash=? AND u.disabled=0", _digest(token))
        if not t:
            return None
        if time.time() - (t["used"] or 0) > 60:
            self.db.write("UPDATE tokens SET used=? WHERE id=?", time.time(), t["tid"])
        return self._public(t) | {"token": True}


def may(user: dict, role: str) -> bool:
    return ROLES.index(user["role"]) >= ROLES.index(role)
