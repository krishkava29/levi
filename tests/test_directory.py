"""The company directory and the website finder. A few made-up loans stand in for the SBA's file; no network."""
import csv
import io
import sqlite3
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from levi import directory as D
from levi import http as H
from levi import jobs, outreach, reader, sites
from levi import plans as PL
from levi.http import Cancelled
from tests.test_app import ServerCase
from tests.test_features import Case

COLS = ("LoanNumber DateApproved ProcessingMethod BorrowerName BorrowerCity BorrowerState BorrowerZip FranchiseName ProjectCity ProjectState ProjectZip NAICSCode "
        "Race Gender Veteran JobsReported CurrentApprovalAmount BusinessType NonProfit").split()


def loan(name, jobs=40, amount=500_000, city="AUSTIN", state="TX", zip5="78701", naics="238220", method="PPP", kind="Corporation", **kw):
    return {"LoanNumber": "9547507704", "ProcessingMethod": method, "BorrowerName": name, "ProjectCity": city, "ProjectState": state, "ProjectZip": zip5 + "-1234",
            "NAICSCode": naics, "JobsReported": jobs, "CurrentApprovalAmount": amount, "BusinessType": kind, "Race": "Unanswered-R", "Gender": "Female Owned",
            "Veteran": "Veteran-V", "FranchiseName": ""} | kw


LOANS = [loan("BRIGHT AIR LLC"), loan("BRIGHT AIR, L.L.C.", 55, 480_000, method="PPS"),
         loan("HOLDINGS OF SMITH INC DBA CLEAR PIPES", 80, 900_000, city="DALLAS", zip5="75201"),
         loan("BRIGHT AIR LLC", 20, 200_000, city="TULSA", state="OK", zip5="74103"),
         loan("JANE DOE", 1, 160_000, kind="Sole Proprietorship"), loan("GOOD CAUSE", kind="Non-Profit Organization"), loan("KIND WORKS", NonProfit="Y"),
         loan("BIG &AMP; TALL MACHINING CO", 400, 10_000_000, naics="332710", state="OH", city="AKRON", zip5="44301"),
         loan("TYPO HEATING", 500, 200_000), loan("TACO PLACE", 60, 700_000, naics="722511", method="PPS", FranchiseName="TACO KING"),
         loan("CAF\xc9 AZUL", 25, 300_000, naics="722515"), loan("OLD CODE CO", naics="999990"), loan("FAR AWAY", state="XX")]


class DirectoryCase(Case):
    def sba(self, loans=LOANS):
        f = io.StringIO()
        w = csv.DictWriter(f, COLS, restval="")
        w.writeheader()
        w.writerows(loans)
        p = self.tmp / "loans.csv"
        p.write_bytes(f.getvalue().encode("latin-1"))
        return p

    def load(self):
        return D.build(self.tmp, self.sba())

    def find(self, **q):
        return {r["name"] + "/" + r["state"]: r for r in D.search(self.tmp, D.clean(q))["rows"]}


class PlanTests(DirectoryCase):
    """Newer head counts from staff plan filings: small made-up files in the Department of Labor's format."""

    def file(self, form, year, plans):
        name, dba, city, state, zip5, ein, kind, one, end, start, last, period, phone, code = PL.FORMS[form]
        p = self.tmp / f"{form}_{year}.zip"
        cols = [name, dba, city, state, zip5, ein, kind, end, start, last, period, phone, code, "SF_ADMIN_SIGNED_NAME"]
        f = io.StringIO()
        w = csv.writer(f)
        w.writerow(cols)
        for x in plans:
            x = {"dba": "", "city": "AUSTIN", "state": "TX", "zip": "787021234", "kind": one, "people": 40, "start": 0, "last": "0", "year": year, "phone": "", "code": ""} | x
            w.writerow([x["name"], x["dba"], x["city"], x["state"], x["zip"], x["ein"], x["kind"], x["people"], x["start"], x["last"], f"{x['year']}-12-31", x["phone"], x["code"], "PAT SIGNER"])
        with zipfile.ZipFile(p, "w") as z:
            z.writestr(f"{form.lower()}.csv", f.getvalue())
            z.writestr("layout.txt", "x")
        return p, form, year == PL.THEN

    def plans(self, then, now, large=()):
        return PL.build(self.tmp, [self.file("F_5500_SF", 2020, then), self.file("F_5500_SF", 2025, now), self.file("F_5500", 2025, large)])

    def look(self, name, state="TX", zip5="78701", city="Austin"):
        c = PL._open(self.tmp)
        try:
            return PL.look(c, name, state, zip5, city)
        finally:
            c.close()

    def test_then_and_now(self):
        a = self.plans([{"name": "BRIGHT AIR, L.L.C.", "ein": "111111111"}],
                       [{"name": "BRIGHT AIR LLC", "ein": "111111111", "people": 70}, {"name": "BRIGHT AIR LLC", "ein": "111111111", "people": 90, "year": 2023}],
                       [{"name": "BRIGHT AIR LLC", "ein": "111111111", "people": 105}, {"name": "UNION FUND", "ein": "999999999", "kind": "1"}])
        self.assertEqual((a["firms"], a["newest"]), (1, 2025))
        p = self.look("Bright Air LLC")
        self.assertEqual((p["then"], p["now"], p["now_year"], p["status"], p["as"]), (40, 105, 2025, "filed", None))  # its largest plan of the newest year
        self.assertIsNone(PL.note(p))
        self.assertIn("105 people in its staff plan in 2025, 40 in 2020", PL.words(p))
        self.assertIsNone(self.look("Bright Air LLC", "OK"))
        self.assertIsNone(self.look("Bright Air LLC", zip5="75201", city="Dallas"))
        self.assertIsNone(self.look("Bright Air LLC", zip5=None, city=None))
        self.assertNotIn(b"PAT SIGNER", PL.path(self.tmp).read_bytes())

    def test_a_plan_that_stopped_is_a_reason_to_look_and_nothing_more(self):
        f = "111111111 222222222 333333333 444444444 555555555".split()
        self.plans([{"name": "GONE AIR INC", "ein": f[0]}, {"name": "TINY AIR INC", "ein": f[1], "people": 3}, {"name": "NEW HANDS LLC", "ein": f[2]},
                    {"name": "RENAMED INC", "ein": f[3]}, {"name": "MOVED CO", "ein": f[4]}],
                   [{"name": "NEW HANDS HOLDCO INC", "dba": "NEW HANDS", "ein": "666666666"}, {"name": "OTHER BRAND INC", "ein": f[3]},
                    {"name": "MOVED CO", "ein": "777777777", "city": "EL PASO", "zip": "79901"}])
        gone = self.look("Gone Air Inc")
        self.assertEqual((gone["status"], gone["then"], gone["then_year"], gone["now"]), ("ended", 40, 2020, None))
        self.assertIn("often follows a sale, and also a closure", PL.note(gone))
        self.assertIsNone(self.look("Tiny Air Inc"))
        self.assertEqual(self.look("New Hands LLC")["status"], "new")
        self.assertEqual((self.look("Renamed Inc")["status"], self.look("Renamed Inc")["as"]), ("filed", "OTHER BRAND INC"))
        self.assertIsNone(self.look("Moved Co"))

    def test_a_last_filing_ends_the_plan(self):
        self.plans([{"name": "GONE AIR INC", "ein": "111111111"}], [{"name": "GONE AIR INC", "ein": "111111111", "people": 0, "start": 38, "last": "1"}])
        p = self.look("Gone Air Inc")
        self.assertEqual((p["status"], p["then"], p["then_year"]), ("ended", 38, 2025))
        self.assertIn("for the last time for 2025", PL.note(p))

    def test_it_widens_the_estimate_and_moves_the_call(self):
        self.load()
        self.plans([{"name": "BRIGHT AIR LLC", "ein": "111111111"}, {"name": "OLD NAME LLC DBA CLEAR PIPES", "ein": "222222222", "city": "DALLAS", "zip": "75201"}],
                   [{"name": "BRIGHT AIR LLC", "ein": "111111111", "people": 60}])
        rows = [r for r in D.search(self.tmp, D.clean({"state": "TX"}))["rows"] if r["name"] in ("Bright Air", "Clear Pipes")]
        D.add(self.levi, [r["id"] for r in rows], "hvac")
        fin = lambda n: self.levi.db.latest_signals(self.levi.db.company(n)["id"])["_financials"]["methods"][0]  # noqa: E731
        one = next(r for r in rows if r["name"] == "Bright Air")
        self.assertEqual((fin("Bright Air")["low"], fin("Bright Air")["high"]), (one["low"], one["high"] * 1.5))
        self.assertIn("40 people in 2020 and 60 in 2025", fin("Bright Air")["note"])
        for n in ("Bright Air", "Clear Pipes"):
            cid = self.levi.db.upsert_company({"name": n, "website": f"https://{n.lower().replace(' ', '')}.test/"})
            self.levi.db.snap(cid, "_site", None, raw={"facts": [], "phone": None})
        calls = reader.call_list(self.levi)
        self.assertEqual([r["name"] for r in calls], ["Bright Air", "Clear Pipes"])
        self.assertEqual((calls[1]["warning"], calls[1]["sold"], calls[1]["maybe_sold"]), ("Look first", False, False))
        self.assertIn("Look first: Its staff plan (40 people) was filed for 2020 and no longer by 2024", reader.calls_text(calls))
        self.assertIn("filed for 2020 and no longer by 2024", reader.calls_csv(calls))
        self.assertIn("filed for 2020 and no longer by 2024", " ".join(outreach.hooks(self.levi, calls[1]["id"])["read_first"]))

    def test_a_company_without_a_website_is_called_on_its_filed_number(self):
        f = [str(n) * 9 for n in range(1, 9)]
        self.plans([], [{"name": "PHONE AIR LLC", "ein": f[0], "phone": "5125550142", "people": 57}, {"name": "SOLD AIR LLC", "ein": f[1], "phone": "5125550199"},
                        {"name": "TWIN AIR LLC", "ein": f[2], "phone": "5125550199"}, *({"name": f"SAME AGENT {n} LLC", "ein": f[n], "phone": "8005550111"} for n in range(3, 7)),
                        {"name": "SILENT AIR LLC", "ein": f[7], "phone": "5125550177"}])
        for n in ("Phone Air", "Sold Air", "Twin Air", "Same Agent 3", "Silent Air", "No Plan Air"):
            cid = self.levi.db.upsert_company({"name": n, "city": "Austin", "state": "TX", "website": "https://silentair.test/" if n == "Silent Air" else None})
            self.levi.score_company(cid)
            if n == "Sold Air":
                self.levi.db.snap(cid, "_owner", None, raw={"verdict": "sold", "evidence": []})
            if n == "Silent Air":
                self.levi.db.snap(cid, "_site", None, raw={"facts": [], "phone": None})
        PL.attach(self.levi)
        calls = reader.call_list(self.levi)
        # sold ones are out, and so is a company on the same number; a number that several companies share is nobody's
        self.assertEqual([(r["name"], r["site"]["phone"]) for r in calls], [("Silent Air", "(512) 555-0177"), ("Phone Air", "(512) 555-0142")])
        said = reader.calls_text(calls)
        self.assertIn("No website read: phone from its staff plan filing", said)
        self.assertIn("57 people in its staff plan in 2025 " + PL.PAGE, said)
        self.assertIn("staff plan filing", reader.calls_csv(calls))
        self.assertIn("No website read: check who owns it", reader.calls_csv(calls))

    def test_a_website_about_something_else_is_marked(self):
        text = "Plan your trip. Lodging, trails and lakes for the whole family. " * 10
        ac = "Plumbing, Heating, and Air-Conditioning Contractors"
        self.assertIs(reader.on_trade(text, ac), False)
        self.assertIs(reader.on_trade(text + "HVAC", ac), True)
        self.assertIs(reader.on_trade(text + "We build pools", "Swimming Pool Contractors"), True)
        self.assertIsNone(reader.on_trade("Welcome", ac), "too little text")
        self.assertIsNone(reader.on_trade(text, "Other Services"), "an industry without a word of its own")
        cid = self.levi.db.upsert_company({"name": "Bright Air", "city": "Austin", "state": "TX", "website": "https://bright.test/", "category": ac,
                                           "profile": {"directory": {"legal": "BRIGHT AIR LLC"}}})
        self.levi.score_company(cid)
        with mock.patch.object(self.levi.http, "get", lambda url, **k: (200, "<p>" + text + "</p>") if url == "https://bright.test/" else (404, "")):
            reader.run(self.levi, [self.levi.db.company(cid)])
        r = reader.call_list(self.levi)[0]
        self.assertEqual((r["warning"], r["look_url"]), ("Look first", "https://bright.test/"))
        self.assertIn("never mentions the trade", r["look"])
        self.assertIn("never mentions the trade", outreach.hooks(self.levi, cid)["read_first"][0])

    def test_companies_outside_the_loan_file_join_the_directory(self):
        f = [str(n) * 9 for n in range(1, 9)]
        now = [{"name": "NEW AIR LLC", "ein": f[0], "people": 40, "code": "238220"}, {"name": "BRIGHT AIR LLC", "ein": f[1], "people": 44, "code": "238220"},
               {"name": "WIDE TOOL INC", "ein": f[2], "people": 30, "code": "332700"}, {"name": "SAINT MARK CHURCH", "ein": f[3], "people": 30, "code": "238220"},
               {"name": "TINY AIR LLC", "ein": f[4], "people": 6, "code": "238220"}, {"name": "HVAC BUYER LLC", "ein": f[5], "people": 60, "code": "238220"},
               {"name": "GONE AIR LLC", "ein": f[6], "people": 60, "code": "238220", "last": "1"},
               {"name": "BIG & TALL MACHINING AND TOOLI", "ein": f[7], "people": 60, "code": "332700", "state": "OH", "city": "AKRON"}]
        before = D.build(self.tmp, self.sba([*LOANS, loan("BIG & TALL MACHINING AND TOOLING", state="OH")]))["firms"]
        with mock.patch.object(PL, "ENOUGH", 1):
            self.plans([], now)
        self.assertEqual(D.about(self.tmp)["firms"], before + 2)  # Bright Air is there already; the others are too small, gone, or not for sale
        r = next(x for x in D.search(self.tmp, D.clean({"naics": "238220", "state": "TX"}))["rows"] if x["name"] == "New Air")
        self.assertEqual((r["id"], r["jobs"], r["year"], r["payroll"]), (D.FILED + 111111111, 40, 2025, None))
        self.assertGreater(r["high"], r["low"])
        for cut, whole in (("FACILITY RESPONSE GROUP INCORPOR", "FACILITY RESPONSE GROUP"), ("VESTAL VOLUNTEER EMERGENCY SQUAD, I", "VESTAL VOLUNTEER EMERGENCY SQUAD"), ("NATIONWIDE REFRIGERATION WORKS & AND"[:35], "NATIONWIDE REFRIGERATION WORKS"),
                           ("BIG COMPANY INC", "BIG COMPANY INC")):
            self.assertEqual(PL._whole(cut), whole)
        tools = D.search(self.tmp, D.clean({"naics": "332710"}))["rows"]
        self.assertEqual([x["name"] for x in tools if x["id"] >= D.FILED], ["Wide Tool"], "the filings know machine shops only by a wider code")
        self.assertNotIn("Wide Tool", [x["name"] for x in D.search(self.tmp, D.clean({"naics": "238220"}))["rows"]])
        self.assertIn("* known only from its staff plan filing", D.to_text(D.search(self.tmp, D.clean({"name": "new air"})), D.sizes(self.tmp, D.clean({"name": "new air"}))))
        cid = D.add(self.levi, [r["id"]], "hvac")["added"][0]
        d = self.levi.dossier(cid)
        self.assertTrue(d["profile"]["directory"]["filed"])
        how = next(e for e in self.db.latest_signals(cid)["_financials"]["methods"] if e["method"] == "payroll")
        self.assertIn("people in its 2025 staff plan", how["note"])
        self.assertEqual(how["source"], PL.PAGE)
        with mock.patch.object(PL, "ENOUGH", 1):
            D.build(self.tmp, self.sba([*LOANS, loan("BIG & TALL MACHINING AND TOOLING", state="OH")]))  # loading the loans again keeps them
        self.assertEqual(D.about(self.tmp)["firms"], before + 2)

    def test_and_is_the_same_as_the_sign(self):
        both = [loan("SMITH & SONS AIR INC"), loan("SMITH AND SONS AIR INC.")]
        self.assertEqual(D.build(self.tmp, self.sba([both[0], both[1] | {"ProcessingMethod": "PPS"}]))["firms"], 1)
        c = sqlite3.connect(D.path(self.tmp))  # as an older version stored it
        with c:
            c.execute("INSERT INTO firms SELECT 77, 'Smith and Sons Air', legal, 'SMITH AND SONS AIR', city, state, zip, naics, jobs, payroll, low, high, capped, year, franchise, esop, odd FROM firms")
        c.close()
        self.plans([], [{"name": "SMITH AND SONS AIR INC", "ein": "123456789", "people": 40, "code": "238220"}])
        r = D.search(self.tmp, D.clean({"name": "smith and sons"}))["rows"]
        self.assertEqual([x["name"] for x in r], ["Smith & Sons Air"])
        self.assertEqual(self.look("Smith and Sons Air")["now"], 40)
        cid = self.db.upsert_company({"name": "Smith and Sons Air", "state": "TX"})
        self.assertEqual(D.add(self.levi, [r[0]["id"]], "hvac")["tracked"], [cid])

    def test_the_filed_number_proves_a_website(self):
        page = "Welcome to Bright Air. Call 512.555.0142 today"
        self.assertIsNone(sites.proof(page, "Bright Air", "Austin", "TX", "78701"))
        self.assertIn("(512) 555-0142", sites.proof(page, "Bright Air", "Austin", "TX", "78701", phone="(512) 555-0142"))
        self.assertIsNone(sites.proof(page, "Bright Air", "Austin", "TX", "78701", phone="(512) 555-0143"))
        self.assertIsNone(sites.proof(page, "Dark Water", "Austin", "TX", "78701", own_name=False, phone="(512) 555-0142"))

    def test_download_picks_the_two_newest_years(self):
        got = []
        self.levi.http.get = lambda *a, **k: (200, " ".join(f'href="x/F_5500_SF_{y}_Latest.zip"' for y in (2022, 2024, 2025, 2025)))

        def save(url, dest, log=None):
            got.append(url)
            form, year = dest.stem.rsplit("_", 1)
            self.file(form, int(year), [{"name": "BRIGHT AIR LLC", "ein": "111111111"}])
        self.levi.http.save = save
        self.assertEqual(PL.load(self.levi)["firms"], 1)
        self.assertEqual([u.split("Files/")[1][:4] for u in got], ["2020", "2020", "2024", "2024", "2025", "2025"])
        self.assertEqual(list(self.tmp.glob("*.zip")), [])
        self.levi.http.get = lambda *a, **k: (503, "")
        with self.assertRaises(RuntimeError):
            PL.load(self.levi)

    def test_a_file_that_is_something_else(self):
        p = self.tmp / "x.zip"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("a.csv", "a,b\n1,2\n")
        with self.assertRaises(ValueError):
            PL.build(self.tmp, [(p, "F_5500_SF", False)])
        self.assertIsNone(PL.about(self.tmp))
        self.assertEqual(PL.attach(self.levi), {"matched": [], "ended": []})


class LoadTests(DirectoryCase):
    def test_one_row_per_company_and_payroll_from_the_first_loan(self):
        self.load()
        got = self.find()
        self.assertEqual(set(got), {"Bright Air/TX", "Bright Air/OK", "Clear Pipes/TX", "Big & Tall Machining/OH", "Typo Heating/TX", "Taco Place/TX", "Cafe Azul/TX", "Old Code/TX"})
        a = got["Bright Air/TX"]
        self.assertEqual((a["jobs"], a["payroll"], a["year"], a["city"], a["zip"]), (55, 2_400_000, 2021, "Austin", "78701"))
        self.assertLess(a["low"], 2_400_000 * 3.43)
        self.assertGreater(a["high"], 2_400_000 * 3.43)
        self.assertEqual(got["Taco Place/TX"]["payroll"], 2_400_000)  # a restaurant's second loan was 3.5 months of pay
        self.assertEqual(got["Taco Place/TX"]["franchise"], "Taco King")

    def test_order_of_the_two_loans_does_not_matter(self):
        D.build(self.tmp, self.sba([LOANS[1], LOANS[0]]))
        a = self.find()["Bright Air/TX"]
        self.assertEqual((a["jobs"], a["payroll"]), (55, 2_400_000))

    def test_nothing_personal_is_stored(self):
        self.load()
        raw = D.path(self.tmp).read_bytes()
        for word in (b"Jane", b"JANE", b"Female", b"Veteran", b"Unanswered", b"9547507704"):
            self.assertNotIn(word, raw)
        self.assertEqual(D.path(self.tmp).stat().st_mode & 0o777, 0o600)

    def test_limits_and_typing_errors_are_marked(self):
        self.load()
        got = self.find()
        big, odd = got["Big & Tall Machining/OH"], got["Typo Heating/TX"]
        self.assertTrue(big["capped"])
        self.assertGreater(big["high"] / big["low"], 7)  # at the loan's upper limit payroll may be much higher
        self.assertTrue(odd["odd"])
        self.assertIsNone(got["Old Code/TX"]["low"])

    def test_the_wrong_file_and_a_stop_leave_the_old_directory_alone(self):
        self.load()
        bad = self.tmp / "bad.csv"
        bad.write_text("a,b\n1,2\n")
        with self.assertRaisesRegex(ValueError, "columns are missing"):
            D.build(self.tmp, bad)
        with self.assertRaises(Cancelled):
            D.build(self.tmp, self.sba(), stop=lambda: True)
        self.assertEqual(len(self.find()), 8)
        self.assertFalse(D.path(self.tmp).with_suffix(".new").exists())

    def test_load_finds_the_current_file_and_cleans_up(self):
        url = "https://data.sba.gov/sites/default/files/2026-07/public_150k_plus_260630.csv"
        old = self.tmp / "public_150k_plus_250101.csv.part"
        old.write_text("x")

        def save(u, dest, log=None):
            self.assertEqual(u, url)
            dest.write_bytes(self.sba().read_bytes())
        with mock.patch.object(self.levi.http, "get", return_value=(200, f'<a href="{url}">x</a>')), mock.patch.object(self.levi.http, "save", save):
            self.assertEqual(D.load(self.levi)["firms"], 8)
        self.assertEqual(list(self.tmp.glob("public_150k*")), [])
        with mock.patch.object(self.levi.http, "get", return_value=(200, "moved")), self.assertRaisesRegex(RuntimeError, "did not list"):
            D.load(self.levi)


class SearchTests(DirectoryCase):
    def test_filters(self):
        self.load()
        self.assertEqual(set(self.find(naics="238", state="tx", min_jobs="50", max_jobs="100")), {"Bright Air/TX", "Clear Pipes/TX"})
        self.assertEqual(set(self.find(name="air bright")), {"Bright Air/TX", "Bright Air/OK"})
        self.assertEqual(set(self.find(city="dal")), {"Clear Pipes/TX"})
        self.assertEqual(set(self.find(franchise="only")), {"Taco Place/TX"})
        self.assertEqual(set(self.find(naics="2382|3327", min_revenue="20000000")), {"Big & Tall Machining/OH", "Clear Pipes/TX"})
        for bad in ({"naics": "1;DROP"}, {"state": "ZZ"}, {"min_jobs": "-1"}, {"min_jobs": "nan"}):
            with self.assertRaises(ValueError):
                D.clean(bad)

    def test_the_shape_of_a_market(self):
        self.load()
        s = D.sizes(self.tmp, D.clean({"naics": "238220"}))
        self.assertEqual({r["size"]: r["n"] for r in s["sizes"]}, {"20 to 49": 1, "50 to 99": 2, "250 and more": 1})
        self.assertEqual(s["census_firms_20_to_499"], 9506)
        self.assertIsNone(D.sizes(self.tmp, D.clean({"naics": "238220", "state": "TX"}))["census_firms_20_to_499"])  # the count is for the whole US

    def test_industries_from_everyday_words(self):
        for said, code in (("hvac", "238220"), ("vets", "541940"), ("machine shops", "332710"), ("5617", "5617"), ("HVAC companies", "238220")):
            self.assertEqual(D.industries(said)[0]["code"], code, said)
        self.assertEqual(D.industries("zzzz"), [])
        self.assertTrue(set(D.WORDS.values()) <= set(D.naics()))
        self.assertEqual(D.industry("33")["title"], "Manufacturing")

    def test_plain_words_give_an_industry_and_a_state(self):
        for said, code, state, city in (
                ("HVAC companies in Texas", "238220", "TX", None), ("independent vet clinics in West Virginia", "541940", "WV", None), ("machine shops, oh", "332710", "OH", None),
                ("plumbing OK", "238220", "OK", None), ("roofing or siding", "238160", None, None), ("law firms in New York", "5411", "NY", None), ("dentists in Austin, TX", "621210", "TX", "Austin"),
                ("plumbers in Dallas", "238220", None, "Dallas"), ("bakeries in Kansas City", "3118", None, "Kansas City"), ("hotels in New York City", "7211", "NY", "New York"),
                ("gyms in Washington, D.C.", "713940", "DC", "Washington"), ("hotels in Washington", "7211", "WA", None), ("Texas", None, "TX", None)):
            m = D.understand(said)
            self.assertEqual((m.get("industry", {}).get("code"), m.get("state"), m.get("city")), (code, state, city), said)
        self.assertEqual(D.understand("Acme Widgetry in Ohio"), {"name": "acme widgetry", "state": "OH"}, "words it does not know become a name search")
        self.assertEqual(D.understand(" "), {})

    def test_without_a_directory(self):
        self.assertIsNone(D.about(self.tmp))
        with self.assertRaisesRegex(ValueError, "Load it first"):
            D.search(self.tmp, {})


class AddTests(DirectoryCase):
    def test_add_scores_and_keeps_namesakes_apart(self):
        self.load()
        rows = self.find()
        r = D.add(self.levi, [rows["Bright Air/TX"]["id"], rows["Bright Air/OK"]["id"]], "hvac texas")
        self.assertEqual(len(r["added"]), 2)
        a, b = (self.db.company(i) for i in r["added"])
        self.assertEqual((a["name"], b["name"]), ("Bright Air", "Bright Air (Tulsa, OK)"))
        fin = self.levi.financials(a["id"])
        self.assertEqual([m["method"] for m in fin["methods"]], ["payroll"])
        self.assertLessEqual(fin["confidence"], 0.4)
        self.assertEqual(self.levi.dossier(a["id"])["profile"]["directory"]["url"], D.PAGE)
        again = D.add(self.levi, [rows["Bright Air/OK"]["id"]], "hvac texas")
        self.assertEqual((again["added"], again["tracked"]), ([], [b["id"]]))
        with self.assertRaisesRegex(ValueError, "has changed"):
            D.add(self.levi, [999], "x")

    def test_match_needs_the_state_and_only_one_candidate(self):
        self.load()
        cid = self.co("Clear Pipes", state="TX")
        for name, kw in (("Bright Air", {}), ("Big & Tall Machining", {"state": "TX"}), ("Taco Place", {"state": "TX", "model": "franchisor"})):
            self.co(name, **kw)
        self.assertEqual(D.match(self.levi), ["Clear Pipes"])
        self.assertIn("payroll", [m["method"] for m in self.levi.financials(cid)["methods"]])


class WebTests(ServerCase, DirectoryCase):
    public = "https://levi.fund.test"

    def test_browse_and_add(self):
        self.person("admin")
        viewer, analyst = self.person("viewer"), self.person("analyst")
        self.assertEqual(self.req("GET", "/api/directory", cookie=viewer), (200, {"loaded": None}))
        self.load()
        code, r = self.req("GET", "/api/directory?naics=238220&state=TX", cookie=viewer)
        self.assertEqual((code, r["total"], r["industries"][0]["code"]), (200, 3, "238220"))
        ids = [x["id"] for x in r["rows"] if x["name"] == "Bright Air"]
        self.assertEqual(self.req("POST", "/api/directory/add", {"ids": ids, "thesis": "HVAC Texas"}, viewer)[0], 403)
        code, r = self.req("POST", "/api/directory/add", {"ids": ids, "thesis": "HVAC Texas"}, analyst)
        self.assertEqual((code, r["added"]), (200, 1))
        self.assertEqual(self.req("GET", f"/api/board?thesis={r['thesis']}", cookie=viewer)[1]["total"], 1)
        rows = {x["name"] + x["state"]: x["tracked"] for x in self.req("GET", "/api/directory", cookie=viewer)[1]["rows"]}
        self.assertTrue(rows["Bright AirTX"])
        self.assertIsNone(rows["Bright AirOK"])  # another company of that name
        for bad in ({"ids": ids}, {"ids": ["1 OR 1"], "thesis": "x"}, {"ids": [], "thesis": "x"}):
            self.assertEqual(self.req("POST", "/api/directory/add", bad, analyst)[0], 400, bad)
        self.assertEqual(self.req("GET", "/api/directory?naics=abc", cookie=viewer)[0], 400)
        self.assertEqual(self.req("GET", "/api/directory/industries?q=dentist", cookie=viewer)[1]["industries"][0]["code"], "621210")


class SiteTests(Case):
    PAGE = "<title>Bright Air | Austin</title><p>Call Bright Air today. 1 Main St, Austin, TX 78701</p>" + "<p>We fix air conditioners.</p>" * 3

    def http(self, pages):
        return mock.Mock(get=lambda url, **kw: (200, pages[url]) if url in pages else (404, ""), reached=lambda: 0, landed=lambda u: None)

    def test_believes_only_a_page_that_names_company_and_place(self):
        web = self.http({"https://www.brightair.com/": self.PAGE})
        self.assertEqual(sites.find(web, "Bright Air LLC", "Austin", "TX", "78701")[0], "https://www.brightair.com/")
        self.assertIsNone(sites.find(web, "Bright Air LLC", "Tulsa", "OK", "74103"))  # a namesake
        self.assertIsNone(sites.find(web, "Brighta Ir", "Austin", "TX", "78702"))  # spelled apart: only the exact ZIP code will do
        self.assertIn("78701", sites.find(web, "Brighta Ir", "Austin", "TX", "78701")[1])
        sale = self.http({"https://www.brightair.com/": "<title>brightair.com</title>This domain is for sale. Bright Air Austin, TX 78701"})
        self.assertIsNone(sites.find(sale, "Bright Air", "Austin", "TX", "78701"))

    def test_the_contact_page_may_hold_the_address(self):
        web = self.http({"https://www.brightair.com/": "<title>Bright Air</title>Welcome", "https://www.brightair.com/contact": self.PAGE})
        self.assertIn("78701", sites.find(web, "Bright Air", "Austin", "TX", "78701")[1])

    def test_addresses_stay_well_formed_and_few(self):
        for name in ("K&S Heating and Air Conditioning Services LLC", "A/B Co. #4", "O'Brien & Sons (Dallas, TX)", "Caf\xe9 Azul"):
            made = sites.guesses(name, "TX")
            self.assertLessEqual(len(made), 13)
            for u in made:
                self.assertRegex(u, r"^https://www\.[a-z0-9-]+\.(com|net)/$")

    def test_run_fills_only_missing_websites(self):
        a, b = self.co("Bright Air", city="Austin", state="TX"), self.co("Clear Pipes", city="Austin", state="TX", website="https://clear.example")
        self.levi.http = self.http({"https://www.brightair.com/": self.PAGE})
        r = sites.run(self.levi, [self.db.company(a), self.db.company(b)])
        self.assertEqual((r["asked"], [f["id"] for f in r["found"]]), (1, [a]))
        self.assertEqual(self.db.company(a)["website"], "https://www.brightair.com/")
        self.assertIn("Bright Air", jobs.KINDS["sites"][3](self.levi, {"company": b}) + sites.to_text(r))


class SaveTests(Case):
    """Large downloads: broken connections resume, a changed file starts over."""

    def serve(self, body, etag='"one"', break_at=None, ranges=True):
        asked = self.asked = []
        state = {"break": break_at}

        class S(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/robots.txt":
                    self.send_response(404)
                    self.end_headers()
                    return
                r = self.headers.get("Range")
                asked.append(r)
                at = int(r[6:-1]) if r and ranges and self.headers.get("If-Range") == etag else 0
                self.send_response(206 if at else 200)
                self.send_header("Content-Length", str(len(body) - at))
                self.send_header("ETag", etag)
                self.end_headers()
                stop, state["break"] = state["break"], None
                try:
                    self.wfile.write(body[at:stop] if stop else body[at:])
                except ConnectionError:
                    pass  # the reader had enough

            def log_message(self, *a):
                pass
        srv = HTTPServer(("127.0.0.1", 0), S)
        threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_port}/f.csv"

    def setUp(self):
        super().setUp()
        import urllib.request
        for p in (mock.patch.object(H, "_open", urllib.request.build_opener(urllib.request.ProxyHandler({})).open), mock.patch.object(H, "MIN_GAP_SECONDS", 0)):
            p.start()
            self.addCleanup(p.stop)
        self.dest = self.tmp / "f.csv"

    def test_resumes_after_a_break(self):
        body = bytes(range(256)) * 20_000
        url = self.serve(body, break_at=2_000_000)
        self.levi.http.save(url, self.dest)
        self.assertEqual(self.dest.read_bytes(), body)
        self.assertIsNone(self.asked[0])
        self.assertRegex(self.asked[1], r"^bytes=[1-9]\d+-$")
        self.assertEqual([p.name for p in self.tmp.glob("f.csv*")], ["f.csv"])

    def test_a_changed_file_is_not_joined_to_the_old_half(self):
        url = self.serve(b"new" * 1000, etag='"two"')
        (self.tmp / "f.csv.part").write_bytes(b"old" * 10)
        (self.tmp / "f.csv.tag").write_text('"one"')
        self.levi.http.save(url, self.dest)
        self.assertEqual(self.dest.read_bytes(), b"new" * 1000)

    def test_stop_keeps_what_it_has_and_size_is_limited(self):
        url = self.serve(b"x" * 3_000_000)
        self.levi.http.stop = threading.Event()
        self.levi.http.stop.set()
        with self.assertRaises(Cancelled):
            self.levi.http.save(url, self.dest)
        self.levi.http.stop = None
        with self.assertRaisesRegex(RuntimeError, "larger than expected"):
            self.levi.http.save(url, self.dest, limit=1_000_000)
        self.assertFalse(self.dest.exists())


if __name__ == "__main__":
    unittest.main()
