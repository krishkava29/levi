"""Single sign-on with OpenID Connect (Google Workspace, Microsoft Entra, Okta, ...): authorization code flow with PKCE.

Set LEVI_OIDC_ISSUER, LEVI_OIDC_CLIENT_ID and LEVI_OIDC_CLIENT_SECRET. It signs in people who already have an account
here; it never creates one. The ID token comes straight from the provider over https, which is what vouches for it.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.request
from urllib.parse import quote_plus, urlencode, urlparse


class Refused(Exception):
    """Goes to the log. The visitor only learns that it did not work."""


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


class Sso:
    def __init__(self, public_url: str | None):
        env = os.environ.get
        self.issuer, self.client, self.secret = (env(f"LEVI_OIDC_{k}") or "" for k in ("ISSUER", "CLIENT_ID", "CLIENT_SECRET"))
        self.on = bool(public_url and self.issuer and self.client and self.secret)
        self.only = self.on and env("LEVI_PASSWORD_LOGIN", "").lower() in ("off", "0", "no")
        self.back = f"{public_url}/sso/callback"
        self._conf: dict | None = None
        if self.on:
            u = urlparse(self.issuer)
            if u.scheme != "https" and u.hostname not in ("localhost", "127.0.0.1"):
                raise ValueError("LEVI_OIDC_ISSUER has to start with https://")
            if u.path.strip("/").split("/")[0] in ("common", "organizations", "consumers"):  # anyone's tenant could claim any email there
                raise ValueError("use your own tenant's Microsoft address in LEVI_OIDC_ISSUER, not the shared one")

    def _fetch(self, url: str, data: dict | None = None, auth: str = "") -> dict:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, urlencode(data).encode() if data else None, {"Accept": "application/json"} | ({"Authorization": auth} if auth else {})), timeout=15) as r:
                return json.loads(r.read(1_000_000))
        except (OSError, ValueError) as e:
            raise Refused(f"{urlparse(url).netloc}: {e}") from None

    def conf(self) -> dict:
        if not self._conf:
            c = self._fetch(self.issuer.rstrip("/") + "/.well-known/openid-configuration")
            if str(c.get("issuer", "")).rstrip("/") != self.issuer.rstrip("/"):
                raise Refused(f"the provider calls itself {c.get('issuer')}, not {self.issuer}")
            self._conf = c
        return self._conf

    def start(self) -> tuple[str, str]:
        """(where to send the browser, what to remember in a short-lived cookie)"""
        state, nonce, proof = (secrets.token_urlsafe(32) for _ in range(3))
        q = {"response_type": "code", "client_id": self.client, "redirect_uri": self.back, "scope": "openid email", "state": state, "nonce": nonce,
             "code_challenge": _b64(hashlib.sha256(proof.encode()).digest()), "code_challenge_method": "S256"}
        where = self.conf()["authorization_endpoint"]
        return where + ("&" if "?" in where else "?") + urlencode(q), f"{state}.{nonce}.{proof}"

    def finish(self, q: dict, remembered: str) -> str:
        """The verified email address, or Refused."""
        parts = remembered.split(".")
        if len(parts) != 3 or not hmac.compare_digest(q.get("state", "").encode(), parts[0].encode()):
            raise Refused("the answer does not belong to a sign-in started in this browser")
        if "code" not in q:
            raise Refused(f"the provider said: {q.get('error', 'nothing')[:80]}")
        ask, auth = {"grant_type": "authorization_code", "code": q["code"], "redirect_uri": self.back, "code_verifier": parts[2]}, ""
        if "client_secret_post" in self.conf().get("token_endpoint_auth_methods_supported", ["client_secret_post"]):
            ask |= {"client_id": self.client, "client_secret": self.secret}
        else:
            auth = "Basic " + base64.b64encode(f"{quote_plus(self.client)}:{quote_plus(self.secret)}".encode()).decode()
        t = self._fetch(self.conf()["token_endpoint"], ask, auth)
        try:
            body = t["id_token"].split(".")[1]
            c = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            if "email" not in c and t.get("access_token") and self.conf().get("userinfo_endpoint"):  # some providers give it only there
                more = self._fetch(self.conf()["userinfo_endpoint"], auth="Bearer " + t["access_token"])
                if c.get("sub") and more.get("sub") == c["sub"]:
                    c |= {k: more[k] for k in ("email", "email_verified") if k in more}
            aud = c["aud"] if isinstance(c["aud"], list) else [c["aud"]]
            good = {"issuer": c["iss"].rstrip("/") == self.conf()["issuer"].rstrip("/"), "audience": self.client in aud and c.get("azp", self.client) == self.client,
                    "time": float(c["exp"]) > time.time() - 60, "nonce": c.get("nonce") == parts[1], "email": bool(c.get("email")) and c.get("email_verified", True) in (True, "true")}
        except (KeyError, IndexError, TypeError, ValueError, AttributeError) as e:
            raise Refused(f"unreadable ID token: {e!r}") from None
        if not all(good.values()):
            raise Refused("ID token refused: " + ", ".join(k for k, v in good.items() if not v))
        return str(c["email"]).strip().lower()
