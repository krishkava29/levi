"""How calls went: recording, reading a filled-in spreadsheet back, and whether the call list was right. No network."""
import csv
import io
import json
import time
from unittest import mock

from levi import cli, digest, mcp, reader, results, search
from tests.test_app import ServerCase
from tests.test_features import Case

U = "https://x.test/about"


class ResultsCase(Case):
    def firm(self, name, state="TX", family=False, sale=None, site=True, **kw):
        cid = self.co(name, state=state, website=f"https://{name.encode().hex()}.test", **kw)
        if site:
            facts = [{"kind": "family", "text": "Says it is family owned", "value": "family owned", "quote": "Family owned", "url": U},
                     {"kind": "since", "text": "In business since 1978", "value": 1978, "quote": "Since 1978", "url": U}] if family else []
            self.db.snap(cid, "_site", None, raw={"facts": facts, "pages": [U], "phone": f"(254) 555-{cid:04d}", "ts": time.time()}, source="website")
        if sale:
            self.db.snap(cid, "_owner", None, raw={"verdict": sale, "evidence": [{"buyer": "Big Buyer", "url": U, "says": "x"}], "checked": {}, "ts": 1}, source="owner")
        return cid

    def sheet(self, answers, thesis=None):
        """The real file, with answers typed in: {company: (result, note)}."""
        rows = list(csv.DictReader(io.StringIO(reader.calls_csv(reader.call_list(self.levi, thesis)))))
        for r in rows:
            r["result"], r["result note"] = answers.get(r["company"], ("", ""))
        buf = io.StringIO()
        w = csv.DictWriter(buf, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
        return buf.getvalue()

    def names(self):
        return [r["name"] for r in reader.call_list(self.levi)]


class Recording(ResultsCase):
    def test_a_result_is_kept_and_shown_and_changes_nothing_else(self):
        a, b = self.firm("Bright Air"), self.firm("Calm Air")
        before = dict(self.db.company(a))
        results.record(self.levi, a, "sold", "To a group in Dallas", "Ana")
        self.assertEqual(dict(self.db.company(a)), before, "a caller's claim changes no status, no ownership")
        self.assertEqual(self.db.all("SELECT * FROM decisions"), [])
        t = self.db.touches(a)[0]
        self.assertEqual((t["kind"], t["body"], t["who"]), ("call", "Call result: already sold, as told on the call. To a group in Dallas", "Ana"))
        self.assertEqual(self.names(), ["Calm Air"])
        self.assertEqual([r["name"] for r in results.called(self.levi)], ["Bright Air"])
        self.assertNotIn("Bright Air", [r["name"] for r in digest.build(self.levi)["first_calls"]])
        self.assertIn("Calm Air", [r["name"] for r in digest.build(self.levi)["first_calls"]])
        self.assertIsNone(next(r for r in search.rows(self.levi) if r["id"] == b)["result"])
        with self.assertRaises(ValueError):
            results.record(self.levi, a, "maybe")

    def test_the_newest_result_counts_and_no_answer_never_does(self):
        a = self.firm("Bright Air")
        for x in ("no_answer", "no_answer"):
            results.record(self.levi, a, x)
        self.assertEqual(self.names(), ["Bright Air"], "nobody answered: call again")
        self.assertEqual(results.latest(self.db)[a]["tries"], 2)
        self.assertIn("no answer", reader.calls_text(reader.call_list(self.levi)))
        for x in ("good", "not_interested", "no_answer"):
            results.record(self.levi, a, x)
        self.assertEqual(results.latest(self.db)[a]["outcome"], "not_interested")
        self.assertEqual(len(self.db.all("SELECT * FROM results")), 5, "the history stays")

    def test_a_second_name_of_the_same_company_leaves_the_list_too(self):
        a = self.firm("Bright Air")
        b = self.co("Zebra Plumbing", website=self.db.company(a)["website"])
        self.db.snap(b, "_site", None, raw={"facts": [], "pages": [], "phone": None}, source="website")
        results.record(self.levi, a, "not_interested")
        self.assertEqual(self.names(), [])

    def test_no_answer_keeps_the_reminder_and_a_talk_clears_it(self):
        a, due = self.firm("Bright Air"), time.time() + 1000
        self.db.add_touch(a, "note", "Call them", due)
        results.record(self.levi, a, "no_answer")
        self.assertEqual(self.db.touches(a)[0]["due"], due)
        results.record(self.levi, a, "good")
        self.assertIsNone(self.db.touches(a)[0]["due"])

    def test_a_mistake_can_be_taken_back(self):
        a = self.firm("Bright Air")
        results.record(self.levi, a, "no_answer")
        results.record(self.levi, a, "closed")
        self.assertEqual(results.undo(self.levi, a), "Closed")
        self.assertEqual((self.names(), results.latest(self.db)[a]["outcome"]), (["Bright Air"], "no_answer"))
        results.undo(self.levi, a)
        self.assertEqual(results.report(self.levi)["called"], 0)
        with self.assertRaises(ValueError):
            results.undo(self.levi, a)
        self.assertIn("Took back", self.db.touches(a)[0]["body"])

    def test_deleting_a_company_deletes_its_results(self):
        a = self.firm("Bright Air")
        results.record(self.levi, a, "good")
        self.db.delete_company(a)
        self.assertEqual((self.db.all("SELECT * FROM results"), results.report(self.levi)["called"]), ([], 0))

    def test_what_levi_knew_is_what_it_knew_then(self):
        a = self.firm("Bright Air", family=True)
        results.record(self.levi, a, "good")
        self.db.snap(a, "_site", None, raw={"facts": [], "pages": [], "phone": None}, source="website")
        self.db.snap(a, "_owner", None, raw={"verdict": "possible", "evidence": [{"buyer": "B", "url": U, "says": "x"}], "checked": {}, "ts": 1}, source="owner")
        k = json.loads(self.db.one("SELECT knew FROM results")["knew"])
        self.assertEqual({x: k[x] for x in ("website", "filing", "look", "sale", "family", "points")},
                         {"website": True, "filing": False, "look": False, "sale": False, "family": True, "points": 5})

    def test_a_phone_from_a_filing_and_a_plan_that_stopped(self):
        plan = {"then": 30, "then_year": 2020, "now": 30, "now_year": 2024, "status": "filed", "phone": "(254) 555-0199", "url": U}
        a = self.firm("Filed Air", site=False, profile={"plan": plan})
        self.assertEqual(self.names(), ["Filed Air"])
        results.record(self.levi, a, "good")
        k = json.loads(self.db.one("SELECT knew FROM results")["knew"])
        self.assertEqual((k["website"], k["filing"], k["family"], k["points"]), (False, True, None, None))
        self.assertEqual(results.called(self.levi)[0]["site"]["phone"], "(254) 555-0199")

    def test_a_company_nobody_scored_or_read(self):
        a = self.db.upsert_company({"name": "Raw Co"})
        results.record(self.levi, a, "wrong_number")
        self.assertEqual(results.called(self.levi)[0]["site"]["phone"], None)


class Understanding(ResultsCase):
    def test_wording(self):
        for text, want in {"Sold": "sold", "ALREADY SOLD.": "sold", "sold to Apex in 2023": "sold", "was acquired by a fund": "sold", "not HVAC": "wrong_trade", "Not a plumber": "wrong_trade",
                           "doesn't do plumbing": "wrong_trade", "wrong industry": "wrong_trade", "good": "good", "Good target": "good", "interested": "good", "not interested": "not_interested",
                           "Not for sale": "not_interested", "out of business": "closed", "Closed": "closed", "permanently closed": "closed", "no answer": "no_answer", "Didn’t answer": "no_answer",
                           "left a voicemail": "no_answer", "no_answer": "no_answer", "wrong number": "wrong_number", "Disconnected": "wrong_number", "number not in service": "wrong_number"}.items():
            self.assertEqual(results.understand(text)[0], want, text)

    def test_doubt_is_not_a_result(self):
        for text in ("", "sold?", "maybe sold", "not sold", "not a good target", "no", "yes", "not sure", "not independent", "not home", "closed today", "closed on Mondays", "call back Monday",
                     "good but sold", "not in", "might be interested", "bought a new truck", "not there"):
            self.assertIsNone(results.understand(text)[0], text)


class Spreadsheet(ResultsCase):
    def test_there_and_back_twice(self):
        for n in ("Bright Air", "Calm Air", "=Odd Air", "Dust Air"):
            self.firm(n)
        text = self.sheet({"Bright Air": ("sold to Apex", ""), "Calm Air": ("Not HVAC", "Sells bikes"), "'=Odd Air": ("no answer", "")})
        r = results.import_sheet(self.levi, text, "Ana")
        self.assertEqual((len(r["added"]), r["same"], r["blank"], r["problems"]), (3, 0, 1, []))
        self.assertEqual(sorted(x["label"] for x in r["added"]), ["Already sold", "No answer", "Wrong trade"])
        self.assertEqual(sorted(x["note"] for x in self.db.all("SELECT note FROM results")), ["", "Not HVAC. Sells bikes", "sold to Apex"])
        again = results.import_sheet(self.levi, text)
        self.assertEqual((again["added"], again["same"], again["problems"]), ([], 3, []))
        self.assertEqual((len(self.db.all("SELECT * FROM results")), len(self.db.touches())), (3, 3))
        self.assertEqual(sorted(self.names()), ["=Odd Air", "Dust Air"])

    def test_an_old_file_does_not_overrule_what_came_later(self):
        a = self.firm("Bright Air")
        text = self.sheet({"Bright Air": ("sold", "")})
        results.import_sheet(self.levi, text)
        results.record(self.levi, a, "good")
        r = results.import_sheet(self.levi, text)
        self.assertEqual((r["added"], results.latest(self.db)[a]["outcome"]), ([], "good"))
        self.assertIn("changed since", r["problems"][0]["why"])

    def test_names_and_states(self):
        a = self.firm("Smith & Sons Heating, Inc.", "TX")
        self.firm("Joe Air LLC", "TX"), self.firm("Joe Air Inc", "TX"), self.firm("Far Air", "OK"), self.firm("Smith Holdings", "TX")
        b = self.firm("Plain Air", None)
        r = results.import_sheet(self.levi, "\ufeffCompany;State;Result\nSMITH AND SONS HEATING;Texas;good\nJoe Air;TX;good\nFar Air;TX;good\nSmith Group;TX;good\nNobody;TX;good\nplain air;TX;good\nBright;TX;\n")
        self.assertEqual([x["id"] for x in r["added"]], [a, b])
        self.assertEqual([(p["line"], p["company"]) for p in r["problems"]], [(3, "Joe Air"), (4, "Far Air"), (5, "Smith Group"), (6, "Nobody")])
        self.assertIn("more than one", r["problems"][0]["why"])
        self.assertIn("in OK, not TX", r["problems"][1]["why"])
        self.assertEqual(r["blank"], 1)

    def test_what_it_cannot_understand_is_listed(self):
        self.firm("Bright Air"), self.firm("Calm Air"), self.firm("Dust Air")
        r = results.import_sheet(self.levi, "company,state,result,result note\nBright Air,TX,sold?,\nCalm Air,TX,,Nice people\nDust Air,TX,good,\nDust Air,TX,closed,\n")
        self.assertEqual([x["name"] for x in r["added"]], ["Dust Air"])
        self.assertEqual([p["line"] for p in r["problems"]], [2, 3, 5])
        self.assertIn('line 2, Bright Air, "sold?"', results.import_text(r))
        self.assertEqual(results.latest(self.db)[self.db.company("Dust Air")["id"]]["outcome"], "good")

    def test_files_it_cannot_use(self):
        with self.assertRaises(ValueError):
            results.import_sheet(self.levi, "a,b\n1,2\n")
        with self.assertRaises(ValueError):
            results.import_sheet(self.levi, "")
        with self.assertRaisesRegex(ValueError, "save it as CSV"):
            results.decode(b"PK\x03\x04")
        self.assertEqual(results.decode("Café".encode("cp1252")), "Café")


class Report(ResultsCase):
    def many(self, n, good, prefix, **kw):
        for i in range(n):
            results.record(self.levi, self.firm(f"{prefix} {i}", **kw), "good" if i < good else "not_interested")

    def split(self, r, title):
        return next(s for s in r["splits"] if s["title"] == title)

    def test_wilson(self):
        lo, hi = results.wilson(5, 10)
        self.assertEqual((round(lo, 3), round(hi, 3)), (0.237, 0.763))
        self.assertEqual((results.wilson(0, 10)[0], results.wilson(10, 10)[1]), (0.0, 1.0))

    def test_few_calls_give_counts_and_no_share(self):
        self.many(9, 9, "Good Air")
        results.record(self.levi, self.firm("Quiet"), "no_answer")
        results.record(self.levi, self.firm("Gone"), "wrong_number")
        r = results.report(self.levi)
        self.assertEqual((r["called"], r["reached"], r["good"], r["share"]), (11, 9, 9, None))
        text = results.to_text(r)
        self.assertIn("too few calls", text)
        self.assertNotIn("%", text)

    def test_splits(self):
        self.many(12, 11, "Family Air", family=True, thesis="hvac")
        self.many(12, 1, "Plain Air", sale="possible")
        r = results.report(self.levi)
        s = self.split(r, "Website says family owned")
        self.assertEqual([(g["label"], g["reached"], g["good"]) for g in s["groups"]], [("Yes", 12, 11), ("No", 12, 1)])
        self.assertIn("clear difference", s["says"])
        self.assertEqual([g["label"] for g in self.split(r, "Points, where a website was read")["groups"]], ["5 or more", "Under 5"])
        self.assertEqual([g["good"] for g in self.split(r, "Possible sale flagged")["groups"]], [1, 11])
        self.assertIn("Too few", self.split(r, "Marked look first")["says"])
        self.assertIn("likely between", results.to_text(r))
        self.assertEqual(results.report(self.levi, "hvac")["called"], 12)

    def test_overlapping_ranges_are_not_called_a_difference(self):
        self.many(12, 7, "Family Air", family=True)
        self.many(12, 5, "Plain Air")
        self.assertIn("No clear difference", self.split(results.report(self.levi), "Website says family owned")["says"])


class Doors(ResultsCase):
    def test_command_line(self):
        self.firm("Bright Air"), self.firm("Calm Air")

        def run(*a):
            out = io.StringIO()
            with mock.patch.object(cli, "_levi", lambda a: self.levi), mock.patch("sys.stdout", out):
                cli.main(list(a))
            return out.getvalue()
        self.assertIn("No call has been recorded", run("results"))
        self.assertIn("already sold", run("called", "Bright Air", "sold", "--note", "to Apex"))
        self.assertIn("not interested", run("called", "Calm Air", "not", "interested"))
        self.assertIn("2 companies called, 2 reached, 0 good", run("results"))
        self.assertIn("took back", run("called", "Calm Air", "--undo"))
        for bad in (["called", "Calm Air", "dunno"], ["called", "Calm Air"], ["results", "--import", str(self.tmp / "none.csv")]):
            with self.assertRaises(SystemExit) as e:
                run(*bad)
            self.assertIsInstance(e.exception.code, str)
        f = str(self.tmp / "c.csv")
        run("calls", "--csv", f)
        with open(f) as h:
            text = h.read()
        self.assertIn("result,result note", text.splitlines()[0])
        with open(f, "w") as h:
            h.write(self.sheet({"Calm Air": ("good target", "")}))
        self.assertIn("1 results recorded", run("results", "--import", f))
        self.assertIn("0 results recorded, 1 were", run("results", "--import", f))

    def test_assistants(self):
        self.firm("Bright Air")

        def tool(name, **a):
            return mcp.Server(self.levi).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": a}})["result"]
        self.assertFalse(tool("levi_log_call", company="Bright Air", result="wrong_trade", note="Sells bikes")["isError"])
        self.assertTrue(tool("levi_log_call", company="Bright Air", result="hm")["isError"])
        self.assertIn("1 companies called", tool("levi_call_results")["content"][0]["text"])
        self.assertNotIn("levi_log_call", mcp.Server(self.levi, write=False).tools)


class Web(ServerCase, ResultsCase):
    public = "https://levi.fund.test"

    def test_who_may_and_what_is_shown(self):
        a, _ = self.firm("Bright Air"), self.firm("Calm Air")
        self.person("admin")
        viewer, analyst = self.person("viewer"), self.person("analyst")
        body = {"id": a, "outcome": "good", "note": "Wants to talk"}
        self.assertEqual(self.req("POST", "/api/calls/result", body, viewer)[0], 403)
        self.assertEqual(self.req("POST", "/api/calls/import", {"csv": "x"}, viewer)[0], 403)
        self.assertEqual(self.req("POST", "/api/calls/result", body, analyst)[0], 200)
        for bad in ({"id": a, "outcome": "x"}, {"id": a, "outcome": ["good"]}, {"id": 99, "outcome": "good"}, {"id": a}):
            self.assertEqual(self.req("POST", "/api/calls/result", bad, analyst)[0], 400, bad)
        d = self.req("GET", "/api/calls", cookie=viewer)[1]
        self.assertEqual(([r["name"] for r in d["rows"]], d["to_call"], d["called"], d["report"]), (["Calm Air"], 1, 1, None))
        d = self.req("GET", "/api/calls?called=1", cookie=viewer)[1]
        self.assertEqual((d["rows"][0]["result"]["who"], d["rows"][0]["result"]["note"], d["report"]["good"]), ("Analyst", "Wants to talk", 1))
        r = self.req("POST", "/api/calls/import", {"csv": self.sheet({"Calm Air": ("closed", "")})}, analyst)
        self.assertEqual((r[0], len(r[1]["added"])), (200, 1))
        self.assertEqual(self.req("POST", "/api/calls/import", {"csv": "x"}, analyst)[0], 400)
        self.assertEqual(self.req("POST", "/api/calls/result", {"id": a, "undo": True}, analyst)[0], 200)
        self.assertEqual([r["name"] for r in self.req("GET", "/api/calls", cookie=viewer)[1]["rows"]], ["Bright Air"])
        self.assertIn("logged a call result", [x["action"] for x in self.db.all("SELECT action FROM audit")])
