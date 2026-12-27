"""The printed page: only stored facts, escaped, one page however much there is, and honest about what is missing."""
import io
import os
import re
import time
from contextlib import redirect_stdout
from html import unescape
from html.parser import HTMLParser
from unittest import mock

from levi import brief, cli
from tests.test_app import ServerCase
from tests.test_features import Case

DOL = "https://www.dol.gov/plans"
PLAN = {"then": 61, "then_year": 2020, "now": 40, "now_year": time.localtime().tm_year - 1, "phone": "(254) 555-0142", "url": DOL, "status": "filed", "as": None}


def words(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html.split("<body>")[1])).split())


class Company:
    def company(self, name="Waco Comfort", site=(), sale=None, plan=None, **more):
        more = {"website": f"https://{name.split()[0].lower()}.example"} | more
        cid = self.levi.db.upsert_company({"name": name, "city": "Waco", "state": "TX", "category": "plumbing", "thesis": "adhoc", "profile": {"plan": plan} if plan else {}} | more)
        if site is not None:
            self.levi.db.snap(cid, "_site", None, raw={"facts": list(site), "pages": [], "phone": "(254) 555-0100", "ts": time.time()}, source="website")
        if sale is not None:
            self.levi.db.snap(cid, "_owner", None, raw={"verdict": sale[0], "evidence": sale[1], "claim": None, "checked": {"buyers": 67, "of": 68, "own_site": True}, "ts": time.time()}, source="owner")
        self.levi.score_company(cid)
        return cid


def fact(kind="family", text="Says it is family owned", value="family owned", quote="Family owned since 1978", url="https://waco.example/about"):
    return {"kind": kind, "text": text, "value": value, "quote": quote, "url": url}


class BriefTests(Company, Case):
    def test_every_fact_has_its_numbered_source_and_the_estimate_its_label(self):
        cid = self.company(site=[fact()], sale=("none", []), plan=PLAN, website="waco.example")
        self.levi.db.snap(cid, "_facts", None, raw={"payroll_band": [4e6, 2e7], "payroll_year": 2021, "payroll_from": "loan", "plan": PLAN}, source="sba")
        self.levi.score_company(cid)
        html = brief.one(self.levi, cid)
        text = words(html)
        self.assertRegex(text, r"Says it is family owned : “Family owned since 1978” \[1\]")
        self.assertIn('<li>1 <a href="https://waco.example/about"', html)
        self.assertIn(f'href="{DOL}"', html)
        self.assertRegex(text, r"Revenue: \$[\d.]+M to \$[\d.]+M, \d+% confidence. An estimate, not the company's figure. Worked out from: payroll in 2021")
        self.assertIn("EBITDA, industry benchmark:", text)
        self.assertIn("No sale found", text)
        self.assertIn("does not prove it is independent", text)
        self.assertIn("Its staff plan went from 61 people in 2020 to 40", text)
        self.assertIn("(254) 555-0100 (from its website)", text)
        self.assertNotIn("Check first", text)

    def test_hostile_text_and_links_stay_text(self):
        bad = '<script>alert(1)</script>"\' onload=x \u202egnp.exe'
        cid = self.company(name=bad, website="javascript:alert(1)//x.com", site=[fact(quote=bad, url="javascript:alert(2)"), fact("since", "In business since 1978", 1978, "x", 'https://ok.example/"onmouseover="y')],
                           sale=("possible", [{"kind": "name only", "buyer": bad, "backing": bad, "url": "data:text/html,<script>", "says": bad, "sure": False}]), category="<img src=x onerror=y>")
        self.levi.db.add_touch(cid, "note", "<iframe src=//evil>", None, bad)
        html = brief.one(self.levi, cid)
        found = []
        reader = HTMLParser()
        reader.handle_starttag = lambda tag, attrs: found.append((tag, dict(attrs)))
        reader.feed(html)
        self.assertLessEqual({t for t, _ in found}, set("html head meta title style body p div span h1 h2 ul ol li b a section".split()))
        self.assertLessEqual({k for _, attrs in found for k in attrs}, {"lang", "charset", "http-equiv", "content", "name", "class", "href", "target", "rel"})
        self.assertEqual([a["href"] for t, a in found if t == "a" and not a["href"].startswith("https://")], [])
        self.assertIn("&lt;script&gt;alert(1)", html)
        self.assertNotIn("\u202e", html)
        self.assertNotRegex(brief.CSS, r"url\(|@import")

    def test_almost_nothing_known(self):
        cid = self.levi.db.upsert_company({"name": "Bare Co"})  # never scored, read or checked
        text = words(brief.one(self.levi, cid))
        for said in ("Levi knows no website for it", "Not checked for a past sale yet", "How many people work there", "Its phone number", "Levi has nothing to estimate it from", "Not scored"):
            self.assertIn(said, text)
        for section in ("What happened", "Your last notes", "Sources", "Check first", "EBITDA", "None", "n/a"):
            self.assertNotIn(section, text)

    def test_warnings_stand_first(self):
        sold = {"kind": "brand list", "buyer": "Big Buyer", "backing": "Fund LP", "url": "https://buyer.example/", "says": "Big Buyer lists it", "sure": True}
        stopped = PLAN | {"status": "ended", "now": None, "now_year": None, "phone": None, "gone_by": 2024}
        cid = self.company(site=[fact("group", "May belong to Acme Group", "Acme Group", "an Acme Group company")], sale=("sold", [sold]), plan=stopped)
        text = words(brief.one(self.levi, cid))
        top = text[:text.index("Revenue, estimated")]
        for said in ("Check first", "Already sold. Big Buyer (owned by Fund LP): Big Buyer lists it.", "May belong to Acme Group", "was filed for 2020 and no longer by 2024"):
            self.assertIn(said, top)
        self.assertIn("Why did its staff plan stop between 2020 and 2024: a sale, a closure, or a change of plan?", text)
        self.assertNotIn("Not proven", text)
        maybe = self.company(name="Maybe Co", sale=("possible", [sold | {"sure": False, "kind": "name only"}]))
        text = words(brief.one(self.levi, maybe))
        self.assertIn("Possibly sold. Check before you call.", text)
        self.assertIn("Not proven: it may be another company of that name", text)

    def test_a_company_that_wants_no_contact_gets_no_phone_and_no_questions(self):
        cid = self.company()
        self.levi.db.write("UPDATE companies SET no_contact=1 WHERE id=?", cid)
        text = words(brief.one(self.levi, cid))
        self.assertIn("Do not contact", text)
        self.assertNotIn("555-0100", text)
        self.assertNotIn("Ask them", text)

    def test_unconfirmed_facts_are_only_named_as_unconfirmed(self):
        cid = self.company()
        item = {"field": "review_count", "value": 9, "quote": "nine reviews", "url": "https://press.example/a", "as_of": None}
        self.levi.db.snap(cid, "_checked", None, raw={"added": {}, "held": {"review_count": item | {"why": "the page does not name the company"}}}, source="web")
        text = words(brief.one(self.levi, cid))
        self.assertIn("Not confirmed: review count: 9. The page does not name the company.", text)
        self.assertLess(text.index("Not known"), text.index("review count: 9"))

    def test_too_much_is_left_out_with_a_note_and_never_a_warning(self):
        long = "Wide words WWWW of the family owned heating and plumbing company that go on " * 9
        cid = self.company(name="W" * 300, site=[fact(k, long, 1, long, f"https://waco.example/{k}/" + "a-" * 120) for k in ("family", "since", "locations", "team", "hiring", "plans", "award", "group")],
                           sale=("possible", [{"kind": "name only", "buyer": long, "backing": long, "url": f"https://b.example/{i}" + "x" * 300, "says": long, "sure": False} for i in range(6)]), plan=PLAN)
        for i in range(12):
            self.levi.db.add_touch(cid, "call", long, time.time(), long)
            self.levi.db.add_event(cid, "expansion", f"{i} {long}", f"https://news.example/{i}")
        b = brief.facts(self.levi, cid)
        self.assertGreater(brief._tall(b), brief.HIGH)
        fitted = brief.fit(b)
        self.assertLessEqual(brief._tall(fitted), brief.HIGH)
        text = words(brief.one(self.levi, cid))
        self.assertRegex(text, r"Left out to fit one page: .*events")
        self.assertIn("Possibly sold. Check before you call.", text)
        self.assertGreaterEqual(len(fitted["first"]), 2)
        sources = re.findall(r"<li>(\d+) <a", brief.page(b))
        self.assertEqual({int(n) for n in re.findall(r">\[(\d+)\]</a>", brief.page(b))}, {int(n) for n in sources})  # none cited that is not listed, none listed for something left out

    def test_the_widths_of_the_letters(self):
        self.assertEqual(len(brief.ARIAL), 95)
        self.assertAlmostEqual(brief._wide("Hi", 10), (722 + 222) / 1000 * 10 * 25.4 / 72)
        self.assertEqual(brief._rows(["word " * 3], 1000), 1)
        self.assertGreater(brief._rows(["x" * 500], 50), 10)
        self.assertLessEqual(brief._wide(brief._cut("W" * 80, 40, 8), 8), 40)

    def test_pack_follows_the_call_list(self):
        from levi import reader
        self.company("Plain Co", site=[])
        self.company("Family Co", site=[fact()])
        self.company("Maybe Co", site=[fact()], sale=("possible", [{"kind": "name only", "buyer": "Big Buyer", "backing": "", "url": "https://b.example/", "says": "x", "sure": False}]))
        self.levi.db.add_touch(self.company("Noted Co", site=[]), "call", "Left a message")
        order = [r["name"] for r in reader.call_list(self.levi)]
        html, n = brief.pack(self.levi, 3)
        self.assertEqual((n, html.count('class="page"')), (3, 4))
        self.assertEqual(re.findall(r"<h1>(.*?)</h1>", html), ["Call pack", *order[:3]])
        html, n = brief.pack(self.levi, 40)
        self.assertEqual(n, len(order))
        self.assertIn("<b>Possibly sold to Big Buyer</b>", html)
        self.assertIn("Left a message", html)
        self.assertNotIn("Left a message", brief.pack(self.levi, 40, notes=False)[0])
        for wrong in (0, 41):
            with self.assertRaises(ValueError):
                brief.pack(self.levi, wrong)
        with self.assertRaises(ValueError):
            brief.pack(self.levi, 5, "nobody-here")

    def test_command_line(self):
        self.company()
        out = self.levi.s.home / "b.html"
        with mock.patch.object(cli, "_levi", lambda a: self.levi), redirect_stdout(io.StringIO()) as said:
            cli.main(["brief", "Waco Comfort", "-o", str(out)])
            self.assertIn("<h1>Waco Comfort</h1>", out.read_text(encoding="utf-8"))
            cli.main(["brief", "--calls", "5", "--out", str(out)])
            self.assertIn("<h1>Call pack</h1>", out.read_text(encoding="utf-8"))
            self.assertIn("1 company", said.getvalue())
            for wrong in (["brief"], ["brief", "Waco Comfort", "--calls", "3"], ["brief", "--calls", "0", "-o", os.devnull]):
                with self.assertRaises(SystemExit):
                    cli.main(wrong)


class BriefPageTests(Company, ServerCase):
    def test_served_with_its_own_rules_and_only_to_people_who_may_look(self):
        cid = self.company(site=[fact()])
        for path in (f"/api/brief?id={cid}", "/api/brief/pack?calls=5"):
            code, html = self.req("GET", path)
            self.assertEqual(code, 200)
            self.assertIn(b"Waco Comfort", html)
            rules = self.head["Content-Security-Policy"]
            self.assertIn("default-src 'none'; style-src 'sha256-", rules)
            self.assertIn("frame-ancestors 'none'", rules)
            self.assertNotRegex(rules, "unsafe|script-src|'self'")
            self.assertEqual((self.head["Cache-Control"], self.head["X-Content-Type-Options"], self.head["Content-Disposition"]), ("no-store", "nosniff", None))
            self.assertTrue(self.head["Content-Type"].startswith("text/html"))
        self.req("GET", "/")
        self.assertIn("style-src 'self'; script-src 'self'", self.head["Content-Security-Policy"])  # the app's own rules are as they were
        self.assertEqual(self.req("GET", "/api/brief?id=999")[0], 400)
        self.assertEqual(self.req("GET", "/api/brief/pack?calls=500")[0], 400)
        self.api.auth.add_user("ana@fund.test", "Ana", "admin")
        for path in (f"/api/brief?id={cid}", "/api/brief/pack"):
            code, answer = self.req("GET", path)
            self.assertEqual(code, 401)
            self.assertNotIn("Waco", str(answer))

    def test_the_hash_is_of_the_style_that_is_sent(self):
        import base64
        import hashlib
        html = self.req("GET", f"/api/brief?id={self.company()}")[1].decode()
        style = re.search(r"<style>(.*?)</style>", html, re.S)[1]
        self.assertIn(base64.b64encode(hashlib.sha256(style.encode()).digest()).decode(), self.head["Content-Security-Policy"])
