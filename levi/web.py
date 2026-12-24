"""`levi serve`: the deal team's dashboard, on this computer only.

There is no login, so the server binds to 127.0.0.1 and refuses anything else: requests with a foreign Host
header (DNS rebinding) and writes that come from another website (CSRF).
"""
from __future__ import annotations

import json
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import analysis as A
from . import digest as D
from . import fill
from . import outreach as O
from .db import STATUSES
from .intel import AVOID, KINDS
from .report import leaderboard_rows

PAGE = Path(__file__).with_name("dashboard.html")
NOTE_KINDS = ["note", "call", "email", "meeting"]


class Api:
    """Plain functions behind the pages, testable without a socket."""

    def __init__(self, levi):
        self.levi = levi

    def board(self, q):
        rows = leaderboard_rows(self.levi, q.get("thesis") or None, limit=2000)
        warn = {}
        for e in self.levi.db.events(since=time.time() - 180 * 86400):
            if e["kind"] in AVOID:
                warn.setdefault(e["company_id"], KINDS[e["kind"]][0])
        keep = ("id", "name", "location", "category", "thesis", "levi_alpha", "levi_score", "coverage", "rev_low", "rev_high",
                "rev_confidence", "reasons", "status", "in_crm")
        return {"rows": [{k: r[k] for k in keep} | {"warning": warn.get(r["id"])} for r in rows], "statuses": STATUSES,
                "theses": sorted({r["thesis"] for r in self.levi.db.companies() if r["thesis"]})}

    def company(self, q):
        cid = self._cid(q)
        d = self.levi.dossier(cid)
        prof = d.pop("profile")
        enr = prof.get("enrichment") or {}
        ck = d.pop("checked") or {"added": {}, "held": {}}
        d["checked"] = {k: [{"text": fill.shown(i["field"], i["value"])} | {x: i.get(x) for x in ("quote", "url", "as_of", "why")}
                            for i in ck[k].values()] for k in ("added", "held")}
        return d | {"id": cid, "explain": A.explain(self.levi, cid), "history": self.levi.db.score_history(cid),
                    "similar": A.similar(self.levi, cid, 5), "hooks": O.hooks(self.levi, cid),
                    "touches": self.levi.db.touches(cid), "kinds": {k: v[0] for k, v in KINDS.items()},
                    "about": {k: prof.get(k) for k in ("pe_angle", "red_flags", "buzz", "growth_evidence")},
                    "sources": enr.get("sources") or prof.get("sources") or prof.get("evidence") or []}

    def digest(self, q):
        days = min(365, max(1, int(q.get("days") or 7)))
        return D.build(self.levi, q.get("thesis") or None, days) | {"kinds": KINDS}

    def status(self, b):
        if b.get("state") not in STATUSES:
            raise ValueError("unknown status")
        self.levi.db.set_status(self._cid(b), b["state"])
        return {"ok": True}

    def note(self, b):
        text, due = str(b.get("text") or "").strip(), None
        if not text or b.get("kind") not in NOTE_KINDS:
            raise ValueError("a note needs some text")
        if b.get("follow_up"):
            due = parse_day(b["follow_up"])
        self.levi.db.add_touch(self._cid(b), b["kind"], text[:5000], due)
        return {"ok": True}

    def _cid(self, q) -> int:
        row = self.levi.db.company(int(q.get("id") or 0))
        if not row:
            raise ValueError("unknown company")
        return row["id"]


def parse_day(s: str) -> float:
    try:
        return time.mktime(time.strptime(str(s), "%Y-%m-%d"))
    except ValueError:
        raise ValueError(f"dates look like 2026-01-31, not {s!r}") from None


def make_server(levi, port: int = 8765) -> ThreadingHTTPServer:
    api = Api(levi)
    gets = {"/api/board": api.board, "/api/company": api.company, "/api/digest": api.digest}
    posts = {"/api/status": api.status, "/api/note": api.note}

    class Handler(BaseHTTPRequestHandler):
        def _local(self) -> bool:
            ok = {f"{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")}
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in ok and (origin is None or origin in {f"http://{h}" for h in ok})

        def _send(self, code: int, body: bytes, ctype: str, csp: str = "default-src 'none'"):
            self.send_response(code)
            for k, v in (("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                         ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                         ("Content-Security-Policy", csp + "; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj):
            self._send(code, json.dumps(obj, default=str).encode(), "application/json")

        def _run(self, fn, arg):
            try:
                self._json(200, fn(arg))
            except (ValueError, TypeError) as e:
                self._json(400, {"error": str(e)})
            except Exception as e:  # keep serving; the page shows the reason
                self._json(500, {"error": f"{type(e).__name__}: {e}"})

        def do_GET(self):
            u = urlparse(self.path)
            if not self._local():
                return self._json(403, {"error": "this dashboard only answers this computer"})
            if u.path == "/":
                nonce = secrets.token_urlsafe(16)
                html = PAGE.read_text(encoding="utf-8").replace("__NONCE__", nonce)
                return self._send(200, html.encode(), "text/html; charset=utf-8",
                                  f"default-src 'none'; connect-src 'self'; img-src data:; style-src 'unsafe-inline'; script-src 'nonce-{nonce}'")
            if u.path in gets:
                return self._run(gets[u.path], {k: v[0] for k, v in parse_qs(u.query).items()})
            self._json(404, {"error": "not found"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if not self._local() or (self.headers.get("Content-Type") or "").split(";")[0] != "application/json":
                return self._json(403, {"error": "refused"})
            if self.path not in posts or n > 100_000:
                return self._json(404, {"error": "not found"})
            try:
                body = json.loads(self.rfile.read(n))
            except json.JSONDecodeError:
                return self._json(400, {"error": "bad JSON"})
            self._run(posts[self.path], body if isinstance(body, dict) else {})

        def log_message(self, *a):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
