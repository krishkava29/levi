"""`levi serve`: the web app.

On your own computer: no accounts needed, and it answers only this computer (127.0.0.1).
For a team: accounts are always required, and a proxy such as Caddy provides https in front (see docs/DEPLOY.md).
Every request is checked for the right Host (DNS rebinding), and every write for its Origin (CSRF).
"""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
import traceback
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from . import __version__, fill, jobs, lists, search
from . import analysis as A
from . import digest as D
from . import outreach as O
from . import owner as OW
from . import brief, crm, directory, geo, hubspot, mail, markets, mcp, plans, reader, register, results, sites, taste
from .auth import ROLES, Auth, AuthError, may
from .db import STATUSES, slugify
from .intel import KINDS
from .oauth import AI, WRITE, OAuth, OAuthError, register as register_client
from .pipeline import list_theses
from .sso import Refused, Sso
from .report import CRM_FORMATS, dossier_md, leaderboard_rows, to_crm_csv, to_csv

STATIC = Path(__file__).with_name("static")
FILES = {"/": ("index.html", "text/html"), "/oauth/authorize": ("index.html", "text/html"), "/app.css": ("app.css", "text/css"), "/app.js": ("app.js", "text/javascript"),
         "/icon.svg": ("icon.svg", "image/svg+xml"), "/states.json": ("states.json", "application/json")}
NOTE_KINDS = ["note", "call", "email", "meeting"]
YOU = {"id": None, "name": "You", "email": "", "role": "admin", "must_change": False, "must_2fa": False, "local": True}
PAGE_SIZE = 100
MOST_CALLS = 500
CSP = ("default-src 'none'; connect-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


class File:
    def __init__(self, name: str, ctype: str, text: str):
        self.name, self.ctype, self.body = name, ctype, text.encode()


class Printed(File):
    """A page to read and print in a tab of its own. It brings its own rules: its one style sheet, and nothing else."""


class Api:
    """Plain functions (what was asked, who asks), testable without a socket. Raise ValueError to say no."""

    def __init__(self, levi, shared: bool = False):
        self.levi, self.db = levi, levi.db
        self.auth, self.jobs, self.shared = Auth(levi.db), jobs.Jobs(levi), shared
        self.oauth = OAuth(levi.db, self.auth)
        self.mcp = os.environ.get("LEVI_MCP", "").lower() not in ("off", "0", "no")
        g, p = "GET", "POST"
        self.routes = {  # (method, path): (function, least role)
            (g, "/api/board"): (self.board, "viewer"), (g, "/api/company"): (self.company, "viewer"),
            (g, "/api/digest"): (self.digest, "viewer"), (g, "/api/export"): (self.export, "viewer"),
            (g, "/api/report"): (self.report, "viewer"), (g, "/api/people"): (self.people, "viewer"),
            (g, "/api/brief"): (self.brief, "viewer"), (g, "/api/brief/pack"): (self.brief_pack, "viewer"),
            (p, "/api/status"): (self.status, "analyst"), (p, "/api/note"): (self.note, "analyst"),
            (p, "/api/bulk"): (self.bulk, "analyst"), (p, "/api/company/add"): (self.add, "analyst"),
            (p, "/api/company/edit"): (self.edit, "analyst"), (p, "/api/company/not-sold"): (self.not_sold, "analyst"),
            (p, "/api/company/delete"): (self.delete, "admin"), (p, "/api/import"): (self.import_csv, "analyst"),
            (g, "/api/views"): (self.views, "viewer"), (p, "/api/views/save"): (self.save_view, "viewer"),
            (p, "/api/views/seen"): (self.see_view, "viewer"), (p, "/api/views/delete"): (self.delete_view, "viewer"),
            (g, "/api/jobs"): (self.list_jobs, "viewer"), (g, "/api/job"): (self.job, "viewer"),
            (p, "/api/jobs/add"): (self.add_job, "analyst"), (p, "/api/jobs/stop"): (self.stop_job, "analyst"),
            (p, "/api/schedules/add"): (self.add_schedule, "admin"), (p, "/api/schedules/delete"): (self.delete_schedule, "admin"),
            (g, "/api/users"): (self.users, "admin"), (p, "/api/users/add"): (self.add_user, "admin"),
            (p, "/api/users/update"): (self.update_user, "admin"), (p, "/api/users/reset"): (self.reset_user, "admin"),
            (g, "/api/tokens"): (self.tokens, "viewer"), (p, "/api/tokens/add"): (self.add_token, "viewer"),
            (p, "/api/tokens/delete"): (self.delete_token, "viewer"), (g, "/api/directory"): (self.directory, "viewer"),
            (g, "/api/directory/industries"): (self.industries, "viewer"), (p, "/api/directory/add"): (self.directory_add, "analyst"),
            (g, "/api/markets"): (self.markets, "viewer"),
            (g, "/api/calls"): (self.calls, "viewer"), (g, "/api/calls/export"): (self.calls_export, "viewer"), (g, "/api/taste"): (self.taste, "viewer"), (p, "/api/taste"): (self.set_taste, "analyst"),
            (p, "/api/calls/result"): (self.call_result, "analyst"), (p, "/api/calls/import"): (self.call_import, "analyst"),
            (g, "/api/near"): (self.near, "viewer"), (p, "/api/company/mark"): (self.mark, "analyst"),
            (g, "/api/outreach"): (self.outreach, "viewer"), (g, "/api/outreach/fill"): (self.fill_draft, "viewer"),
            (p, "/api/outreach/save"): (self.save_draft, "analyst"), (p, "/api/outreach/sent"): (self.mark_sent, "analyst"),
            (p, "/api/outreach/answered"): (self.mark_answered, "analyst"), (p, "/api/outreach/discard"): (self.discard, "analyst"),
            (p, "/api/outreach/template"): (self.set_template, "analyst"),
            (p, "/api/weekly"): (self.set_weekly, "viewer"), (p, "/api/weekly/now"): (self.weekly_now, "viewer"),
            (g, "/api/oauth/ask"): (self.ask_connect, "viewer"), (p, "/api/oauth/answer"): (self.answer_connect, "viewer"),
            (g, "/api/connections"): (self.connections, "viewer"), (p, "/api/connections/delete"): (self.delete_connection, "viewer"),
            (p, "/api/2fa/off"): (self.off_2fa, "viewer"), (g, "/api/audit"): (self.audit, "admin"),
        }

    # ------------------------------------------------ companies
    def board(self, q, user):
        f, page = search.clean(q), max(1, int(q.get("page") or 1))
        everything = search.rows(self.levi)
        hits = search.find(self.levi, f, everything)
        return {"rows": hits[(page - 1) * PAGE_SIZE:page * PAGE_SIZE], "total": len(hits), "page": page, "page_size": PAGE_SIZE,
                "tracked": len(everything), "facets": search.facets(everything), "filters": f}

    def company(self, q, user):
        cid = self._cid(q)
        d = self.levi.dossier(cid)
        prof = d.pop("profile")
        enr = prof.get("enrichment") or {}
        ck = d.pop("checked") or {"added": {}, "held": {}}
        d["checked"] = {k: [{"text": fill.shown(i["field"], i["value"])} | {x: i.get(x) for x in ("quote", "url", "as_of", "why", "by")}
                            for i in ck[k].values()] for k in ("added", "held")}
        row = self.db.company(cid)
        sale = d.pop("owner_check")
        return d | {"id": cid, "explain": A.explain(self.levi, cid), "history": self.db.score_history(cid),
                    "similar": self.db.remember(f"similar {cid}", lambda: A.similar(self.levi, cid, 5)), "hooks": O.hooks(self.levi, cid),
                    "touches": self.db.touches(cid), "kinds": {k: v[0] for k, v in KINDS.items()},
                    "tags": [r["tag"] for r in self.db.all("SELECT tag FROM tags WHERE company_id=? ORDER BY tag", cid)],
                    "assignee": row["assignee"], "owned": bool(row["owned"]), "no_contact": bool(row["no_contact"]),
                    "site": self.db.latest_signals(cid).get("_site"), "fit": next(({"fit": r["fit"], "why": r["fit_why"]} for r in search.rows(self.levi) if r["id"] == cid and r["fit"] is not None), None),
                    "messages": self.db.all("SELECT id,kind,subject,state,answer,who,created,sent,answered FROM messages WHERE company_id=? ORDER BY id DESC", cid),
                    "sale": sale and {"verdict": sale["verdict"], "label": OW.LABEL[sale["verdict"]], "evidence": sale["evidence"],
                                      "claim": sale.get("claim"), "checked": sale["checked"], "ts": sale["ts"]},
                    "about": {k: prof.get(k) for k in ("pe_angle", "red_flags", "buzz", "growth_evidence")},
                    "register": prof.get("register"), "directory": prof.get("directory"), "plan": prof.get("plan"), "look": reader.look(prof, self.db.latest_signals(cid).get("_site")), "site_proof": prof.get("site_proof"), "sources": enr.get("sources") or prof.get("sources") or prof.get("evidence") or []}

    def directory(self, q, user):
        """The market you describe, from the directory on this server. {"loaded": null} when there is none yet."""
        home, about = self.levi.s.home, directory.about(self.levi.s.home)
        if not about:
            return {"loaded": None}
        f = directory.clean(q)
        r = directory.search(home, f, q.get("sort") or "revenue", min(1000, max(1, int(q.get("page") or 1))))
        ours = {c["slug"]: c for c in self.db.all("SELECT slug, id, state FROM companies")}
        for x in r["rows"]:
            c = ours.get(slugify(f"{x['name']} ({x['city']}, {x['state']})")) or ours.get(slugify(x["name"])) or ours.get(slugify(x["name"].replace("&", "and")))
            x["tracked"] = c["id"] if c and c["state"] in (None, x["state"]) else None
        plans.add_to(home, r["rows"])
        names = [directory.industry(c) for c in f.get("naics", [])]
        return r | {"plans": plans.about(home)} | directory.sizes(home, f) | {"loaded": about, "industries": [{"code": c, "title": n["title"]} for c, n in zip(f.get("naics", []), names) if n]}

    def markets(self, q, user):
        """One industry across the states, or one state across industries. {"loaded": null} when there is no directory yet."""
        if not directory.about(self.levi.s.home):
            return {"loaded": None}
        r = markets.compare(self.levi.s.home, q.get("compare") or "state", q, q.get("sort") or "companies", bool(q.get("reverse")))
        return r | {"enough": markets.ENOUGH, "industries": [{"code": c, "title": n["title"]} for c in r["filters"].get("naics", []) if (n := directory.industry(c))]}

    def industries(self, q, user):
        return {"industries": directory.industries(q.get("q") or ""), "meant": directory.understand(q.get("q") or "")}

    def directory_add(self, b, user):
        ids, thesis = b.get("ids"), jobs.plain_text(b.get("thesis") or "")
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise ValueError("choose some companies")
        if not thesis:
            raise ValueError("give the search a name, such as the thesis it belongs to")
        r = directory.add(self.levi, ids, thesis)
        self.db.log_action(user, "added companies from the directory", thesis, f"{len(r['added'])} added")
        return {"added": len(r["added"]), "tracked": len(r["tracked"]), "ids": r["added"], "thesis": r["thesis"]}

    def digest(self, q, user):
        days = min(365, max(1, int(q.get("days") or 7)))
        thesis = q.get("thesis") or None
        return self.db.remember(f"digest {days} {thesis}", lambda: D.build(self.levi, thesis, days)) | {"kinds": KINDS}

    def report(self, q, user):
        cid = self._cid(q)
        return File(f"{slugify(self.db.company(cid)['name'])}.md", "text/markdown", dossier_md(self.levi.dossier(cid)))

    def _notes(self, user) -> bool:
        return may(user, self.routes["GET", "/api/company"][1])  # on paper only for those who may read them in the app

    def brief(self, q, user):
        return Printed("brief.html", "text/html", brief.one(self.levi, self._cid(q), self._notes(user)))

    def brief_pack(self, q, user):
        text, n = brief.pack(self.levi, int(q.get("calls") or 10), q.get("thesis") or None, self._notes(user), search.rows(self.levi))
        self.db.log_action(user, "printed a call pack", q.get("thesis") or "", f"{n} companies")
        return Printed("call-pack.html", "text/html", text)

    def export(self, q, user):
        fmt = q.get("format") or "levi"
        if fmt != "levi" and fmt not in CRM_FORMATS:
            raise ValueError("unknown format")
        order = [r["id"] for r in search.find(self.levi, search.clean(q))]
        full = {r["id"]: r for r in leaderboard_rows(self.levi, limit=1_000_000)}
        out = [full[i] for i in order if i in full]
        self.db.log_action(user, "exported companies", fmt, f"{len(out)} companies")
        return File(f"levi-{fmt}-{time.strftime('%Y-%m-%d')}.csv", "text/csv", to_csv(out) if fmt == "levi" else to_crm_csv(out, fmt))

    def status(self, b, user):
        return self.bulk({"ids": [self._cid(b)], "status": b.get("state"), "reasons": b.get("reasons"), "note": b.get("note")}, user)

    def bulk(self, b, user):
        ids = b.get("ids")
        if not isinstance(ids, list) or not 0 < len(ids) <= 5000:
            raise ValueError("choose some companies")
        rows = [self.db.company(self._cid({"id": i})) for i in ids]  # all of them must exist before any is changed
        names = rows[0]["name"] if len(rows) == 1 else f"{len(rows)} companies"
        if b.get("status") is not None:
            if b["status"] not in STATUSES:
                raise ValueError("unknown status")
            why = [x for x in b.get("reasons") or [] if x in taste.REASONS] if isinstance(b.get("reasons"), list) else []
            note = str(b.get("note") or "").strip()[:500]
            for r in rows:
                self.db.set_status(r["id"], b["status"], why, note, None if user.get("local") else user["name"])
                if note:
                    self.db.add_touch(r["id"], "note", f"{b['status'].capitalize()}: {note}", None, None if user.get("local") else user["name"])
            what = f"moved to {b['status']}"
        elif b.get("tag") or b.get("untag"):
            tag = " ".join(str(b.get("tag") or b.get("untag")).replace("|", " ").split())[:40]
            if not tag:
                raise ValueError("a tag needs a name")
            for r in rows:
                self.db.set_tag(r["id"], tag, bool(b.get("tag")))
            what = f"{'tagged' if b.get('tag') else 'removed tag'} {tag}"
        elif "assignee" in b:
            uid = int(b["assignee"]) if b["assignee"] else None
            person = self.db.one("SELECT name FROM users WHERE id=? AND disabled=0", uid) if uid else None
            if uid and not person:
                raise ValueError("unknown person")
            for r in rows:
                self.db.write("UPDATE companies SET assignee=? WHERE id=?", uid, r["id"])
            what = f"assigned to {person['name']}" if person else "unassigned"
        else:
            raise ValueError("nothing to change")
        self.db.log_action(user, what, names, ", ".join(r["name"] for r in rows) if len(rows) > 1 else "")
        return {"ok": True, "changed": len(rows)}

    # ------------------------------------------------ who to call, what we like, what is nearby
    def calls(self, q, user):
        everything = search.rows(self.levi)
        thesis, done = q.get("thesis") or None, q.get("called") == "1"
        todo, called = reader.call_list(self.levi, thesis, everything), results.called(self.levi, thesis, everything)
        hits = called if done else todo
        return {"to_call": len(todo), "called": len(called), "outcomes": results.OUTCOMES, "report": results.report(self.levi, thesis) if done else None,
                "rows": hits[:MOST_CALLS], "total": len(hits), "read": sum(r["site"] is not None for r in everything), "tracked": len(everything)}

    def calls_export(self, q, user):
        hits = reader.call_list(self.levi, q.get("thesis") or None)
        self.db.log_action(user, "exported the call list", q.get("thesis") or "", f"{len(hits)} companies")
        return File(f"levi-calls-{time.strftime('%Y-%m-%d')}.csv", "text/csv", reader.calls_csv(hits))

    def call_result(self, b, user):
        cid = self._cid(b)
        label = results.undo(self.levi, cid, self._by(user)) if b.get("undo") else results.record(self.levi, cid, str(b.get("outcome") or ""), b.get("note"), self._by(user))
        self.db.log_action(user, "took back a call result" if b.get("undo") else "logged a call result", self.db.company(cid)["name"], label)
        return {"ok": True}

    def call_import(self, b, user):
        r = results.import_sheet(self.levi, str(b.get("csv") or ""), self._by(user))
        self.db.log_action(user, "read call results from a spreadsheet", "", f"{len(r['added'])} recorded, {len(r['problems'])} to look at")
        return r

    def report_sale(self, b, user):
        cid = self._cid(b)
        r = OW.submit(self.levi, cid, b.get("sales") or [], user["name"])
        self.db.log_action(user, "looked for a past sale of", r["name"], OW.LABEL[r["verdict"]])
        return r

    def taste(self, q, user):
        return taste.summary(self.levi)

    def set_taste(self, b, user):
        self.db.set_pref("taste", bool(b.get("on")))
        self.db.log_action(user, "turned learning " + ("on" if b.get("on") else "off"))
        return {"ok": True}

    def near(self, q, user):
        out = {"platforms": self.db.all("SELECT id, name, city, state FROM companies WHERE owned=1 ORDER BY name COLLATE NOCASE")}
        if not q.get("id"):
            return out
        codes = [c for c in str(q.get("naics") or "").split("|") if re.fullmatch(r"\d{2,6}", c)][:5]
        return out | geo.near(self.levi, self._cid(q), float(q.get("miles") or 50), codes or None, q.get("bigger") == "1")

    def mark(self, b, user):
        """Companies we own, and companies that asked to be left alone."""
        cid = self._cid(b)
        what = {"owned": "we own this company", "no_contact": "do not contact"}
        if b.get("what") not in what:
            raise ValueError("unknown mark")
        self.db.write(f"UPDATE companies SET {b['what']}=? WHERE id=?", int(bool(b.get("on"))), cid)
        self.db.log_action(user, f"{'marked' if b.get('on') else 'unmarked'}: {what[b['what']]}", self.db.company(cid)["name"])
        return {"ok": True}

    # ------------------------------------------------ outreach: Levi drafts, a person sends
    def outreach(self, q, user):
        return O.board(self.levi)

    def fill_draft(self, q, user):
        if q.get("message"):
            return {"message": O.message(self.db, q["message"])}
        return O.fill(self.levi, self._cid(q), "" if user.get("local") else user["name"], "follow_up" if q.get("part") == "follow_up" else "body")

    def _by(self, user):
        return None if user.get("local") else user["name"]

    def save_draft(self, b, user):
        body = {k: b.get(k) for k in ("message", "kind", "subject", "body")}
        if not body["message"]:
            body["company"] = self._cid(b)
        return {"id": O.save_message(self.levi, body, self._by(user))}

    def _about(self, b) -> str:
        return self.db.company(O.message(self.db, b.get("message"))["company_id"])["name"]

    def mark_sent(self, b, user):
        name, days = self._about(b), b.get("follow_days")
        O.sent(self.levi, b["message"], 7 if days in (None, "") else int(days), self._by(user))
        self.db.log_action(user, "marked outreach as sent", name)
        return {"ok": True}

    def mark_answered(self, b, user):
        name = self._about(b)
        O.answered(self.levi, b["message"], b.get("answer"), str(b.get("note") or ""), self._by(user))
        self.db.log_action(user, "logged an answer", name, O.ANSWERS[b["answer"]][0])
        return {"ok": True}

    def discard(self, b, user):
        O.discard(self.levi, b.get("message"))
        return {"ok": True}

    def set_template(self, b, user):
        O.set_template(self.db, b)
        self.db.log_action(user, "changed the outreach template")
        return {"ok": True}

    # ------------------------------------------------ the weekly email
    def _weekly(self, user) -> dict:
        row = self.db.one("SELECT weekly FROM users WHERE id=?", user["id"]) if user["id"] else None
        to = user["email"] if user["id"] else self.db.pref("weekly_to") or ""
        when = self.db.one("SELECT next_run FROM schedules WHERE kind='email' ORDER BY next_run")
        return {"ready": mail.ready(), "on": bool(row["weekly"]) if row else bool(to), "to": to, "next": when and when["next_run"]}

    def set_weekly(self, b, user):
        on = bool(b.get("on"))
        if on and not mail.ready():
            raise ValueError("email is not set up on the server yet")
        if user["id"]:
            self.db.write("UPDATE users SET weekly=? WHERE id=?", int(on), user["id"])
        else:
            to = str(b.get("to") or "").strip()
            if on and not mail.ADDRESS.fullmatch(to):
                raise ValueError("that does not look like an email address")
            self.db.set_pref("weekly_to", to if on else None)
        if on and not self.db.one("SELECT 1 x FROM schedules WHERE kind='email'"):
            self.jobs.schedule("email", {}, "week", 0, 7, user)
        return self._weekly(user)

    def weekly_now(self, b, user):
        w = self._weekly(user)
        if not w["on"]:
            raise ValueError("turn the weekly email on first")
        last = self.db.pref("weekly_mailed") if not user["id"] else self.db.one("SELECT mailed FROM users WHERE id=?", user["id"])["mailed"]
        if time.time() - (last or 0) < 300:
            raise ValueError("one was sent less than five minutes ago")
        try:
            return {"sent": mail.one(self.levi, {"id": user["id"], "name": "there" if user.get("local") else user["name"], "email": w["to"]})}
        except RuntimeError as e:
            raise ValueError(str(e)) from None

    def note(self, b, user):
        text, due = str(b.get("text") or "").strip(), None
        if not text or b.get("kind") not in NOTE_KINDS:
            raise ValueError("a note needs some text")
        if b.get("follow_up"):
            due = parse_day(b["follow_up"])
        cid = self._cid(b)
        self.db.add_touch(cid, b["kind"], text[:5000], due, None if user.get("local") else user["name"])
        self.db.log_action(user, f"logged a {b['kind']}", self.db.company(cid)["name"])
        return {"ok": True}

    # ------------------------------------------------ research from someone's own assistant (mcp.py)
    def submit_facts(self, b, user):
        cid = self._cid(b)
        r = fill.submit(self.levi, cid, b["facts"], user["name"])
        if r["added"]:
            self.db.log_action(user, "added checked facts", self.db.company(cid)["name"], "; ".join(fill.shown(i["field"], i["value"]) for i in r["added"]))
        return r

    def suggest_website(self, b, user):
        cid = self._cid(b)
        said = sites.suggest(self.levi, cid, str(b["url"])[:500])
        self.db.log_action(user, "added the website of", self.db.company(cid)["name"], self.db.company(cid)["website"])
        return said

    def save_memo(self, b, user):
        def text(v, most):
            return str(v or "").strip()[:most]
        cid = self._cid(b)
        m = {k: text(b.get(k), n) for k, n in (("headline", 300), ("thesis", 4000), ("outreach_hook", 600))}
        m |= {k: [text(x, 600) for x in b.get(k) or [] if text(x, 600)][:12] for k in ("why_now", "value_creation", "key_risks", "diligence_questions")}
        if not m["headline"] or not m["thesis"] or not m["key_risks"]:
            raise ValueError("a memo needs a headline, a thesis and at least one risk")
        self.db.snap(cid, "_memo", None, raw=m | {"by": user["name"]}, source="assistant")
        self.db.log_action(user, "saved a memo on", self.db.company(cid)["name"])
        return {"ok": True}

    def _fields(self, b) -> dict:
        out = {k: " ".join(str(b[k] or "").split())[:200] or None for k in ("website", "city", "state", "category") if k in b}
        if out.get("website") and not re.fullmatch(r"(https?://)?[\w-]+(\.[\w-]+)+(:\d+)?(/\S*)?", out["website"], re.I):
            raise ValueError("that website address does not look right")
        if out.get("state") and len(out["state"]) == 2:
            out["state"] = out["state"].upper()
        if "thesis" in b:
            out["thesis"] = self._thesis(b["thesis"])
        return out

    def _thesis(self, text) -> str | None:
        text = jobs.plain_text(text or "")
        if not text:
            return None
        t = self.levi.thesis(text)
        self.db.save_thesis(t)
        return t["name"]

    def add(self, b, user):
        name = " ".join(str(b.get("name") or "").split())[:200]
        if not slugify(name):
            raise ValueError("a company needs a name")
        f = self._fields(b)
        old = self.db.company(name) if not name.isdigit() else None
        old = old or self.db._same_company(name, f.get("website"))
        if old:
            return {"id": old["id"], "already": True}
        cid = self.db.upsert_company({"name": name} | f)
        self.levi.score_company(cid)
        self.db.log_action(user, "added", name)
        return {"id": cid, "already": False}

    def edit(self, b, user):
        cid, f = self._cid(b), self._fields(b)
        for k, v in f.items():  # keys come from _fields, never from the request
            self.db.write(f"UPDATE companies SET {k}=?, updated=? WHERE id=?", v, time.time(), cid)
        self.levi.score_company(cid)
        self.db.log_action(user, "edited", self.db.company(cid)["name"], ", ".join(f"{k}: {v or 'cleared'}" for k, v in f.items()))
        return {"ok": True}

    def not_sold(self, b, user):
        cid, reason = self._cid(b), str(b.get("reason") or "").strip()[:500]
        if not reason:
            raise ValueError("say how you know, for whoever reads this next")
        OW.dismiss(self.levi, cid, reason)
        self.db.log_action(user, "marked as not sold", self.db.company(cid)["name"], reason)
        return {"ok": True}

    def delete(self, b, user):
        cid = self._cid(b)
        name = self.db.company(cid)["name"]
        self.db.delete_company(cid)
        self.db.log_action(user, "deleted", name)
        return {"ok": True}

    def import_csv(self, b, user):
        text, source = str(b.get("csv") or ""), " ".join(str(b.get("source") or "").split())[:80]
        if not text.strip() or not source:
            raise ValueError("choose a CSV file and say where the list comes from")
        with tempfile.TemporaryDirectory() as td:
            path = Path(td, "list.csv")
            path.write_text(text, encoding="utf-8")
            if b.get("crm"):
                r = lists.import_known(self.levi, str(path), source)
                out = {"rows": r["rows"], "columns": r["columns"], "matched": len(r["already_tracked"]), "added": 0}
            else:
                url = str(b.get("url") or "")
                r = lists.ingest(self.levi, str(path), source, url if re.match(r"https?://", url) else None, self._thesis(b.get("thesis")))
                out = {k: r[k] for k in ("rows", "columns", "matched", "added")}
        self.db.log_action(user, "imported a CRM list" if b.get("crm") else "imported a list", source, f"{out['rows']} rows, {out['added']} new")
        return out

    # ------------------------------------------------ saved views: new matches are the alert
    def views(self, q, user):
        everything, me, out = search.rows(self.levi), user["id"] or 0, []
        for v in self.db.all("SELECT * FROM views ORDER BY name COLLATE NOCASE"):
            f = json.loads(v["filters"])
            ids = [r["id"] for r in search.find(self.levi, f, everything)]
            seen = self.db.one("SELECT ids FROM view_seen WHERE view_id=? AND user_id=?", v["id"], me)
            if seen is None:  # first time this person sees it: only later arrivals are news
                self._seen(v["id"], me, ids)
            fresh = len(set(ids) - set(json.loads(seen["ids"]))) if seen else 0
            out.append({"id": v["id"], "name": v["name"], "filters": f, "who": v["who"], "mine": (v["user_id"] or 0) == me, "total": len(ids), "new": fresh})
        return {"views": out}

    def _seen(self, vid, uid, ids):
        self.db.write("INSERT OR REPLACE INTO view_seen VALUES (?,?,?)", vid, uid, json.dumps(ids))

    def save_view(self, b, user):
        name = " ".join(str(b.get("name") or "").split())[:60]
        if not name:
            raise ValueError("a view needs a name")
        f = search.clean(b.get("filters") or {})
        vid = self.db.write("INSERT INTO views (name,filters,user_id,who,created) VALUES (?,?,?,?,?)",
                            name, json.dumps(f), user["id"], user["name"], time.time()).lastrowid
        self._seen(vid, user["id"] or 0, [r["id"] for r in search.find(self.levi, f)])
        return {"id": vid}

    def _view(self, b):
        v = self.db.one("SELECT * FROM views WHERE id=?", int(b.get("id") or 0))
        if not v:
            raise ValueError("that view is gone")
        return v

    def see_view(self, b, user):
        v = self._view(b)
        me, ids = user["id"] or 0, [r["id"] for r in search.find(self.levi, json.loads(v["filters"]))]
        seen = self.db.one("SELECT ids FROM view_seen WHERE view_id=? AND user_id=?", v["id"], me)
        self._seen(v["id"], me, ids)
        return {"new": sorted(set(ids) - set(json.loads(seen["ids"]))) if seen else []}

    def delete_view(self, b, user):
        v = self._view(b)
        if v["user_id"] != user["id"] and not may(user, "admin"):
            raise ValueError("only the person who saved a view, or an admin, can delete it")
        self.db.write("DELETE FROM view_seen WHERE view_id=?", v["id"])
        self.db.write("DELETE FROM views WHERE id=?", v["id"])
        return {"ok": True}

    # ------------------------------------------------ jobs
    def list_jobs(self, q, user):
        return {"jobs": self.jobs.list(), "schedules": self.jobs.schedules(), "working": self.jobs.alive(),
                "kinds": {k: {"label": v[0], "ai": v[1]} for k, v in jobs.KINDS.items()}, "ai": self.levi.llm.backend != "none", "cap": self.jobs.cap}

    def job(self, q, user):
        return self.jobs.get(int(q.get("id") or 0))

    def add_job(self, b, user):
        kind = b.get("kind")
        if kind in jobs.KINDS and not may(user, jobs.KINDS[kind][2]):
            raise PermissionError
        jid = self.jobs.add(kind, b.get("params") or {}, user)
        j = self.jobs.get(jid)
        self.db.log_action(user, f"started: {j['label']}", j["about"])
        return {"id": jid}

    def stop_job(self, b, user):
        self.jobs.stop(int(b.get("id") or 0))
        self.db.log_action(user, "stopped a job", str(b["id"]))
        return {"ok": True}

    def add_schedule(self, b, user):
        sid = self.jobs.schedule(b.get("kind"), b.get("params") or {}, b.get("every"), b.get("weekday"), b.get("hour") or 0, user)
        self.db.log_action(user, "scheduled", jobs.KINDS[b["kind"]][0], f"every {b['every']}")
        return {"id": sid}

    def delete_schedule(self, b, user):
        self.db.write("DELETE FROM schedules WHERE id=?", int(b.get("id") or 0))
        self.db.log_action(user, "removed a schedule", str(b.get("id")))
        return {"ok": True}

    # ------------------------------------------------ people
    def me(self, user):
        return {"user": user, "roles": ROLES, "statuses": STATUSES, "theses": list_theses(), "ai": self.levi.llm.backend != "none",
                "version": __version__, "crm_formats": list(CRM_FORMATS), "accounts": self.auth.any_users(),
                "hubspot": hubspot.ready(), "crms": crm.ready(), "weekly": self._weekly(user), "search_key": bool(self.levi.s.serpapi_key), "pass_reasons": {k: v[0] for k, v in taste.REASONS.items()}, "sectors": list(register.SECTORS)}

    def _own(self, user):
        if user["id"] is None or user.get("token"):  # a stolen token must not be able to change how its owner signs in
            raise ValueError("sign in with an account first")

    def start_2fa(self, b, user):
        self._own(user)
        secret = self.auth.start_2fa()
        return {"secret": secret, "link": f"otpauth://totp/Levi:{quote(user['email'])}?secret={secret}&issuer=Levi"}

    def on_2fa(self, b, user):
        self._own(user)
        codes = self.auth.turn_on_2fa(user["id"], str(b.get("secret") or ""), str(b.get("code") or ""))
        self.db.log_action(user, "turned on two-factor sign-in")
        return {"codes": codes}

    def off_2fa(self, b, user):
        self._own(user)
        self.auth.turn_off_2fa(user["id"], str(b.get("password") or ""))
        self.db.log_action(user, "turned off two-factor sign-in")
        return {"ok": True}

    def people(self, q, user):
        return {"people": [{"id": u["id"], "name": u["name"]} for u in self.auth.users() if not u["disabled"]]}

    def users(self, q, user):
        return {"users": self.auth.users()}

    def add_user(self, b, user):
        pw = self.auth.add_user(str(b.get("email") or ""), str(b.get("name") or ""), b.get("role"))
        self.db.log_action(user, f"added a person as {b['role']}", b["email"])
        return {"password": pw}

    def update_user(self, b, user):
        uid = int(b.get("id") or 0)
        self.auth.update_user(uid, b.get("role"), b.get("disabled"))
        what = "changed role to " + b["role"] if b.get("role") else "turned off the account" if b.get("disabled") else "turned on the account"
        self.db.log_action(user, what, self.db.one("SELECT email FROM users WHERE id=?", uid)["email"])
        return {"ok": True}

    def reset_user(self, b, user):
        u = self.db.one("SELECT id, email FROM users WHERE id=?", int(b.get("id") or 0))
        if not u:
            raise ValueError("unknown person")
        pw = self.auth.reset_password(u["id"])
        self.db.log_action(user, "reset the password", u["email"])
        return {"password": pw}

    def tokens(self, q, user):
        return {"tokens": self.db.all("SELECT id,name,created,used FROM tokens WHERE user_id=? ORDER BY id DESC", user["id"])}

    def add_token(self, b, user):
        if user["id"] is None or user.get("token"):  # a stolen token must not be able to mint more
            raise ValueError("sign in with an account to create a token")
        token = self.auth.new_token(user["id"], str(b.get("name") or ""))
        self.db.log_action(user, "created an API token", str(b["name"]))
        return {"token": token}

    def delete_token(self, b, user):
        self.db.write("DELETE FROM tokens WHERE id=? AND user_id=?", int(b.get("id") or 0), user["id"])
        self.db.log_action(user, "deleted an API token", str(b.get("id")))
        return {"ok": True}

    # ------------------------------------------------ AI assistants
    def ask_connect(self, q, user):
        self._own(user)
        return self.oauth.ask(q, user["base"], user)

    def answer_connect(self, b, user):
        self._own(user)  # a token must not be able to let anyone in
        go, name, can = self.oauth.answer(b, user["base"], user)
        if can:
            self.db.log_action(user, "connected an assistant", name, "may look" + ", make changes" * (WRITE in can) + ", spend the AI budget" * (AI in can))
        return {"go": go}

    def connections(self, q, user):
        return {"on": self.mcp, "url": user["base"] + "/mcp", "connections": [
            {"id": r["id"], "name": r["name"], "write": WRITE in r["scope"].split(), "ai": AI in r["scope"].split(), "created": r["created"], "used": r["used"]}
            for r in self.db.all("SELECT * FROM connections WHERE user_id=? ORDER BY id DESC", user["id"])]}

    def delete_connection(self, b, user):
        r = self.db.one("SELECT id, name FROM connections WHERE id=? AND user_id=?", int(b.get("id") or 0), user["id"])
        if not r:
            raise ValueError("that connection has ended already")
        self.db.write("DELETE FROM connections WHERE id=?", r["id"])
        self.db.log_action(user, "disconnected an assistant", r["name"])
        return {"ok": True}

    def audit(self, q, user):
        before = int(q.get("before") or 0) or 2 ** 62
        return {"entries": self.db.all("SELECT id,ts,who,action,target,detail FROM audit WHERE id<? ORDER BY id DESC LIMIT 100", before)}

    def _cid(self, q) -> int:
        try:
            row = self.db.company(int(q.get("id") or 0))
        except (TypeError, ValueError, OverflowError):
            row = None
        if not row:
            raise ValueError("unknown company")
        return row["id"]


def parse_day(s: str) -> float:
    try:
        return time.mktime(time.strptime(str(s), "%Y-%m-%d"))
    except (ValueError, OverflowError):
        raise ValueError(f"dates look like 2026-01-31, not {str(s)[:40]!r}") from None


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64
    busy = threading.BoundedSemaphore(64)  # more at once than this wait their turn instead of using up the machine
    api: Api

    def process_request(self, request, address):
        self.busy.acquire()
        try:
            super().process_request(request, address)
        except BaseException:
            self.busy.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.busy.release()

    def handle_error(self, request, address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):  # a visitor hanging up is not an error
            super().handle_error(request, address)


def make_server(levi, port: int = 8765, host: str = "127.0.0.1", public_url: str | None = None) -> Server:
    """public_url turns on team mode: accounts always required, requests only accepted for that address."""
    pub = urlparse(public_url.strip().rstrip("/").lower()) if public_url else None
    if pub and (pub.scheme not in ("http", "https") or not pub.netloc or pub.path.strip("/")):
        raise ValueError("the public address looks like https://levi.example.com")
    if pub and pub.scheme != "https" and pub.hostname not in ("localhost", "127.0.0.1"):
        raise ValueError("passwords must not travel unprotected: the public address has to start with https://")
    if not pub and host not in ("127.0.0.1", "localhost"):
        raise ValueError("to serve other computers, give the address people will use: --public-url https://levi.example.com")
    if pub:
        levi.s.public_url = f"{pub.scheme}://{pub.netloc}"
    api = Api(levi, shared=bool(pub))
    sso = Sso(f"{pub.scheme}://{pub.netloc}" if pub else None)
    secure = bool(pub and pub.scheme == "https")
    cookie = "__Host-levi" if secure else "levi"

    class Handler(BaseHTTPRequestHandler):
        timeout = 30  # a client that stops talking gives its place back
        server_version, sys_version = "Levi", ""
        user: dict | None = None

        # -------------------------------- who is asking
        def _right_place(self) -> bool:
            here = {f"{h}:{self.server.server_port}": "http" for h in ("127.0.0.1", "localhost")}
            ok = {pub.netloc: pub.scheme} if pub else here
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in ok and (origin is None or origin in {f"{s}://{h}" for h, s in ok.items()})

        def _ip(self) -> str:
            sent = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip() if pub else ""
            return sent or self.client_address[0]

        def _token(self, name: str = cookie) -> str:
            try:
                c = SimpleCookie(self.headers.get("Cookie") or "").get(name)
            except Exception:
                c = None
            return c.value if c else ""

        def _who(self) -> dict | None:
            bearer = self.headers.get("Authorization") or ""
            if bearer.startswith("Bearer "):
                return api.auth.token_user(bearer[7:].strip())
            if not api.shared and not api.auth.any_users():
                return YOU
            return api.auth.session(self._token())

        # -------------------------------- answers
        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(code)
            head = {"Content-Type": ctype, "Content-Length": str(len(body)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                    "Referrer-Policy": "no-referrer", "Content-Security-Policy": CSP, "Cross-Origin-Opener-Policy": "same-origin",
                    "Cross-Origin-Resource-Policy": "same-origin"}
            if secure:
                head["Strict-Transport-Security"] = "max-age=31536000"
            for k, v in (head | (extra or {})).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, code: int, obj, extra: dict | None = None):
            self._send(code, json.dumps(obj, default=str).encode(), "application/json", extra)

        def _cookie(self, token: str, age: int) -> dict:
            return {"Set-Cookie": f"{cookie}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}" + ("; Secure" if secure else "")}

        # -------------------------------- requests
        def do_GET(self):
            self._handle("GET")

        do_HEAD = do_GET

        def do_POST(self):
            self._handle("POST")

        def do_DELETE(self):  # only to say 405 at /mcp in the words a client expects
            self._handle("DELETE")

        def _handle(self, method):
            self.began, self.user = time.monotonic(), None
            u = urlparse(self.path)
            try:
                if method == "GET" and u.path == "/healthz":  # asked by the machine itself, under any name
                    return self._health()
                if not self._right_place():
                    return self._json(403, {"error": "this address is not the one Levi was set up for"})
                if u.path == "/mcp" or u.path.startswith(("/oauth/", "/.well-known/")):
                    if not api.mcp:
                        return self._json(404, {"error": "not found"})
                    if (method, u.path) != ("GET", "/oauth/authorize"):  # that one is a page of the app
                        return self._assistant(method, u.path)
                if method == "GET" and u.path in FILES:
                    name, ctype = FILES[u.path]
                    return self._send(200, (STATIC / name).read_bytes(), ctype + "; charset=utf-8", {"Cache-Control": "no-cache"})
                if method == "DELETE":
                    return self._send(405, b"", "text/plain", {"Allow": "GET, POST"})
                if method == "GET":
                    arg = {k: v[0] for k, v in parse_qs(u.query).items()}
                else:
                    n = int(self.headers.get("Content-Length") or 0)
                    if (self.headers.get("Content-Type") or "").split(";")[0] != "application/json":
                        return self._json(403, {"error": "refused"})
                    if not 0 <= n <= (6_000_000 if u.path in ("/api/import", "/api/calls/import") else 200_000):
                        return self._json(413, {"error": "that is too big. Files may have up to 6 MB"})
                    try:
                        arg = json.loads(self.rfile.read(n) or b"{}")
                    except ValueError:
                        return self._json(400, {"error": "bad JSON"})
                    arg = arg if isinstance(arg, dict) else {}
                if u.path in ("/sso/start", "/sso/callback") and method == "GET" and sso.on:
                    return self._sso(u.path, arg)
                self._route(method, u.path, arg)
            except AuthError as e:
                self._json(429 if e.wait else 400, {"error": str(e)} | ({"code": True} if e.code else {}), {"Retry-After": str(e.wait)} if e.wait else None)
            except PermissionError:
                self._json(403, {"error": "your role does not allow this. Ask an admin"})
            except ValueError as e:
                self._json(400, {"error": str(e)})
            except (ConnectionError, TimeoutError):
                raise
            except Exception:  # keep serving. The reason goes to the log, not to the visitor
                ref = secrets.token_hex(4)
                print(f"error {ref} on {method} {u.path}\n{traceback.format_exc()}", file=sys.stderr, flush=True)
                self._json(500, {"error": f"Something broke on the server. Give this code to whoever runs it: {ref}"})

        # -------------------------------- AI assistants: /mcp and the way to it (oauth.py)
        def _read(self) -> bytes | None:
            """The body, or None after refusing one that is too big or has no length."""
            n = self.headers.get("Content-Length") or ""
            if not n.isdigit() or int(n) > 200_000:
                self.close_connection = True
                self._json(413 if n.isdigit() else 411, {"error": "a request needs a Content-Length of at most 200,000"})
                return None
            return self.rfile.read(int(n))

        def _assistant(self, method, path):
            open_door = not api.shared and not api.auth.any_users()  # your own computer without accounts: no sign-in to offer
            if path == "/mcp":
                return self._mcp(method, open_door)
            if method == "GET" and not open_door and path in ("/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-protected-resource"):
                return self._json(200, api.oauth.resource(self._base()))
            if method == "GET" and not open_door and path == "/.well-known/oauth-authorization-server":
                return self._json(200, api.oauth.server(self._base()))
            if method != "POST" or open_door or path not in ("/oauth/register", "/oauth/token", "/oauth/revoke"):
                return self._json(404, {"error": "not found"})
            raw = self._read()
            if raw is None:
                return
            try:
                if path == "/oauth/register":
                    try:
                        b = json.loads(raw)
                    except (ValueError, RecursionError):
                        b = None
                    if not isinstance(b, dict):
                        raise OAuthError("invalid_client_metadata", "send a JSON object")
                    return self._json(201, register_client(b))
                form = {k: v[0] for k, v in parse_qs(raw.decode("utf-8", "replace"), max_num_fields=30).items()}
                if path == "/oauth/revoke":
                    api.oauth.revoke(form)
                    return self._json(200, {})
                return self._json(200, api.oauth.token(form, self._base()))
            except OAuthError as e:
                return self._json(400, {"error": e.code, "error_description": str(e)})

        def _base(self) -> str:
            return f"{pub.scheme}://{pub.netloc}" if pub else f"http://{self.headers.get('Host')}"  # Host was checked

        def _mcp(self, method, open_door):
            if method != "POST":  # nothing is sent unasked, so there is no stream to open and no session to end
                return self._send(405, b"", "text/plain", {"Allow": "POST"})
            raw = self._read()  # before any refusal, or the connection could not be used again
            if raw is None:
                return
            bearer, user = self.headers.get("Authorization") or "", None
            if bearer[:7].lower() == "bearer ":
                token = bearer[7:].strip()
                user = api.oauth.user(token) or api.auth.token_user(token)
            elif open_door:
                user = YOU
            if not user:  # never the browser's cookie: a page must not act through a session it cannot see
                say = f'Bearer resource_metadata="{self._base()}/.well-known/oauth-protected-resource/mcp", scope="{" ".join(api.oauth.resource("")["scopes_supported"])}"'
                return self._json(401, {"error": "invalid_token" if bearer else "sign in to connect"}, {"WWW-Authenticate": say + (', error="invalid_token"' if bearer else "")})
            self.user = user
            if user["must_change"] or user["must_2fa"]:
                return self._json(403, {"error": "finish setting up your account in the web app first"})
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self._json(415, {"error": "send application/json"})
            try:
                msg = json.loads(raw)
            except (ValueError, RecursionError):
                return self._json(400, mcp._err(None, -32700, "parse error"))
            wrong = self._headers_agree(msg)
            if wrong:
                return self._json(400, wrong)
            app, scopes = user.get("app"), user.get("scopes")
            me = user | {"person": user["name"]} | ({"name": f"{user['name']} ({app})"} if app else {})
            reply = mcp.Server(api.levi, allow_llm=bool(scopes and AI in scopes), api=api, user=me, write=scopes is None or WRITE in scopes, background=True).handle(msg)
            if reply is None:
                return self._send(202, b"", "text/plain")
            code = reply.get("error", {}).get("code")
            modern = isinstance(msg, dict) and mcp.asked_version(msg)
            self._json(400 if code in (-32600, -32022) else 404 if code == -32601 and modern else 200, reply)

        def _headers_agree(self, msg) -> dict | None:
            """Since 2026-07-28 the headers repeat what the body says, for proxies to route on; a server must check they are not lying."""
            said, i = self.headers.get("MCP-Protocol-Version"), msg.get("id") if isinstance(msg, dict) else None
            version = mcp.asked_version(msg) if isinstance(msg, dict) else None
            if not version:
                if said == mcp.NOW:
                    return mcp._err(i, -32020, "Header mismatch: the body names no protocol version")
                return mcp._err(i, -32022, "Unsupported protocol version", {"supported": [mcp.NOW, *mcp.VERSIONS], "requested": said[:40]}) if said and said not in mcp.VERSIONS else None
            name = msg["params"].get("name") if msg.get("method") in ("tools/call", "prompts/get") else None
            for h, want in (("MCP-Protocol-Version", version), ("Mcp-Method", msg.get("method")), ("Mcp-Name", name)):
                got = self.headers.get(h) or ""
                if got.startswith("=?base64?") and got.endswith("?="):
                    try:
                        got = base64.b64decode(got[9:-2], validate=True).decode()
                    except ValueError:
                        got = ""
                if want is not None and got != want:
                    return mcp._err(i, -32020, f"Header mismatch: {h} is missing or differs from the body")
            return None

        def _sso(self, path, arg):
            keep = "levi-sso={}; Path=/sso; HttpOnly; SameSite=Lax; Max-Age={}" + ("; Secure" if secure else "")  # Lax: the provider sends the browser back
            try:
                if path == "/sso/start":
                    where, remember = sso.start()
                    return self._send(302, b"", "text/plain", {"Location": where, "Set-Cookie": keep.format(remember, 600)})
                email = sso.finish(arg, self._token("levi-sso"))
            except Refused as e:
                sys.stderr.write(f"single sign-on: {e}\n")
                return self._send(302, b"", "text/plain", {"Location": "/?signin=failed", "Set-Cookie": keep.format("", 0)})
            got = api.auth.sso_login(email)
            if not got:
                return self._send(302, b"", "text/plain", {"Location": "/?signin=unknown", "Set-Cookie": keep.format("", 0)})
            self.user, token = got
            api.db.log_action(self.user, "signed in with single sign-on", "", self._ip())
            self._send(302, b"", "text/plain", {"Location": "/"} | self._cookie(token, 7 * 86400))

        def _route(self, method, path, arg):
            if (method, path) == ("GET", "/api/signin"):
                return self._json(200, {"sso": sso.on, "password": not sso.only})
            if (method, path) == ("POST", "/api/login") and sso.only:
                raise PermissionError
            if (method, path) == ("POST", "/api/login"):
                user, token = api.auth.login(str(arg.get("email") or ""), str(arg.get("password") or ""), self._ip(), str(arg.get("code") or ""))
                self.user = user
                api.db.log_action(user, "signed in", "", self._ip())
                return self._json(200, api.me(user), self._cookie(token, 7 * 86400))
            self.user = user = self._who()
            if not user:
                empty = api.shared and not api.auth.any_users()
                return self._json(401, {"error": "Nobody has an account yet. On the server, run: levi user add you@example.com --role admin"
                                        if empty else "please sign in"})
            if (method, path) == ("GET", "/api/me"):
                return self._json(200, api.me(user))
            if (method, path) == ("POST", "/api/logout"):
                api.auth.sign_out(self._token())
                return self._json(200, {"ok": True}, self._cookie("", 0))
            if (method, path) == ("POST", "/api/password"):
                if user["id"] is None or user.get("token"):
                    raise ValueError("sign in with an account first")
                api.auth.change_password(user["id"], str(arg.get("old") or ""), str(arg.get("new") or ""))
                api.db.log_action(user, "changed their password")
                return self._json(200, {"ok": True}, self._cookie(api.auth.start_session(user["id"]), 7 * 86400))
            if user["must_change"]:
                return self._json(403, {"error": "choose your own password first"})
            if method == "POST" and path in ("/api/2fa/start", "/api/2fa/on"):
                return self._json(200, (api.start_2fa if path.endswith("start") else api.on_2fa)(arg, user))
            if user["must_2fa"]:
                return self._json(403, {"error": "set up two-factor sign-in first"})
            fn, role = api.routes.get((method, path), (None, "viewer"))
            if not fn:
                return self._json(404, {"error": "not found"})
            if not may(user, role):
                raise PermissionError
            out = fn(arg, user | {"base": self._base()})
            if isinstance(out, Printed):
                return self._send(200, out.body, "text/html; charset=utf-8", {"Content-Security-Policy": brief.CSP + "; frame-ancestors 'none'"})
            if isinstance(out, File):
                return self._send(200, out.body, out.ctype + "; charset=utf-8", {"Content-Disposition": f'attachment; filename="{out.name}"'})
            self._json(200, out)

        def _health(self):
            try:
                ok = api.db.one("SELECT 1 x") is not None and (api.jobs.alive() or api.jobs._thread is None)
            except Exception:
                ok = False
            self._json(200 if ok else 503, {"ok": ok})

        def log_request(self, code="-", size="-"):
            path = urlparse(self.path).path  # never the query: it says what a fund is looking for
            if pub and path != "/healthz":
                ms = round((time.monotonic() - getattr(self, "began", time.monotonic())) * 1000)
                line = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "ip": self._ip(), "method": self.command, "path": path,
                        "status": int(code), "ms": ms, "user": (self.user or {}).get("id")}
                sys.stderr.write(json.dumps(line) + "\n")  # one write: print() sends the newline separately and lines run together

        def log_message(self, *a):
            pass

    srv = Server((host, port), Handler)
    srv.api = api
    return srv
