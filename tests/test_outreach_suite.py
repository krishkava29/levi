"""Website facts and the call list, what Levi learns from decisions, add-ons nearby, outreach, the weekly email, and three more CRMs.
All faked, no network."""
import json
import os
import random
import socketserver
import threading
import time
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

from levi import cli, crm, geo, jobs, mail, reader, search, taste
from levi import outreach as O
from levi.http import Http
from tests.test_app import ServerCase
from tests.test_directory import DirectoryCase, loan
from tests.test_features import DAY, Case

FACTS = {"facts": [{"kind": "family", "text": "Says it is family owned", "value": "family owned", "quote": "Family owned since 1978", "url": "https://bright.test/about"},
                   {"kind": "since", "text": "In business since 1978", "value": 1978, "quote": "Family owned since 1978", "url": "https://bright.test/about"}],
         "pages": ["https://bright.test/"], "phone": "(512) 555-0100"}


class ReaderTests(Case):
    def facts(self, text, name="Bright Air", url="https://x.test/"):
        return {f["kind"]: f for f in reader.facts([(url, f"<body><p>{text}</p></body>")], name)}

    def test_reads_what_matters_with_its_words(self):
        f = self.facts("We are a family-owned and operated company, founded in 1978.</p><p>A third-generation business with 6 locations and a team of over 80.</p>"
                       "<p>Now hiring technicians!</p><p>Ask about our maintenance plans.")
        self.assertEqual({k: f[k]["value"] for k in ("since", "locations", "team", "generation")}, {"since": 1978, "locations": 6, "team": 80, "generation": "third"})
        self.assertLessEqual({"family", "hiring", "plans"}, set(f))
        self.assertIn("founded in 1978", f["since"]["quote"])
        self.assertEqual(f["since"]["url"], "https://x.test/")

    def test_does_not_misread(self):
        for text, kind in (("We support family-owned businesses in Texas.", "family"), ("Members of the BBB since 1990.", "since"), ("In the mid 1990's trends began in 1990's style.", "since"),
                           ("Joe grew up here and he is a third-generation pipefitter.", "generation"), ("We are not part of the Big Group family of companies.", "group"),
                           ("Bright Air is part of the Bright Air family of companies.", "group"), ("We are a division of Bright’s Air.", "group"), ("We partnered with Local High School for a food drive.", "group")):
            self.assertNotIn(kind, self.facts(text), text)
        self.assertIn("group", self.facts("Bright Air is a division of Northwind Services."))
        self.assertIn("group", self.facts("We partnered with Summit Capital Partners in 2021."))

    def test_reads_a_few_pages_and_takes_no_for_an_answer(self):
        home = '<body><a href="/about">About us</a><a href="/blog/about-ac">about</a><a href="tel:+15125550100">Call</a>' + "<p>Welcome to Bright Air, we fix it.</p>" * 20
        web = {"https://www.bright.test/": home, "https://www.bright.test/about": "<p>Family owned since 1978.</p>"}
        got = reader.read(mock.Mock(get=lambda u, **k: (200, web[u]) if u in web else (404, "")), "https://bright.test", "Bright Air")
        self.assertEqual((got["phone"], got["pages"]), ("(512) 555-0100", list(web)))
        self.assertEqual(next(f["url"] for f in got["facts"] if f["kind"] == "family"), "https://www.bright.test/about")
        self.assertIn("asks programs not", reader.read(mock.Mock(get=lambda u, **k: (999, "")), "bright.test")["problem"])
        self.assertIn("no website of its own", reader.read(mock.Mock(), "https://facebook.com/bright")["problem"])

    def test_a_silent_site_keeps_what_was_read_before(self):
        a = self.co("Bright Air", website="https://bright.test")
        self.db.snap(a, "_site", None, raw=FACTS, source="website")
        self.levi.http = mock.Mock(get=lambda u, **k: (0, ""), reached=lambda: 0, landed=lambda u: None)
        said = reader.to_text(reader.run(self.levi, [self.db.company(a)]))
        self.assertIn("did not answer", said)
        self.assertEqual(reader.load(json.dumps(self.db.latest_signals(a)["_site"]))["points"], 5)

    def test_call_list_leaves_out_who_should_not_be_called(self):
        ids = [self.co(n, website=f"https://{n.lower()}.test") for n in ("Good", "Group", "Off", "Ours", "Gone", "Known", "Unread")]
        for i in ids[:-1]:
            self.db.snap(i, "_site", None, raw=FACTS | {"facts": FACTS["facts"] + [{"kind": "group", "text": "May belong to X", "value": "X", "quote": "q", "url": "u"}]} if i == ids[1] else FACTS, source="website")
        self.db.write("UPDATE companies SET no_contact=1 WHERE id=?", ids[2])
        self.db.write("UPDATE companies SET owned=1 WHERE id=?", ids[3])
        self.db.set_status(ids[4], "passed")
        self.db.add_known("Known", "known.test", "HubSpot")
        got = reader.call_list(self.levi)
        self.assertEqual([(r["name"], r["site"]["points"]) for r in got], [("Good", 5), ("Group", -1)])
        self.assertIn("https://bright.test/about", reader.calls_text(got))


class TasteTests(Case):
    def decide(self, n, clear, seed=1):
        rnd = random.Random(seed)
        for i in range(n):
            tx = i % 2 == 0
            c = self.co(f"Co {seed} {i}", state="TX" if tx else "OH")
            yes = (tx if rnd.random() < .93 else not tx) if clear else rnd.random() < .5
            self.db.set_status(c, "contacted" if yes else "passed")

    def test_learns_a_clear_taste_and_says_why(self):
        self.decide(60, True)
        new = [self.co("New TX", state="TX"), self.co("New OH", state="OH")]
        s = taste.summary(self.levi)
        self.assertTrue(s["active"], s["why"])
        rows = {r["id"]: r for r in search.rows(self.levi)}
        self.assertGreater(rows[new[0]]["fit"], rows[new[0]]["alpha"])
        self.assertTrue(rows[new[1]]["fit_why"][0].startswith("−"))
        self.assertTrue(any("in TX" in w for w in rows[new[0]]["fit_why"]))
        self.assertLessEqual(abs(rows[new[0]]["fit"] - rows[new[0]]["alpha"]), taste.MOST + .1)
        self.assertIn("in TX", taste.to_text(s))
        self.db.set_pref("taste", False)
        self.assertEqual(taste.summary(self.levi)["why"], "turned off")
        self.assertIsNone(search.rows(self.levi)[0]["fit"])

    def test_waits_for_enough_and_ignores_noise(self):
        self.decide(12, True)
        self.assertIn("not enough", taste.summary(self.levi)["why"])
        self.decide(50, False, seed=5)
        self.assertFalse(taste.summary(self.levi)["active"])

    def test_a_reason_teaches_only_what_it_is_about(self):
        a, b, c = (self.co(n, state="TX") for n in ("A", "B", "C"))
        self.db.set_status(a, "passed", ["not_for_sale"])
        self.db.set_status(b, "passed", ["place"], "too far", "Ana")
        self.db.set_status(c, "passed")
        self.db.set_status(c, "new")  # undecided again
        rows = {r["id"]: r for r in search.rows(self.levi)}
        self.assertEqual(taste.lessons(self.db, rows), [(False, {"state": "in TX"}, b)])
        d = self.db.one("SELECT * FROM decisions WHERE company_id=?", b)
        self.assertEqual((json.loads(d["reasons"]), d["note"], d["who"]), (["place"], "too far", "Ana"))


class NearTests(DirectoryCase):
    def test_smaller_neighbours_from_both_sources(self):
        self.levi.s.home = self.tmp
        from levi import directory
        directory.build(self.tmp, self.sba([loan("BIG AIR LLC", jobs=90, amount=4_000_000), loan("SMALL AIR LLC", jobs=20, amount=250_000, zip5="78702"), loan("HUGE AIR LLC", jobs=300, amount=9_000_000),
                  loan("FAR AIR LLC", jobs=20, amount=250_000, city="DALLAS", zip5="75201"), loan("SMALL VETS LLC", jobs=20, amount=250_000, naics="541940")]))
        big, small = (self.find()[n + "/TX"]["id"] for n in ("Big Air", "Small Air"))
        directory.add(self.levi, [big], "ours")
        cid = self.db.companies()[0]["id"]
        self.db.write("UPDATE companies SET owned=1 WHERE id=?", cid)
        r = geo.near(self.levi, cid, 50)
        self.assertEqual([(x["firm"], x["id"]) for x in r["rows"]], [(small, None)])
        self.assertEqual((r["left_out"], r["industries"][0]["code"]), (1, "238220"))
        self.assertEqual(len(geo.near(self.levi, cid, 300)["rows"]), 2)
        self.assertEqual(len(geo.near(self.levi, cid, 50, bigger=True)["rows"]), 2)
        directory.add(self.levi, [small], "x")  # tracked now: listed once, as ours
        self.assertEqual([(x["firm"], bool(x["id"])) for x in geo.near(self.levi, cid, 50)["rows"]], [(None, True)])
        self.assertIn("2020-21", geo.to_text(r))

    def test_places(self):
        austin, dallas = geo.spot(None, "Austin", "tx"), geo.spot("75201")
        self.assertAlmostEqual(geo.miles(austin, dallas), 182, delta=12)
        self.assertIsNone(geo.spot("00000", "Nowhereville", "TX"))
        self.assertEqual(geo.spot(None, "Saint Louis", "MO"), geo.spot(None, "St. Louis", "MO"))
        with self.assertRaisesRegex(ValueError, "does not know where"):
            geo.near(self.levi, self.co("Lost"))
        with self.assertRaisesRegex(ValueError, "between 1 and 500"):
            geo.near(self.levi, self.co("Here", city="Austin", state="TX"), float("nan"))


class OutreachTests(Case):
    def test_from_draft_to_answer(self):
        c = self.co("Bright Air", website="https://bright.test")
        blank = O.fill(self.levi, c)
        self.assertIn("[one true sentence", blank["body"])  # nothing known, nothing invented
        m = O.save_message(self.levi, blank | {"company": c})
        with self.assertRaisesRegex(ValueError, "brackets"):
            O.sent(self.levi, m)
        self.db.snap(c, "_site", None, raw=FACTS, source="website")
        good = O.fill(self.levi, c, "Ana")
        self.assertIn("in business since 1978", good["body"])
        self.assertEqual(good["source"], "https://bright.test/about")
        self.assertEqual(O.save_message(self.levi, good | {"message": m}), m)
        O.sent(self.levi, m, 7, "Ana")
        self.assertEqual(self.db.company(c)["status"], "contacted")
        self.assertEqual(O.board(self.levi)["counts"], {"draft": 0, "due": 0, "waiting": 1, "answered": 0, "sent": 1})
        self.db.write("UPDATE touches SET due=?", time.time() - 5)
        self.assertEqual(O.board(self.levi)["counts"]["due"], 1)
        for bad in (lambda: O.sent(self.levi, m), lambda: O.discard(self.levi, m), lambda: O.save_message(self.levi, good | {"message": m})):
            self.assertRaises(ValueError, bad)
        O.answered(self.levi, m, "interested", "Call Tuesday")
        self.assertEqual(self.db.company(c)["status"], "pipeline")
        self.assertEqual(O.board(self.levi)["said"]["interested"], 1)

    def test_stop_means_stop(self):
        c = self.co("Bright Air")
        m, extra = (O.save_message(self.levi, {"company": c, "body": "Hello"}) for _ in range(2))
        O.sent(self.levi, m)
        O.answered(self.levi, m, "stop")
        self.assertEqual((self.db.company(c)["no_contact"], self.db.company(c)["status"]), (1, "passed"))
        self.assertIsNone(self.db.one("SELECT 1 x FROM messages WHERE id=?", extra))
        with self.assertRaisesRegex(ValueError, "not to be contacted"):
            O.save_message(self.levi, {"company": c, "body": "Hello again"})
        with self.assertRaisesRegex(ValueError, "not to be contacted"):
            jobs.KINDS["draft"][3](self.levi, {"company": c})

    def test_the_template_cannot_reach_into_the_program(self):
        O.set_template(self.db, {"subject": "{company.__class__}", "body": "{company} {nonsense} {sender}"})
        t = O.fill(self.levi, self.co("Bright Air"), "Ana")
        self.assertEqual((t["subject"], t["body"]), ("{company.__class__}", "Bright Air {nonsense} Ana"))


class Mailbox(socketserver.StreamRequestHandler):
    """As much of a mail server as Levi needs."""
    got: list = []

    def handle(self):
        self.wfile.write(b"220 hi\r\n")
        while line := self.rfile.readline().decode().strip():
            if line.upper() == "DATA":
                self.wfile.write(b"354 go\r\n")
                body = b""
                while (x := self.rfile.readline()) != b".\r\n":
                    body += x
                self.got.append(body.decode())
            self.wfile.write(b"221 bye\r\n" if line.upper() == "QUIT" else b"250 ok\r\n")
            if line.upper() == "QUIT":
                return


class MailTests(ServerCase):
    public = "https://levi.fund.test"

    def setUp(self):
        super().setUp()
        Mailbox.got = []
        s = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Mailbox)
        threading.Thread(target=s.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        env = mock.patch.dict(os.environ, {"SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(s.server_address[1]), "SMTP_TLS": "none", "SMTP_FROM": "Levi <levi@fund.test>"})
        env.start()
        self.addCleanup(env.stop)

    def test_only_those_who_asked_and_only_once(self):
        ana, vic = (self.person("admin"), self.person("analyst"), self.person("viewer"))[1:]
        c = self.co("Bright <b>Air</b>")
        self.db.add_touch(c, "note", "Call back", time.time() - DAY)
        self.assertEqual(self.req("POST", "/api/weekly/now", {}, ana)[0], 400)  # did not ask for it
        code, w = self.req("POST", "/api/weekly", {"on": True}, ana)
        self.assertEqual((code, w["on"], w["to"]), (200, True, "analyst@fund.test"))
        self.assertEqual(time.localtime(w["next"]).tm_wday, 0)
        self.req("POST", "/api/weekly", {"on": True}, ana)
        self.assertEqual(len(self.db.all("SELECT 1 x FROM schedules WHERE kind='email'")), 1)
        self.assertIn("Sent to 1 person", mail.everyone(self.levi))
        self.assertIn("Sent to 0", mail.everyone(self.levi))  # a restart does not write twice
        import email
        from email import policy
        m = email.message_from_string(Mailbox.got[0], policy=policy.default)
        self.assertEqual((len(Mailbox.got), m["To"], m["Subject"]), (1, "analyst@fund.test", "Levi, this week: 1 follow-up due"))
        text, html = (m.get_body((k,)).get_content() for k in ("plain", "html"))
        self.assertIn(f"https://levi.fund.test/#targets?company={c}", text)
        self.assertIn("Bright &lt;b&gt;Air", html)
        self.assertNotIn("<b>Air", html)
        self.assertEqual(self.req("POST", "/api/weekly/now", {}, ana)[0], 400)  # five minutes have not passed
        self.assertFalse(self.req("GET", "/api/me", cookie=vic)[1]["weekly"]["on"])

    def test_nothing_new_no_email_and_other_peoples_companies_stay_theirs(self):
        self.person("admin"), self.person("analyst"), self.person("viewer")
        ana, vic = (u["id"] for u in self.db.all("SELECT id FROM users WHERE role!='admin' ORDER BY id"))
        self.assertIsNone(mail.build(self.levi, {"id": ana}))
        c = self.co("Bright Air")
        self.db.add_touch(c, "note", "Call back", time.time() - DAY)
        self.db.write("UPDATE companies SET assignee=? WHERE id=?", vic, c)
        self.assertIsNone(mail.build(self.levi, {"id": ana}))
        self.assertEqual(mail.build(self.levi, {"id": vic})["sections"][0][1][0]["name"], "Bright Air")

    def test_refuses_an_open_password_and_strange_addresses(self):
        with mock.patch.dict(os.environ, {"SMTP_USER": "u", "SMTP_PASSWORD": "p"}):
            with self.assertRaisesRegex(ValueError, "unprotected"):
                mail.send("a@fund.test", "s", "t", "h")
        for bad in ("a@fund.test, b@fund.test", "a@fund.test\nBcc: x@y.test", "nobody"):
            with self.assertRaises(ValueError):
                mail.send(bad, "s", "t", "h")
        self.assertEqual(Mailbox.got, [])


class CrmTests(Case):
    ENV = {"AFFINITY_API_KEY": "key-1", "SALESFORCE_DOMAIN": "acme.my.salesforce.com", "SALESFORCE_CLIENT_ID": "id", "SALESFORCE_CLIENT_SECRET": "sec-1",
           "DEALCLOUD_SITE": "https://acme.dealcloud.com/", "DEALCLOUD_CLIENT_ID": "7", "DEALCLOUD_CLIENT_SECRET": "sec-2"}

    def setUp(self):
        super().setUp()
        self.calls, self.made, self.listed, self.codes = [], [], [("Old One", "old.test"), ("Old Two", "https://www.two.test/x")], []
        for p in (mock.patch.dict(os.environ, self.ENV), mock.patch.object(Http, "get", lambda http, url, **k: self.api(url, **k)), mock.patch("levi.crm.time.sleep")):
            p.start()
            self.addCleanup(p.stop)
        for n, site in (("Fresh", "https://fresh.test"), ("Old Two", "https://two.test"), ("No Site", None), ("On Facebook", "https://facebook.com/x"), ("Fresh Twin", "fresh.test")):
            self.db.set_status(self.co(n, website=site), "pipeline")
        self.co("Only New", website="new.test")

    def api(self, url, data=None, headers=None, cache_days=None, timeout=None):
        self.assertEqual(cache_days, 0)
        self.calls.append(url)
        if self.codes:
            return self.codes.pop(0), ""
        u, body = urlparse(url), None
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        ok = lambda x: (200, json.dumps(x))  # noqa: E731
        if "oauth" in u.path:
            f = parse_qs(data.decode())
            self.assertEqual((f["grant_type"], f["client_secret"][0][:4]), (["client_credentials"], "sec-"))
            return ok({"access_token": "tok", "expires_in": 900} | ({"instance_url": "https://acme.my.salesforce.com"} if "salesforce" in url else {}))
        body = json.loads(data) if data else None
        self.assertEqual(headers["Authorization"], "Basic OmtleS0x" if "affinity" in url else "Bearer tok")
        if u.hostname == "api.affinity.co":
            if body:
                self.made.append(body["domain"])
                return ok({"id": 9} | body)
            n = int(q.get("page_token", 0))
            return ok({"organizations": [{"id": n, "name": self.listed[n][0], "domain": "x", "domains": [self.listed[n][1]]}], "next_page_token": str(n + 1) if n + 1 < len(self.listed) else None})
        if u.hostname == "acme.dealcloud.com":
            self.assertTrue(u.path.endswith("/rows/Company"))
            if body:
                self.assertTrue(all(x["EntryId"] == -1 for x in body))
                self.made += [x["Website"] for x in body]
                return ok([{"EntryId": 50 + i} for i, _ in enumerate(body)])
            at = int(q["skip"])
            return ok({"totalRecords": len(self.listed), "rows": [{"EntryId": 1, "CompanyName": n, "Website": {"url": w}} for n, w in self.listed[at:at + 1]]})
        if u.path.endswith("/composite/sobjects"):
            self.assertFalse(body["allOrNone"])
            self.made += [x["Website"] for x in body["records"]]
            return ok([{"success": True, "errors": []} if x["Name"] != "Dup" else {"success": False, "errors": [{"statusCode": "DUPLICATES_DETECTED"}]} for x in body["records"]])
        if u.path.endswith("/more"):
            return ok({"records": [{"Name": n, "Website": w} for n, w in self.listed[1:]]})
        return ok({"records": [{"Name": n, "Website": w} for n, w in self.listed[:1]], "nextRecordsUrl": "/services/data/v62.0/query/more"})

    def test_each_reads_everything_and_adds_only_what_is_missing(self):
        self.assertEqual(crm.ready(), {"salesforce": "Salesforce", "affinity": "Affinity", "dealcloud": "DealCloud"})
        for system, name in crm.ready().items():
            with self.subTest(system):
                self.made.clear()
                self.db.write("DELETE FROM known")
                said = jobs.KINDS["crm"][3](self.levi, {"system": system})
                self.assertEqual([m.removeprefix("https://") for m in self.made], ["fresh.test"], said)
                for part in ("2 companies read", "1 added", "1 were already there", "No Site", "On Facebook"):
                    self.assertIn(part, said)
                self.assertEqual(self.db.known_matcher()("Old One", "old.test"), name)
                crm.sync(self.levi, system)  # the CRM does not list the new one yet
                self.assertEqual(len(self.made), 1)

    def test_a_failure_keeps_the_old_list_and_never_repeats_a_create(self):
        self.db.add_known("Kept", "kept.test", "Affinity")
        self.codes = [401]
        with self.assertRaisesRegex(RuntimeError, "does not accept the key"):
            crm.sync(self.levi, "affinity")
        self.assertEqual(self.db.known_matcher()("Kept", "kept.test"), "Affinity")
        self.codes, self.calls = [429, 429], []
        crm.sync(self.levi, "affinity")
        self.assertEqual(len(self.calls), 5)  # two waits, two pages, one create
        self.codes, self.calls = [0], []
        self.assertRaises(RuntimeError, crm.sync, self.levi, "affinity")
        self.assertEqual(len(self.calls), 1)

    def test_salesforce_says_which_it_has(self):
        self.db.set_status(self.co("Dup", website="dup.test"), "contacted")
        said = crm.sync(self.levi, "salesforce")
        self.assertIn("1 added", said)
        self.assertIn("2 were already there", said)

    def test_keys_go_only_to_the_crms_own_address(self):
        for k, v, system in (("SALESFORCE_DOMAIN", "acme.my.salesforce.com.evil.test", "salesforce"), ("DEALCLOUD_SITE", "https://evil.test/dealcloud.com", "dealcloud")):
            with mock.patch.dict(os.environ, {k: v}), self.assertRaisesRegex(ValueError, "not an address of this CRM"):
                crm.sync(self.levi, system)
        self.assertEqual(self.calls, [])
        with mock.patch.dict(os.environ, {"AFFINITY_API_KEY": ""}), self.assertRaisesRegex(ValueError, "AFFINITY_API_KEY is not set"):
            crm.sync(self.levi, "affinity")


class SuiteWebTests(ServerCase):
    public = "https://levi.fund.test"

    def test_routes_and_roles(self):
        ana, vic = (self.person("admin"), self.person("analyst"), self.person("viewer"))[1:]
        c = self.co("Bright Air", city="Austin", state="TX", category="plumbing", website="https://bright.test")
        self.db.snap(c, "_site", None, raw=FACTS, source="website")
        for path in ("/api/calls", "/api/taste", "/api/near", f"/api/near?id={c}", "/api/outreach", f"/api/outreach/fill?id={c}", f"/api/company?id={c}"):
            self.assertEqual(self.req("GET", path, cookie=vic)[0], 200, path)
            self.assertEqual(self.req("GET", path)[0], 401, path)
        for path in ("company/mark", "taste", "outreach/save", "outreach/sent", "outreach/answered", "outreach/discard", "outreach/template"):
            self.assertEqual(self.req("POST", "/api/" + path, {"id": c}, vic)[0], 403, path)
        self.assertEqual(self.req("GET", "/api/calls", cookie=vic)[1]["rows"][0]["site"]["phone"], "(512) 555-0100")
        self.assertEqual(self.req("GET", f"/api/near?id={c}&miles=nan", cookie=vic)[0], 400)
        code, made = self.req("POST", "/api/outreach/save", {"id": c, "kind": "email", "subject": "Hi", "body": "Hello"}, ana)
        self.assertEqual(code, 200)
        self.assertEqual(self.req("POST", "/api/outreach/sent", {"message": made["id"]}, ana)[0], 200)
        self.assertEqual(self.req("POST", "/api/outreach/answered", {"message": made["id"], "answer": "maybe"}, ana)[0], 400)
        self.assertEqual(self.req("POST", "/api/outreach/answered", {"message": made["id"], "answer": "later"}, ana)[0], 200)
        d = self.req("GET", f"/api/company?id={c}", cookie=vic)[1]
        self.assertEqual((d["messages"][0]["answer"], d["messages"][0]["who"], d["site"]["facts"][1]["value"]), ("later", "Analyst", 1978))
        self.assertEqual(self.req("POST", "/api/company/mark", {"id": c, "what": "status=1--", "on": True}, ana)[0], 400)
        self.assertEqual(self.req("POST", "/api/company/mark", {"id": c, "what": "owned", "on": True}, ana)[0], 200)
        self.assertEqual(self.req("GET", "/api/board", cookie=vic)[1]["total"], 0)  # what we own is not a target
        self.assertEqual(self.req("GET", "/api/board?owned=1", cookie=vic)[1]["total"], 1)

    def test_passing_with_a_reason(self):
        _, ana, c = self.person("admin"), self.person("analyst"), self.co("Bright Air")
        self.assertEqual(self.req("POST", "/api/bulk", {"ids": [c], "status": "passed", "reasons": ["too_small", "nonsense"], "note": "2 vans"}, ana)[0], 200)
        d = self.db.one("SELECT * FROM decisions")
        self.assertEqual((d["reasons"], d["note"], d["who"]), ('["too_small"]', "2 vans", "Analyst"))
        self.assertIn("2 vans", json.dumps(self.db.touches(c)))


class CliTests(Case):
    def test_commands(self):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        c = self.co("Bright Air", city="Austin", state="TX", category="plumbing", website="https://bright.test")
        self.db.snap(c, "_site", None, raw=FACTS, source="website")

        def run(*a):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()), mock.patch.object(cli, "_levi", lambda _: self.levi):
                cli.main(list(a))
            return out.getvalue()
        self.assertIn("Bright Air", run("calls"))
        self.assertIn("since 1978", run("outreach", "Bright Air", "--save", "--sender", "Ana"))
        self.assertIn("no. 1", run("sent"))
        run("sent", "1")
        run("sent", "1", "--answer", "interested")
        self.assertIn("1 answered", run("sent"))
        self.assertIn("plumbing", run("near", "Bright Air").lower())
        run("own", "Bright Air")
        self.assertEqual(self.db.company(c)["owned"], 1)
        run("status", "Bright Air", "passed", "--why", "too_small")
        self.assertIn("decisions to learn from", run("taste"))


if __name__ == "__main__":
    unittest.main()
