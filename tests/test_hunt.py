"""The whole search in one step, what a real search in Texas once got wrong, and sales an assistant reports. No network."""
import csv
import io
import json
from unittest import mock

from levi import cli, hunt, mcp, reader
from levi import directory as D
from levi import owner as OW
from tests import test_directory as TD
from tests.test_directory import loan
from tests.test_features import Case
from tests.test_app import ServerCase
from tests import test_owner as TO  # as a module, so its tests do not run twice

LONG = "<p>We keep Texas homes comfortable all year round.</p>" * 12


def web(pages):
    return mock.Mock(get=lambda u, **k: (200, pages[u]) if u in pages else (404, ""), reached=lambda: 0, landed=lambda u: None, stop=None)


class ReaderFixes(Case):
    def facts(self, html, name="Bright Air"):
        return {f["kind"]: f for f in reader.facts([("https://x.test/", f"<body>{html}</body>")], name)}

    def test_the_regulators_phone_is_not_the_companys(self):
        office = "<p>Regulated by the Texas Department of Licensing and Regulation</p><p>PO Box 12157, Austin, TX 78711</p><a href='tel:18008039202'>1-800-803-9202</a>"
        self.assertEqual(reader.phone(f"<p>Call (903) 555-6531</p>{office}"), "(903) 555-6531")
        self.assertIsNone(reader.phone(office))
        own = "<a href='tel:5125556001'>512-555-6001</a><p>x</p><p>y</p><p>z</p><p>w</p><p>v</p>"
        self.assertEqual(reader.phone(own + "<p>512-555-6001</p><p>Regulated by the Texas Department of Licensing</p>"), "(512) 555-6001", "its own number may stand beside the notice")
        self.assertEqual(reader.phone("<a href='tel:8885550100'>a</a><a href='tel:2145550100'>b</a>"), "(214) 555-0100", "a local number before a free one")

    def test_the_regulators_address_is_not_a_location(self):
        f = self.facts("<p>1 Main St, Tyler, TX 75701</p><p>Texas Department of Licensing and Regulation</p><p>PO Box 12157, Austin, TX 78711</p>")
        self.assertNotIn("locations", f)

    def test_old_and_borrowed_numbers_are_not_facts(self):
        for text, kind in (("By 1988 we had grown to 25 employees.", "team"), ("We are NATE certified; NATE has been in business since 1997.", "since")):
            self.assertNotIn(kind, self.facts(f"<p>{text}</p>"), text)
        self.assertEqual(self.facts("<p>Bright Air has been in business since 1984.</p>")["since"]["value"], 1984)

    def test_a_persons_dates_and_perks_are_not_the_companys(self):
        for text, kind in (("Mike has been married to the same wonderful lady since 1982.", "since"), ("Since 1985, Lennox has been at the forefront of heating.", "since"),
                           ("Mark started plumbing in 1982 with a small company.", "since"), ("He has been a resident here since 1972.", "since"), ("Stevie has been working under the Bright name since 2003.", "since"),
                           ("We have been in business for over 25 years and in 2010 expanded.", "since"), ("I've used them at two different locations.", "locations"),
                           ("YMCA Membership plan", "plans"), ("We are always looking for ways to serve you better.", "hiring"),
                           ("I’m a fourth generation hereford breeder.", "generation"), ("I’ve had good experiences with this locally owned company.", "family"),
                           ("Our journey from a local family-owned business to a leading contractor.", "family"), ("David, Jr. started in 1983, followed by Vince.", "since"), ("We have taken our pets there since 1996.", "since"),
                           ("Since 2007, he’s lectured internationally on implants.", "since"), ("Always kind since I started going there in 2015.", "since"),
                           ("With an A+ rating from the Better Business Bureau since 1984, and happy customers.", "since"), ("Voted best of the valley since 2012.", "since"),
                           ("Best Employer (1–100 employees) in the county.", "team"), ("Colorado Division of Insurance", "group"),
                           ("I have been a part of the Packard family since grade school.", "group"), ("By decade’s end: about 20 employees and a branded fleet.", "team")):
            self.assertNotIn(kind, self.facts(f"<p>{text}</p>"), text)
        self.assertEqual(self.facts("<p>I started this company in 1987.</p>")["since"]["value"], 1987)
        self.assertEqual(self.facts("<p>H&I Automotive has 45 employees.</p>")["team"]["value"], 45)
        self.assertEqual(self.facts("<p>Joe started his own plumbing company in 1987.</p><p>Bright Air started in 1987.</p>")["since"]["value"], 1987)

    def test_the_phone_may_be_on_the_contact_page(self):
        pages = {"https://x.test/": '<a href="/contact">Contact</a>' + LONG, "https://x.test/contact": "<p>Call 512-555-0100</p>"}
        self.assertEqual(reader.read(web(pages), "https://x.test", "Bright Air")["phone"], "(512) 555-0100")

    def test_two_records_with_one_website(self):
        a, b = self.co("Bright Air", website="https://x.test"), self.co("Bright Air and Heat")
        self.db.write("UPDATE companies SET website='https://www.x.test/' WHERE id=?", b)  # found later, by the website finder
        for i in (a, b, self.co("One", website="https://facebook.com/one"), self.co("Two", website="https://facebook.com/two")):
            self.db.snap(i, "_site", None, raw={"facts": [], "pages": [], "phone": None}, source="website")
        got = reader.call_list(self.levi)
        self.assertEqual([(r["name"], r["also"]) for r in got], [("Bright Air", ["Bright Air and Heat"]), ("One", []), ("Two", [])])
        self.db.write("UPDATE companies SET no_contact=1 WHERE id=?", b)
        self.assertEqual([r["name"] for r in reader.call_list(self.levi)], ["One", "Two"], "asking to be left alone counts for both")

    def test_a_group_named_in_the_footer(self):
        f = self.facts("<p>© 2025 Bright Air | A Fidelity Building Services Group Company | Website</p>")
        self.assertEqual(f["group"]["value"], "Fidelity Building Services Group")
        self.assertNotIn("group", self.facts("<p>Bright Air | A Bright Air Group Company</p>"))


class OwnerFixes(TO.OwnerCase):
    def test_a_namesake_in_another_state_is_not_flagged(self):
        self.pages["https://bigtrades.com/brand/dunns"] = "Dunn’s HVAC joined Big Trades Group in 2024. It serves Anniston, Alabama."
        self.assertEqual(self.check(self.co("Dunns HVAC", city="Austin", state="TX"))["verdict"], "none")
        self.assertEqual(self.check(self.co("Dunn's HVAC", city="Anniston", state="AL"))["verdict"], "sold")

    def test_a_town_its_own_site_names_is_enough(self):
        self.pages["https://news.com/r/1"] = "Big Trades Group has acquired Nick's Plumbing of League City, Texas."
        self.pages["https://nicks.test/"] = "<p>Nick's Plumbing, Dickinson TX. Serving League City and Friendswood.</p>" + LONG
        self.assertEqual(self.check(self.co("Nick's Plumbing", website="nicks.test", city="Dickinson", state="TX"))["verdict"], "sold")

    def test_a_link_that_spells_the_name(self):
        self.pages["https://bigtrades.com/brands"] += '<a href="https://infinitycontractors.com">x</a>'
        got = self.check(self.co("Infinity Contractors International", city="Fort Worth", state="TX"))
        self.assertEqual((got["verdict"], "spells this name" in got["evidence"][0]["says"]), ("possible", True))
        self.assertEqual(self.check(self.co("Infinity Roofing", city="Waco", state="TX"))["verdict"], "none")

    def test_a_list_of_towns_or_another_company_is_not_the_name(self):
        self.pages["https://bigtrades.com/brands"] += """<h3>Fort Myers, Cape Coral and Naples</h3><h3>Certified Quiet Harbor</h3>
            <a href="https://calmbay.com">Calm Bay Heating</a>"""
        self.pages["https://calmbay.com"] = "Calm Bay Heating serves Tampa, Florida."
        for name, city in (("Cape Coral Plumbing", "Fort Myers"), ("Quiet Harbor Services", "Miami"), ("Calm Bay Services", "Miami")):
            self.assertEqual(self.check(self.co(name, city=city, state="FL", website=name.split()[0].lower() + "-fl.test"))["verdict"], "none", name)
        self.assertEqual(self.check(self.co("Calm Bay Air", city="Tampa", state="FL", website="calm-fl.test"))["verdict"], "possible", "same town: a person should look")

    def test_a_region_alone_is_not_a_name(self):
        self.assertEqual(OW.phrase("New England Veterinary Specialists"), " new england veterinary specialists ")
        for generic in ("Texas Air", "Animal Clinic", "Veterinary Care & Specialty Group"):
            self.assertIsNone(OW.phrase(generic), generic)

    def test_an_address_that_opens_another_company(self):
        vive = {"name": "Vive", "domain": "vive.test", "links": {}, "labels": []}
        old = {"from": "elmauto.test", "to": "https://www.vive.test/shop", "title": "Vive"}
        row = {"name": "Elm Auto Body", "website": None, "city": None, "state": None, "profile": json.dumps({"old_site": old})}
        self.assertEqual([(e["buyer"], e["sure"]) for e in OW.moved(web({}), row, [vive])], [("Vive", True)])
        self.assertEqual([(e["buyer"], e["sure"]) for e in OW.moved(web({}), row, [])], [("vive.test", False)])
        self.assertEqual(OW.moved(web({}), row | {"name": "Vive Collision"}, [vive]), [])
        self.assertEqual(OW.moved(web({}), {"name": "PPX", "website": None, "profile": json.dumps({"old_site": {"from": "ppx.test", "to": "https://plumbersbyppx.test/"}})}, []), [], "its own second address")
        http = web({"https://elmauto.test/": "Vive repairs cars"})
        http.landed = lambda u: "https://vive.test/"
        self.assertTrue(OW.moved(http, row | {"website": "https://elmauto.test", "profile": "{}"}, [vive]))
        self.assertEqual(OW.moved(web({"https://elmauto.test/": "x"}), row | {"website": "https://elmauto.test", "profile": "{}"}, [vive]), [])

    def test_a_phrase_in_a_sentence_is_not_a_company(self):
        big = {"name": "Big Trades", "domain": "bigtrades.com", "links": {"jeffsauto.com": "https://bigtrades.com/", "infinitycontractors.com": "https://bigtrades.com/"},
               "labels": [("A national leader in home services", None, "u"), ("Documented roof check with a photo report", None, "u"), ("skywalker roofing", None, "u")]}
        hit = lambda name: OW.match({"name": name, "website": None, "city": None, "state": None}, big)  # noqa: E731
        for name in ("Leader", "Roof Check", "Jeffs Auto Glass"):
            self.assertIsNone(hit(name), name)
        for name in ("Skywalker Roofing", "Infinity Contractors International"):
            self.assertTrue(hit(name), name)

    def test_the_small_print_names_the_owner(self):
        nva = {"name": "Big Vets", "domain": "bigvets.com", "signs": ["Big Vets (“BV”"], "links": {}, "labels": [], "silent": []}
        def look(home, legal="", name="Elm Animal Hospital"):
            pages = {"https://elm.test/": f'<p>{home}</p><a href="/privacy">Privacy</a>' + LONG, "https://elm.test/privacy": f"<p>{legal}</p>"}
            found, _ = OW.own_site(web(pages), {"name": name, "website": "https://elm.test", "city": None, "state": None}, [nva])
            return [(e["buyer"], e["sure"]) for e in found]
        self.assertEqual(look("Family-owned", 'Big Vets ("BV", "we", "our") respects your privacy'), [("Big Vets", True)])
        self.assertEqual(look("Family-owned", '<a href="https://careers.bigvets.com/jobs">Jobs</a>'), [("Big Vets", True)])
        self.assertEqual(look("Family-owned", "Elm Inc. and our parent company Arco Holdco, Inc. (“Arco”, and together, “we”)"), [("Arco Holdco, Inc", False)])
        self.assertEqual(look("Family-owned", 'This policy says how Oak Veterinary Partners, LLC ("OVP," "we," or "us") uses data'), [("Oak Veterinary Partners, LLC", False)])
        self.assertEqual(look("Elm is proud to be part of AIR Control Concepts, a leading network"), [("AIR Control Concepts", False)])
        self.assertEqual(look("Part of the Exigent Works network of companies."), [("Exigent Works", False)])
        for harmless in ("We're proud to be part of The Good Contractors List (TGCL)", "We're proud to be part of the WaterCare family of dealers", "proud to be part of the Olathe community",
                         "proud to be a part of the Austin Chamber of Commerce", "proud to be part of the Elm Animal family"):
            self.assertEqual(look(harmless), [], harmless)
        self.assertEqual(look("Family-owned", "Elm Hospital, a PRQ Pets Company, (“we,” “us,” or “our”) respects you"), [("PRQ Pets Company", False)])
        for own in ("Plumbing Corp (“we,” “us”)", "a Delaware Corporation (“we”, “us”)", 'Elm Animal Hospital, Inc. ("we," "us")', 'Privacy Policy Elm Vets ("we," "us")', 'the Company ("we", "us")', "HubSpot (when you submit a form, so we can reply)", "Health Insurance (we pay 80%)"):
            self.assertEqual(look("Family-owned", own), [], own)
        self.assertEqual(look("For emergencies go to Big Vets"), [], "a referral is not ownership")

    def test_suppliers_on_the_list_are_not_owned_and_a_note_is_shown(self):
        self.pages["https://bigtrades.com/brands"] += '<a href="https://supplier.test">Supplier Works</a>'
        with TO.mock.patch.object(OW, "buyers", lambda *a: [dict(TO.BUYER, domain="bigtrades.com", ignore=["supplier.test"], note="the owner may keep a share")]):
            self.assertEqual(self.check(self.co("Supplier Works", website="supplier.test"))["verdict"], "none")
            self.assertIn("the owner may keep a share", OW.lines(self.check(self.co("Acme Heating", website="acmeheating.com")))[0])

    def test_its_own_footer_is_a_claim(self):
        self.pages["https://lane.test/"] = "<p>James Lane | A Northwind Services Group Company | 2025</p>" + LONG
        got = self.check(self.co("James Lane", website="lane.test"))
        self.assertEqual((got["verdict"], got["evidence"][0]["buyer"]), ("possible", "Northwind Services Group"))
        self.assertNotIn("Same name only", OW.lines(got)[0])

    def test_possibly_sold_comes_last_with_its_link(self):
        a, b = self.co("Dunns HVAC", website="dunns-tx.com"), self.co("Quiet Air", website="quiet.test")
        for i, points in ((a, 3), (b, 0)):
            self.db.snap(i, "_site", None, raw={"facts": [{"kind": "family", "text": "Says it is family owned", "value": "f", "quote": "=1+1", "url": "https://q.test"}][:points],
                                                "pages": [], "phone": None}, source="website")
        self.assertEqual(self.check(a)["verdict"], "possible")
        got = reader.call_list(self.levi)
        self.assertEqual([r["name"] for r in got], ["Quiet Air", "Dunns HVAC"])
        self.assertEqual(got[1]["warning"], "Possibly sold")
        self.assertIn("POSSIBLY SOLD to Big Trades Group", reader.calls_text(got))
        rows = list(csv.DictReader(io.StringIO(reader.calls_csv(got))))
        self.assertIn("https://bigtrades.com/brand/dunns", rows[1]["check first"])


class ReportedSales(TO.OwnerCase):
    def tool(self, name, **a):
        r = mcp.Server(self.levi).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": a}})["result"]
        return r["content"][0]["text"], bool(r.get("isError"))

    def test_only_a_proven_quote_marks_it_sold(self):
        cid = self.co("Acme Cooling", website="acmecooling.test", city="Waco", state="TX")
        self.pages["https://paper.com/a"] = "Royal House Partners has acquired Acme Cooling of Waco, Texas."
        said, _ = self.tool("levi_report_sale", company="Acme Cooling", sales=[{"buyer": "Royal House Partners", "url": "https://paper.com/a", "quote": "Royal House Partners acquired Acme Cooling only last year"}])
        self.assertIn("the quote is not on the page", said)
        self.assertEqual(self.db.latest_signals(cid)["_owner"]["verdict"], "possible")
        said, _ = self.tool("levi_report_sale", company="Acme Cooling", sales=[{"buyer": "Royal House Partners", "url": "https://paper.com/a", "quote": "Royal House Partners has acquired Acme Cooling of Waco, Texas."}])
        self.assertIn("already sold", said)
        self.assertEqual(self.check(cid)["verdict"], "sold", "a later free check keeps it")
        self.assertIn("looked for a past sale", json.dumps(self.db.all("SELECT * FROM audit")))

    def test_a_namesake_elsewhere_is_not_proof(self):
        self.co("Mission Plumbing", city="San Antonio", state="TX")
        self.pages["https://paper.com/m"] = "Big Trades Group has acquired Mission Plumbing of Kansas City, Missouri. " + "x " * 400 + " Offices in San Antonio."
        said, _ = self.tool("levi_report_sale", company="Mission Plumbing", sales=[{"buyer": "Big Trades Group", "url": "https://paper.com/m", "quote": "Big Trades Group has acquired Mission Plumbing of Kansas City, Missouri."}])
        self.assertIn("in another state", said)

    def test_finding_nothing_is_recorded_but_never_called_independent(self):
        cid = self.co("Acme Cooling")
        said, _ = self.tool("levi_report_sale", company="Acme Cooling", sales=[])
        self.assertIn("searched the web on", said)
        self.assertIn("does not prove it is independent", said)
        self.assertIn("searched the web on", OW.lines(self.check(cid))[-1])


class HuntCase(TD.DirectoryCase):
    LOANS = [loan("BRIGHT AIR LLC"), loan("CLEAR PIPES INC", 45, 520_000), loan("LONE STAR FIRE SPRINKLER", 45, 520_000), loan("SMITH AND SONS", 40, 510_000),
             loan("TINY AIR", 9, 151_000), loan("HUGE AIR", 480, 9_000_000), loan("CHAIN AIR", 40, 500_000, FranchiseName="ONE HOUR"), loan("BRIGHT AIR LLC", 40, 500_000, state="OK", city="TULSA", zip5="74103")]

    def setUp(self):
        super().setUp()
        D.build(self.tmp, self.sba(self.LOANS))
        self.home = "<title>Bright Air</title><p>Bright Air, 1 Main St, Austin, TX 78701. Family owned and operated since 1978. (512) 555-0100</p>" + LONG

    def params(self, **k):
        return {"industry": "hvac", "state": "TX", "min_revenue": 5_000_000, "max_revenue": 20_000_000} | k


class HuntTests(HuntCase):
    def test_choose_uses_the_middle_the_trade_and_the_state(self):
        r = hunt.choose(self.levi, self.params())
        self.assertEqual({x["name"] for x in r["rows"]}, {"Bright Air", "Smith and Sons"})
        self.assertEqual((r["other_trade"], r["thesis"]), (2, "hvac tx"))
        for x in r["rows"]:
            self.assertTrue(5e6 <= (x["low"] + x["high"]) / 2 <= 20e6)
        self.assertEqual(len(hunt.choose(self.levi, self.params(industry="238220"))["rows"]), 4)
        self.assertIn("Clear Pipes", {x["name"] for x in hunt.choose(self.levi, self.params(industry="plumbing"))["rows"]})
        self.assertEqual(hunt.choose(self.levi, self.params(top=1))["more"], 1)
        self.assertIn("Chain Air", {x["name"] for x in hunt.choose(self.levi, self.params(franchisees=True))["rows"]})
        self.assertEqual(self.db.companies(), [])
        for bad in ({"state": ""}, {"state": "XX"}, {"industry": "zzzz"}, {"only": "roofs"}):
            with self.assertRaises(ValueError):
                hunt.choose(self.levi, self.params(**bad))

    def test_the_whole_search(self):
        self.levi.http = web({"https://www.brightair.com/": self.home})
        r = hunt.run(self.levi, self.params())
        self.assertEqual((r["added"], [c["name"] for c in r["calls"]]), (2, ["Bright Air"]))
        said = hunt.to_text(r)
        for part in ("(512) 555-0100", "2020-21", "does not mean independent", "2 left out because their name shows another trade"):
            self.assertIn(part, said)
        again = hunt.run(self.levi, self.params())
        self.assertEqual((again["added"], len(again["ids"])), (0, 2), "a second run adds nobody twice")
        self.assertIn("No company matches", hunt.to_text(hunt.run(self.levi, self.params(min_revenue=9e8, max_revenue=9.1e8))))

    def test_command_line_plan_and_spreadsheet(self):
        out, levi = io.StringIO(), self.levi
        levi.http = web({"https://www.brightair.com/": self.home})
        with mock.patch.object(cli, "_levi", lambda a: levi), mock.patch("sys.stdout", out):
            cli.main(["hunt", "hvac", "--state", "TX", "--min-revenue", "5e6", "--max-revenue", "2e7", "--plan"])
            self.assertEqual(self.db.companies(), [])
            cli.main(["hunt", "hvac", "--state", "TX", "--min-revenue", "5e6", "--max-revenue", "2e7", "--csv", str(self.tmp / "a.csv")])
            cli.main(["calls", "--csv", str(self.tmp / "b.csv")])
        self.assertIn("Nothing was saved", out.getvalue())
        self.assertEqual((self.tmp / "a.csv").read_text(), (self.tmp / "b.csv").read_text())
        self.assertIn("Bright Air", (self.tmp / "a.csv").read_text())


class HuntWeb(ServerCase, HuntCase):
    public = "https://levi.fund.test"

    def test_as_a_job_and_as_a_download(self):
        self.person("admin")
        viewer, analyst = self.person("viewer"), self.person("analyst")
        ask = {"kind": "hunt", "params": self.params()}
        self.assertEqual(self.req("POST", "/api/jobs/add", ask, viewer)[0], 403)
        self.assertEqual(self.req("POST", "/api/jobs/add", {"kind": "hunt", "params": {"industry": "hvac"}}, analyst)[0], 400)
        self.assertEqual(self.req("POST", "/api/jobs/add", ask, analyst)[0], 200)
        c = self.co("=Evil Air", website="https://evil.test")
        self.db.snap(c, "_site", None, raw={"facts": [], "pages": [], "phone": None}, source="website")
        code, body = self.req("GET", "/api/calls/export", cookie=viewer)[:2]
        self.assertEqual(code, 200)
        self.assertNotIn(",=Evil", body if isinstance(body, str) else str(body))


