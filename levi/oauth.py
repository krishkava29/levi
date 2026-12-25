"""Lets an AI assistant connect to a team's Levi as the person who signs in and says yes. Standard library only.

The parts of OAuth 2.1 that the Model Context Protocol asks for: authorization code with PKCE, dynamic client
registration, refresh tokens that work once. A connection is its own thing: its tokens open /mcp and nothing else, never the
web app or its API, and each person sees and ends their own under Settings.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from urllib.parse import urlencode, urlparse

from .auth import _digest, may

READ, WRITE, AI = "levi:read", "levi:write", "levi:ai"
SCOPES = [READ, WRITE, AI]
ACCESS, UNUSED, CODE = 3600, 30 * 86400, 300  # seconds: one access token, a connection nobody uses, a code on its way
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
MOST = 50  # connections a person can have


class OAuthError(ValueError):
    def __init__(self, code: str, text: str):
        super().__init__(text)
        self.code = code


def _place(uri: str):
    """What has to match. A program on the person's computer picks a free port each time, so there the port does not count."""
    u = urlparse(uri)
    here = u.scheme == "http" and u.hostname in LOOPBACK
    return ("here", "", u.path, u.query) if here else (u.scheme, u.netloc.lower(), u.path, u.query)


def _good_uri(uri) -> bool:
    if not isinstance(uri, str) or len(uri) > 300 or not uri.isascii() or not uri.isprintable() or any(c in uri for c in ' \\#<>"'):
        return False
    try:
        u = urlparse(uri)
        u.port  # raises for nonsense
    except ValueError:
        return False
    return bool(u.hostname) and "@" not in u.netloc and (u.scheme == "https" or (u.scheme == "http" and u.hostname in LOOPBACK))


def _name(v) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(v or "")).split())[:60] or "An assistant"


def register(b: dict) -> dict:
    """Anyone may register, so an id proves nothing and nothing is stored: the id is the registration itself, checked again at
    every use. What protects people is the consent screen, which shows where the answer goes."""
    uris = b.get("redirect_uris")
    if not isinstance(uris, list) or not 0 < len(uris) <= 5 or not all(_good_uri(u) for u in uris):
        raise OAuthError("invalid_redirect_uri", "redirect_uris must be https addresses, or http on this computer")
    if b.get("token_endpoint_auth_method") not in (None, "none", "client_secret_basic", "client_secret_post"):
        raise OAuthError("invalid_client_metadata", "clients here are public: token_endpoint_auth_method is none")
    name = _name(b.get("client_name"))
    cid = base64.urlsafe_b64encode(json.dumps({"n": name, "r": uris}, separators=(",", ":")).encode()).decode().rstrip("=")
    return {"client_id": cid, "client_id_issued_at": int(time.time()), "client_name": name, "redirect_uris": uris, "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"], "scope": " ".join(SCOPES)}


def client(cid) -> dict:
    try:
        c = json.loads(base64.urlsafe_b64decode(str(cid) + "=" * (-len(str(cid)) % 4)))
        if len(str(cid)) > 4000 or not isinstance(c, dict) or not isinstance(c["r"], list) or not c["r"] or not all(_good_uri(u) for u in c["r"]):
            raise ValueError
        return {"id": str(cid), "name": _name(c["n"]), "uris": c["r"]}
    except (ValueError, KeyError, TypeError, RecursionError):
        raise OAuthError("invalid_client", "this assistant is not registered. Remove the connection there and add it again") from None


class OAuth:
    def __init__(self, db, auth):
        self.db, self.auth = db, auth
        self._codes: dict[str, dict] = {}  # in memory: they live five minutes, and a restart only means trying again
        self._lock = threading.Lock()

    # ------------------------------------------------------------ what an assistant reads first
    @staticmethod
    def resource(base: str) -> dict:
        return {"resource": f"{base}/mcp", "authorization_servers": [base], "scopes_supported": SCOPES, "bearer_methods_supported": ["header"], "resource_name": "Levi"}

    @staticmethod
    def server(base: str) -> dict:
        return {"issuer": base, "authorization_endpoint": f"{base}/oauth/authorize", "token_endpoint": f"{base}/oauth/token",
                "registration_endpoint": f"{base}/oauth/register", "revocation_endpoint": f"{base}/oauth/revoke", "scopes_supported": SCOPES,
                "response_types_supported": ["code"], "grant_types_supported": ["authorization_code", "refresh_token"], "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"], "revocation_endpoint_auth_methods_supported": ["none"], "authorization_response_iss_parameter_supported": True}

    # ------------------------------------------------------------ the person decides
    def _asked(self, q: dict, base: str) -> tuple[dict, str, str]:
        """(client, where the answer goes, what is wrong). Raises when the answer must not be sent anywhere."""
        c = client(q.get("client_id"))
        back = q.get("redirect_uri") or (c["uris"][0] if len(c["uris"]) == 1 else "")
        if not _good_uri(back) or _place(back) not in [_place(u) for u in c["uris"]]:
            raise OAuthError("invalid_request", "this request wants the answer sent to an address the assistant did not register. Do not go on")
        bad = ""
        if q.get("response_type") != "code":
            bad = "unsupported_response_type"
        elif q.get("code_challenge_method") != "S256" or not 43 <= len(str(q.get("code_challenge") or "")) <= 128:
            bad = "invalid_request"
        elif str(q.get("resource") or f"{base}/mcp").rstrip("/") not in (f"{base}/mcp", base):
            bad = "invalid_target"
        return c, back, bad

    @staticmethod
    def _wanted(q) -> list[str]:
        named = [s for s in str(q.get("scope") or "").split() if s in SCOPES]
        return [s for s in SCOPES if s in named or s == READ] if named else SCOPES

    def ask(self, q: dict, base: str, user: dict) -> dict:
        c, back, bad = self._asked(q, base)
        want, u = self._wanted(q), urlparse(back)
        return {"client": c["name"], "to": u.hostname, "here": u.hostname in LOOPBACK, "bad": bad,
                "write": WRITE in want and may(user, "analyst"), "ai": AI in want and may(user, "analyst")}

    def answer(self, b: dict, base: str, user: dict) -> tuple[str, str, list[str]]:
        """(where the browser goes next, the assistant's name, what it was allowed: nothing if it was not let in)"""
        c, back, bad = self._asked(b, base)
        can: list[str] = []
        out = {"iss": base} | ({"state": str(b["state"])[:2000]} if b.get("state") else {})
        if bad or b.get("allow") is not True:
            out["error"] = bad or "access_denied"
        else:
            can = [s for s in self._wanted(b) if s == READ or (may(user, "analyst") and b.get({WRITE: "write", AI: "ai"}[s]) is True)]
            code, now = secrets.token_urlsafe(32), time.time()
            with self._lock:
                self._codes = {k: v for k, v in self._codes.items() if v["until"] > now}
                self._codes[_digest(code)] = {"client": c, "back": back, "challenge": b["code_challenge"], "user": user["id"], "scope": " ".join(can), "until": now + CODE, "grant": None}
            out["code"] = code
        return back + ("&" if urlparse(back).query else "?") + urlencode(out), c["name"], can

    # ------------------------------------------------------------ tokens
    def token(self, f: dict, base: str) -> dict:
        if str(f.get("resource") or f"{base}/mcp").rstrip("/") not in (f"{base}/mcp", base):
            raise OAuthError("invalid_target", "tokens from here only work for this Levi")
        if f.get("grant_type") == "authorization_code":
            return self._first(f)
        if f.get("grant_type") == "refresh_token":
            return self._again(f)
        raise OAuthError("unsupported_grant_type", "use authorization_code or refresh_token")

    def _first(self, f: dict) -> dict:
        now = time.time()
        with self._lock:
            c = self._codes.get(_digest(str(f.get("code") or "")))
            if c and c["grant"]:  # used twice: someone else has seen it, so nobody keeps what it gave
                self.db.write("DELETE FROM connections WHERE id=?", c["grant"])
            proof = base64.urlsafe_b64encode(hashlib.sha256(str(f.get("code_verifier") or "").encode()).digest()).decode().rstrip("=")
            if not c or c["grant"] or c["until"] < now or c["client"]["id"] != f.get("client_id") or c["back"] != (f.get("redirect_uri") or c["back"]) \
                    or not hmac.compare_digest(proof, c["challenge"].rstrip("=").encode("ascii", "replace").decode()):
                raise OAuthError("invalid_grant", "that code is wrong, used or too old")
            if not self.db.one("SELECT 1 x FROM users WHERE id=? AND disabled=0", c["user"]):
                raise OAuthError("invalid_grant", "that account is turned off")
            c["grant"] = self.db.write("INSERT INTO connections (user_id,client,name,scope,created,used) VALUES (?,?,?,?,?,?)",
                                       c["user"], _digest(c["client"]["id"]), c["client"]["name"], c["scope"], now, now).lastrowid
            self.db.write("DELETE FROM connections WHERE user_id=? AND id NOT IN (SELECT id FROM connections WHERE user_id=? ORDER BY used DESC, id DESC LIMIT ?)", c["user"], c["user"], MOST)
            return self._issue(c["grant"], c["scope"])

    def _again(self, f: dict) -> dict:
        h = _digest(str(f.get("refresh_token") or ""))
        with self._lock:
            g = self.db.one("SELECT c.* FROM connections c JOIN users u ON u.id=c.user_id WHERE (c.refresh=? OR c.spent=?) AND u.disabled=0", h, h)
            if g and g["spent"] == h:  # each works once. A second use means a copy is about: end it for both
                self.db.write("DELETE FROM connections WHERE id=?", g["id"])
                g = None
            if not g or g["client"] != _digest(str(f.get("client_id") or "")) or time.time() - g["used"] > UNUSED:
                raise OAuthError("invalid_grant", "that connection has ended. Connect again")
            return self._issue(g["id"], g["scope"], h)

    def _issue(self, gid: int, scope: str, spent: str | None = None) -> dict:
        access, refresh, now = "levi_mcp_" + secrets.token_urlsafe(32), "levi_ref_" + secrets.token_urlsafe(32), time.time()
        self.db.write("UPDATE connections SET access=?, until=?, refresh=?, spent=?, used=? WHERE id=?", _digest(access), now + ACCESS, _digest(refresh), spent, now, gid)
        return {"access_token": access, "token_type": "Bearer", "expires_in": ACCESS, "refresh_token": refresh, "scope": scope}

    def revoke(self, f: dict) -> None:
        h = _digest(str(f.get("token") or ""))
        self.db.write("DELETE FROM connections WHERE access=? OR refresh=?", h, h)

    def user(self, token: str) -> dict | None:
        """Who this access token speaks for, and what they allowed."""
        g = self.db.one("SELECT u.*, c.id cid, c.name app, c.scope, c.used seen FROM connections c JOIN users u ON u.id=c.user_id "
                        "WHERE c.access=? AND c.until>? AND u.disabled=0", _digest(token), time.time())
        if not g:
            return None
        if time.time() - g["seen"] > 60:
            self.db.write("UPDATE connections SET used=? WHERE id=?", time.time(), g["cid"])
        return self.auth._public(g) | {"token": True, "app": g["app"], "scopes": g["scope"].split()}
