"""The web app as a service: accounts, roles, attacks, jobs, schedules, upgrades, backups. A real server, no network."""
import http.client
import io
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from levi import auth, jobs, search
from levi.db import DB, MIGRATIONS
from levi.http import Cancelled
from levi.llm import LLM
from levi.pipeline import Levi
from levi.web import make_server
from tests.test_features import Case

ROOT = Path(__file__).resolve().parents[1]
PW = "correct horse 42 staple"


class ServerCase(Case):
    public = None

    def setUp(self):
        super().setUp()
        self.fast = mock.patch.multiple(auth, N=2 ** 4, PAR=1)  # the real cost is tested once, in AuthTests
        self.fast.start()
        self.addCleanup(self.fast.stop)
        self.serve(self.public)

    def serve(self, public):
        self.srv = make_server(self.levi, 0, public_url=public)
        self.api = self.srv.api
        self.host = public.split("//")[1] if public else f"127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def req(self, method, path, body=None, cookie=None, token=None, **headers):
        h = {"Host": self.host} | ({"Content-Type": "application/json"} if method == "POST" else {})
        if cookie:
            h["Cookie"] = cookie
        if token:
            h["Authorization"] = f"Bearer {token}"
        h |= {k.replace("_", "-"): v for k, v in headers.items()}
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
        with redirect_stderr(io.StringIO()) as err:
            c.request(method, path, json.dumps(body) if body is not None else None, h)
            r = c.getresponse()
            raw = r.read()
        c.close()
        self.log, self.head = err.getvalue(), r.headers
        if "json" in (r.headers["Content-Type"] or ""):
            raw = json.loads(raw)
        return r.status, raw

    def person(self, role, email=None):
        email = email or f"{role}@fund.test"
        self.api.auth.add_user(email, role.title(), role, PW)
        code, _ = self.req("POST", "/api/login", {"email": email, "password": PW})
        self.assertEqual(code, 200)
        return self.head["Set-Cookie"].split(";")[0]


class TeamTests(ServerCase):
    public = "https://levi.fund.test"

    def test_nothing_is_served_without_an_account(self):
        code, body = self.req("GET", "/api/board")
        self.assertEqual(code, 401)
        self.assertIn("levi user add", body["error"])
        self.api.auth.add_user("a@fund.test", "A", "admin", PW)
        for (method, path) in self.api.routes:
            code, body = self.req(method, path, {} if method == "POST" else None)
            self.assertEqual((code, body["error"]), (401, "please sign in"), path)
        for path in ("/", "/app.js", "/app.css", "/icon.svg"):  # the sign-in page itself holds no data
            self.assertEqual(self.req("GET", path)[0], 200)

    def test_each_role_can_do_what_it_should_and_no_more(self):
        self.person("admin")
        rank = {"viewer": 0, "analyst": 1, "admin": 2}
        for role in ("viewer", "analyst"):
            cookie = self.person(role)
            for (method, path), (_, least) in self.api.routes.items():
                code, body = self.req(method, path, {} if method == "POST" else None, cookie)
                if rank[role] < rank[least]:
                    self.assertEqual(code, 403, f"{role} {path}")
                else:
                    self.assertIn(code, (200, 400), f"{role} {path} {body}")

    def test_roles_are_checked_again_inside_a_job(self):
        self.person("admin")
        analyst = self.person("analyst")
        self.assertEqual(self.req("POST", "/api/jobs/add", {"kind": "backup"}, analyst)[0], 403)
        self.assertEqual(self.req("POST", "/api/jobs/add", {"kind": "watch"}, analyst)[0], 200)

    def test_cookie_and_headers(self):
        self.person("admin")
        c = self.head["Set-Cookie"]
        for part in ("__Host-levi=", "HttpOnly", "Secure", "SameSite=Strict", "Path=/"):
            self.assertIn(part, c)
        self.req("GET", "/")
        self.assertIn("max-age", self.head["Strict-Transport-Security"])
        self.assertNotIn("unsafe", self.head["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", self.head["Content-Security-Policy"])

    def test_requests_from_other_sites_and_other_names_are_refused(self):
        cookie, cid = self.person("admin"), self.co("Alpha")
        body = {"id": cid, "state": "passed"}
        self.assertEqual(self.req("POST", "/api/status", body, cookie, Origin="https://evil.test")[0], 403)
        self.assertEqual(self.req("POST", "/api/status", body, cookie, Origin="http://levi.fund.test")[0], 403)
        self.assertEqual(self.req("POST", "/api/status", body, cookie, Content_Type="text/plain")[0], 403)
        self.assertEqual(self.req("GET", "/api/board", cookie=cookie, Host="evil.test")[0], 403)
        self.assertEqual(self.db.company(cid)["status"], "new")
        self.assertEqual(self.req("POST", "/api/status", body, cookie, Origin="https://levi.fund.test")[0], 200)
        self.assertEqual(self.req("GET", "/healthz", Host="anything")[1], {"ok": True})

    def test_guessing_passwords_gets_slow_per_account_and_does_not_say_who_exists(self):
        self.person("admin")
        a = self.req("POST", "/api/login", {"email": "admin@fund.test", "password": "wrong"})
        b = self.req("POST", "/api/login", {"email": "nobody@fund.test", "password": "wrong"})
        self.assertEqual(a, b)
        codes = [self.req("POST", "/api/login", {"email": "admin@fund.test", "password": "wrong"})[0] for _ in range(8)]
        self.assertEqual(codes[-1], 429)
        self.assertGreater(int(self.head["Retry-After"]), 0)
        good = {"email": "admin@fund.test", "password": PW}  # someone else guessing must not lock the owner out
        self.assertEqual(self.req("POST", "/api/login", good, X_Forwarded_For="1.2.3.4, 9.9.9.9")[0], 200)

    def test_first_sign_in_makes_you_choose_your_own_password(self):
        first = self.api.auth.add_user("new@fund.test", "New", "admin")
        code, me = self.req("POST", "/api/login", {"email": "new@fund.test", "password": first})
        cookie = self.head["Set-Cookie"].split(";")[0]
        self.assertTrue(me["user"]["must_change"])
        self.assertEqual(self.req("GET", "/api/board", cookie=cookie)[0], 403)
        self.assertEqual(self.req("POST", "/api/password", {"old": first, "new": "short"}, cookie)[0], 400)
        self.assertEqual(self.req("POST", "/api/password", {"old": "wrong", "new": PW}, cookie)[0], 400)
        self.assertEqual(self.req("POST", "/api/password", {"old": first, "new": PW}, cookie)[0], 200)
        fresh = self.head["Set-Cookie"].split(";")[0]
        self.assertEqual(self.req("GET", "/api/board", cookie=cookie)[0], 401)  # the old session is gone
        self.assertEqual(self.req("GET", "/api/board", cookie=fresh)[0], 200)

    def test_turning_an_account_off_ends_its_sessions_and_tokens(self):
        admin, cookie = self.person("admin"), self.person("analyst")
        uid = next(u["id"] for u in self.api.auth.users() if u["role"] == "analyst")
        token = self.req("POST", "/api/tokens/add", {"name": "sheet"}, cookie)[1]["token"]
        self.assertEqual(self.req("GET", "/api/board", token=token)[0], 200)
        self.assertEqual(self.req("GET", "/api/audit", token=token)[0], 403)
        self.assertEqual(self.req("POST", "/api/tokens/add", {"name": "more"}, token=token)[0], 400)
        self.assertNotIn(token, json.dumps(self.db.all("SELECT * FROM tokens")))  # only a hash is stored
        self.assertEqual(self.req("POST", "/api/users/update", {"id": uid, "disabled": True}, admin)[0], 200)
        self.assertEqual(self.req("GET", "/api/board", cookie=cookie)[0], 401)
        self.assertEqual(self.req("GET", "/api/board", token=token)[0], 401)

    def test_the_last_admin_cannot_be_locked_out(self):
        admin = self.person("admin")
        for change in ({"role": "viewer"}, {"disabled": True}):
            self.assertEqual(self.req("POST", "/api/users/update", {"id": 1} | change, admin)[0], 400)

    def test_signing_out_ends_the_session_on_the_server(self):
        cookie = self.person("admin")
        self.req("POST", "/api/logout", {}, cookie)
        self.assertEqual(self.req("GET", "/api/me", cookie=cookie)[0], 401)

    def test_changes_are_in_the_history_with_a_name(self):
        cookie, cid = self.person("admin"), self.co("Alpha")
        self.req("POST", "/api/status", {"id": cid, "state": "watching"}, cookie)
        self.req("POST", "/api/note", {"id": cid, "kind": "call", "text": "Spoke"}, cookie)
        log = [(e["who"], e["action"], e["target"]) for e in self.req("GET", "/api/audit", cookie=cookie)[1]["entries"]]
        self.assertIn(("Admin", "moved to watching", "Alpha"), log)
        self.assertEqual(self.db.touches(cid)[0]["who"], "Admin")

    def test_errors_do_not_leak_and_searches_are_not_logged(self):
        cookie = self.person("admin")
        with mock.patch.object(search, "rows", side_effect=RuntimeError("secret path /srv/x")):
            code, body = self.req("GET", "/api/board?q=project-falcon", cookie=cookie)
        self.assertEqual(code, 500)
        self.assertNotIn("secret", body["error"])
        ref = body["error"].split()[-1]
        self.assertIn(ref, self.log)
        self.assertNotIn("falcon", self.log)

    def test_too_big_and_malformed_requests(self):
        cookie = self.person("admin")
        self.assertEqual(self.req("POST", "/api/note", {}, cookie, Content_Length="999999999")[0], 413)
        self.assertEqual(self.req("POST", "/api/note", {}, cookie, Content_Length="-1")[0], 413)
        for bad in ([], "x", {"id": {}}, {"id": "9" * 40}, {"ids": 3}):
            self.assertEqual(self.req("POST", "/api/bulk", bad, cookie)[0], 400)
        self.assertEqual(self.req("GET", "/api/company?id=abc", cookie=cookie)[0], 400)
        self.assertEqual(self.req("GET", "/../levi/web.py", cookie=cookie)[0], 404)


class LocalTests(ServerCase):
    def test_no_password_on_your_own_computer_until_someone_has_an_account(self):
        self.assertEqual(self.req("GET", "/api/board")[0], 200)
        self.assertEqual(self.req("POST", "/api/users/add", {"email": "a@b.test", "name": "A", "role": "viewer"})[0], 400)
        code, body = self.req("POST", "/api/users/add", {"email": "a@b.test", "name": "A", "role": "admin"})
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(body["password"]), 12)
        self.assertEqual(self.req("GET", "/api/board")[0], 401)

    def test_other_computers_need_https(self):
        for kw in ({"host": "0.0.0.0"}, {"public_url": "http://levi.test"}, {"public_url": "levi.test"}, {"public_url": "https://levi.test/app"}):
            with self.assertRaises(ValueError):
                make_server(self.levi, 0, **kw)

    def test_search_filters_and_pages(self):
        for i in range(130):
            self.co(f"Plumber {i:03}", state="TX" if i % 2 else "OK", category="Plumbing")
        self.co("Vet Clinic", state="TX", category="Veterinary")
        b = self.req("GET", "/api/board?q=plumb")[1]
        self.assertEqual((b["total"], len(b["rows"]), b["tracked"]), (130, 100, 131))
        self.assertEqual(len(self.req("GET", "/api/board?q=plumb&page=2")[1]["rows"]), 30)
        b = self.req("GET", "/api/board?state=TX&sort=name&dir=desc")[1]
        self.assertEqual((b["total"], b["rows"][0]["name"]), (66, "Vet Clinic"))
        self.assertEqual(self.req("GET", "/api/board?min_alpha=lots")[0], 400)

    def test_bulk_is_all_or_nothing(self):
        a, b = self.co("A Co"), self.co("B Co")
        self.assertEqual(self.req("POST", "/api/bulk", {"ids": [a, 999], "tag": "x"})[0], 400)
        self.assertEqual(self.db.all("SELECT * FROM tags"), [])
        self.req("POST", "/api/bulk", {"ids": [a, b], "tag": "Texas|roll-up"})
        self.assertEqual(self.req("GET", "/api/board?tag=Texas roll-up".replace(" ", "%20"))[1]["total"], 2)

    def test_saved_view_counts_new_matches_until_you_look(self):
        self.co("Old", state="TX")
        vid = self.req("POST", "/api/views/save", {"name": "Texas", "filters": {"state": ["TX"]}})[1]["id"]
        view = lambda: self.req("GET", "/api/views")[1]["views"][0]
        self.assertEqual((view()["total"], view()["new"]), (1, 0))
        fresh = self.co("Fresh", state="TX")
        self.co("Elsewhere", state="OK")
        self.assertEqual((view()["total"], view()["new"]), (2, 1))
        self.assertEqual(self.req("POST", "/api/views/seen", {"id": vid})[1], {"new": [fresh]})
        self.assertEqual(view()["new"], 0)

    def test_add_edit_delete(self):
        code, r = self.req("POST", "/api/company/add", {"name": "Bright Dental", "website": "brightdental.com", "state": "tx", "thesis": "../../etc/x.toml"})
        self.assertEqual((code, r["already"]), (200, False))
        self.assertEqual(self.db.company(r["id"])["state"], "TX")
        self.assertTrue(self.req("POST", "/api/company/add", {"name": "Bright Dental Inc", "website": "https://www.brightdental.com/"})[1]["already"])
        self.assertEqual(self.req("POST", "/api/company/edit", {"id": r["id"], "website": "javascript:alert(1)"})[0], 400)
        self.assertEqual(self.req("POST", "/api/company/edit", {"id": r["id"], "city": "Waco", "status": "passed", "id2": 1})[0], 200)
        self.assertEqual((self.db.company(r["id"])["city"], self.db.company(r["id"])["status"]), ("Waco", "new"))
        self.assertEqual(self.req("POST", "/api/company/delete", {"id": r["id"]})[0], 200)
        self.assertIsNone(self.db.company(r["id"]))
        for t in ("snapshots", "scores"):
            self.assertEqual(self.db.all(f"SELECT * FROM {t} WHERE company_id=?", r["id"]), [])

    def test_import_and_export(self):
        r = self.req("POST", "/api/import", {"csv": "Company,Website,State\n=Cmd Co,cmd.test,TX\nBee Co,bee.test,OK\n", "source": "Show list", "thesis": "trade shows"})
        self.assertEqual((r[0], r[1]["rows"], r[1]["added"]), (200, 2, 2))
        code, text = self.req("GET", "/api/export?state=TX")
        self.assertIn("attachment", self.head["Content-Disposition"])
        self.assertIn("Cmd Co", text.decode())
        self.assertNotIn("Bee Co", text.decode())
        self.assertNotIn("\n=Cmd", text.decode())  # a spreadsheet would run it
        self.assertEqual(self.req("GET", "/api/export?format=evil")[0], 400)
        self.req("POST", "/api/import", {"csv": "Name,Website\nBee Co,bee.test\n", "source": "CRM", "crm": True})
        self.assertEqual(self.req("GET", "/api/board?hide_crm=1")[1]["total"], 1)

    def test_a_thesis_from_the_web_is_never_a_file(self):
        secret = self.tmp / "secret.toml"
        secret.write_text('name = "leaked"\ndescription = "x"\n')
        cid = self.co("A Co")
        self.req("POST", "/api/company/edit", {"id": cid, "thesis": str(secret)})
        self.assertNotEqual(self.db.company(cid)["thesis"], "leaked")
        with mock.patch.object(LLM, "backend", "codex", create=True):
            self.assertNotIn("/", jobs.clean(self.db, "run", {"thesis": str(secret)})["thesis"])

    def test_report_download(self):
        cid = self.co("A Co")
        code, text = self.req("GET", f"/api/report?id={cid}")
        self.assertEqual(code, 200)
        self.assertIn("A Co", text.decode())


class AuthTests(Case):
    def test_real_hash_and_limits(self):
        h = auth.hash_password(PW)
        self.assertTrue(auth.check_password(PW, h))
        self.assertFalse(auth.check_password(PW + "x", h))
        self.assertIn("$32768$8$3$", h)
        for weak in ("short", "aaaaaaaaaaaa", "Password1234", "x" * 300):
            self.assertTrue(auth.password_problem(weak, "a@b.test"), weak)

    def test_sessions_expire(self):
        with mock.patch.multiple(auth, N=16, PAR=1):
            a = auth.Auth(self.db)
            a.add_user("a@b.test", "A", "admin", PW)
            _, idle = a.login("a@b.test", PW)
            now = time.time()
            with mock.patch("levi.auth.time.time", lambda: now + auth.IDLE + 5):
                self.assertIsNone(a.session(idle))
            _, old = a.login("a@b.test", PW)
            for h in range(0, 200, 12):  # used every 12 hours, still over after a week
                with mock.patch("levi.auth.time.time", lambda: now + h * 3600):
                    alive = a.session(old)
            self.assertIsNone(alive)


class JobTests(Case):
    def setUp(self):
        super().setUp()
        self.me = {"id": None, "name": "You"}
        self.jobs = jobs.Jobs(self.levi)
        self.addCleanup(self.jobs.close)

    def kind(self, fn, name="watch"):
        k = jobs.KINDS[name]
        p = mock.patch.dict(jobs.KINDS, {name: (*k[:3], fn, k[4])})
        p.start()
        self.addCleanup(p.stop)

    def until(self, jid, *states):
        end = time.time() + 10
        while time.time() < end:
            j = self.jobs.get(jid)
            if j["status"] in states:
                return j
            time.sleep(0.01)
        self.fail(f"still {j['status']}")

    def test_runs_logs_and_reports(self):
        def work(levi, p):
            levi.log("looking")
            return "Found 3"
        self.kind(work)
        self.assertTrue(self.jobs.start())
        j = self.until(self.jobs.add("watch", {}, self.me), "done")
        self.assertEqual(j["result"], "Found 3")
        self.assertIn("looking", j["log"])

    def test_a_failure_is_shown_and_the_next_job_still_runs(self):
        def work(levi, p):
            if p.get("thesis"):
                raise RuntimeError("no such luck")
            return "fine"
        self.kind(work)
        with redirect_stderr(io.StringIO()):
            self.jobs.start()
            bad = self.until(self.jobs.add("watch", {"thesis": "x"}, self.me), "failed")
            self.assertEqual(bad["result"], "no such luck")
            self.until(self.jobs.add("watch", {}, self.me), "done")

    def test_stop_interrupts_web_reads_and_ai_calls(self):
        seen = threading.Event()

        def work(levi, p):
            seen.set()
            levi.http.stop.wait(5)
            for call in (lambda: levi.http.get("https://example.test/"), lambda: levi.llm.ask("x", {}, purpose="test")):
                try:
                    call()
                except Cancelled:
                    continue
                return "not stopped"
            raise Cancelled
        self.kind(work)
        self.jobs.start()
        jid = self.jobs.add("watch", {}, self.me)
        seen.wait(5)
        self.jobs.stop(jid)
        self.assertEqual(self.until(jid, "stopped", "done", "failed")["status"], "stopped")

    def test_double_clicks_and_waiting_jobs(self):
        a = self.jobs.add("watch", {}, self.me)
        self.assertEqual(self.jobs.add("watch", {}, self.me), a)
        self.jobs.stop(a)
        self.assertEqual(self.jobs.get(a)["status"], "stopped")
        with self.assertRaises(ValueError):
            self.jobs.stop(a)

    def test_only_one_worker_per_folder_and_restart_is_honest(self):
        jid = self.jobs.add("watch", {}, self.me)
        self.db.write("UPDATE jobs SET status='running' WHERE id=?", jid)
        self.assertTrue(self.jobs.start())
        self.assertEqual(self.jobs.get(jid)["status"], "interrupted")
        self.assertFalse(jobs.Jobs(self.levi).start())

    def test_bad_requests(self):
        cid = self.co("A Co")
        for kind, p in (("rm", {}), ("run", {}), ("enrich", {}), ("enrich", {"company": 99}), ("owner", {"top": "many"}), ("owner", {"top": 10 ** 9})):
            with self.assertRaises(ValueError, msg=(kind, p)):
                self.jobs.add(kind, p, self.me)
        self.assertEqual(jobs.clean(self.db, "enrich", {"company": str(cid), "junk": 1}), {"company": cid})
        self.levi.llm.backend = "none"
        with self.assertRaises(ValueError):
            self.jobs.add("enrich", {"company": cid}, self.me)

    def test_missed_schedule_runs_once(self):
        self.kind(lambda levi, p: "ok")
        sid = self.jobs.schedule("watch", {}, "day", 0, 6, self.me)
        self.db.write("UPDATE schedules SET next_run=? WHERE id=?", time.time() - 10 * 86400, sid)
        self.jobs._due()
        self.jobs._due()
        self.assertEqual(len(self.jobs.list()), 1)
        self.assertGreater(self.jobs.schedules()[0]["next_run"], time.time())

    def test_next_time(self):
        now = time.mktime((2026, 12, 23, 10, 30, 0, 0, 0, -1))  # a Wednesday
        at = lambda *a: time.strftime("%a %d %H:%M", time.localtime(jobs.next_time(*a, now)))
        self.assertEqual(at("day", None, 11), "Wed 23 11:00")
        self.assertEqual(at("day", None, 10), "Thu 24 10:00")
        self.assertEqual(at("week", 0, 6), "Mon 28 06:00")
        self.assertEqual(at("week", 2, 9), "Wed 30 09:00")

    def test_every_kind_reaches_its_function(self):
        """The real functions with their collectors stubbed: catches a call to something that does not exist."""
        cid = self.co("A Co", website="https://a.test")
        self.db.save_thesis({"name": "t", "description": "t"})
        self.levi.log = lambda m: None
        with mock.patch.object(Levi, "run", return_value=[]), mock.patch.object(Levi, "enrich"), \
                mock.patch.object(Levi, "memo", return_value={"headline": "h"}), \
                mock.patch.object(self.levi.llm, "ask", return_value={"answers": []}) as ask, \
                mock.patch.object(self.levi.http, "get", return_value=(0, "")):
            for kind, p in (("run", {"thesis": "t"}), ("enrich", {"company": cid}), ("memo", {"company": cid}), ("fill", {"company": cid}),
                            ("owner", {"company": cid}), ("watch", {}), ("backup", {})):
                with self.subTest(kind):
                    self.assertIsInstance(jobs.KINDS[kind][3](self.levi, jobs.clean(self.db, kind, p)), str)
            self.assertTrue(ask.called)


class StoreCareTests(Case):
    def test_an_old_database_is_upgraded_and_kept(self):
        old = self.tmp / "old"
        old.mkdir()
        path = old / "levi.db"
        cid = self.co("Survivor", state="TX")
        self.db.backup(path)
        c = sqlite3.connect(path)  # back to what version 0.2 wrote
        for t in ("users", "sessions", "tokens", "audit", "jobs", "schedules", "views", "view_seen", "tags", "prefs", "decisions", "messages", "connections", "results"):
            c.execute(f"DROP TABLE {t}")
        for x in ("assignee", "owned", "no_contact"):
            c.execute(f"ALTER TABLE companies DROP COLUMN {x}")
        c.execute("ALTER TABLE touches DROP COLUMN who")
        for i in ("snap_by_signal", "events_by_ts", "touches_by_company"):
            c.execute(f"DROP INDEX IF EXISTS {i}")
        c.execute("PRAGMA user_version=0")
        c.commit()
        c.close()
        db = DB(path)
        self.addCleanup(db.conn.close)
        self.assertEqual(db.company(cid)["name"], "Survivor")
        self.assertEqual(db.one("PRAGMA user_version")["user_version"], len(MIGRATIONS))
        self.assertTrue(list(old.glob("levi.db.before-v*")))
        self.assertEqual(path.stat().st_mode & 0o077, 0)

    def test_a_newer_database_is_refused(self):
        p = self.tmp / "new.db"
        DB(p).conn.close()
        c = sqlite3.connect(p)
        c.execute("PRAGMA user_version=999")
        c.commit()
        c.close()
        with self.assertRaises((RuntimeError, ValueError, SystemExit)):
            DB(p)

    def test_backup_and_restore(self):
        self.co("Kept")
        b = self.db.backup(self.tmp / "b.db")
        self.co("Later")
        self.db.conn.close()
        kept = jobs.restore(self.tmp, b)
        db = DB(self.tmp / "levi.db")
        self.addCleanup(db.conn.close)
        self.assertEqual([r["name"] for r in db.companies()], ["Kept"])
        c = sqlite3.connect(kept)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM companies").fetchone()[0], 2)
        c.close()
        (self.tmp / "junk.db").write_text("hello")
        with self.assertRaises(ValueError):
            jobs.restore(self.tmp, self.tmp / "junk.db")

    def test_restore_waits_for_levi_to_stop(self):
        b = self.db.backup(self.tmp / "b.db")
        j = jobs.Jobs(self.levi)
        j.start()
        self.addCleanup(j.close)
        with self.assertRaises(ValueError):
            jobs.restore(self.tmp, b)


class ProcessTests(unittest.TestCase):
    def test_serve_as_a_process_and_stop_it(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            env = os.environ | {"LEVI_HOME": td, "LEVI_BACKEND": "none", "PYTHONPATH": str(ROOT)}
            run = lambda *a: subprocess.run([sys.executable, "-m", "levi.cli", *a], env=env, capture_output=True, text=True, timeout=30)
            r = run("user", "add", "a@b.test", "--role", "admin")
            self.assertIn("password: ", r.stdout, r.stderr)
            self.assertIn("a@b.test", run("user", "list").stdout)
            self.assertNotEqual(run("serve", "--host", "0.0.0.0").returncode, 0)
            p = subprocess.Popen([sys.executable, "-m", "levi.cli", "serve", "--port", "0"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            try:
                port = int(p.stdout.readline().split("127.0.0.1:")[1].split()[0])
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                c.request("GET", "/healthz")
                self.assertEqual(json.loads(c.getresponse().read()), {"ok": True})
                c.close()
                p.terminate()
                self.assertEqual(p.wait(15), 0)
            finally:
                p.kill()
                p.stdout.close()


if __name__ == "__main__":
    unittest.main()
