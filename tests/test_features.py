"""Tests for the v0.2 features. No network and no LLM: both are stubbed where a feature needs them."""
import csv
import http.client
import io
import json
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from levi import analysis as A
from levi import cli, collectors as C, digest as D, fdd, intel, lists, mcp, outreach as O, owner
from levi.config import Settings
from levi.http import Http
from levi.llm import LLM, LLMError
from levi.pipeline import Levi, load_thesis
from levi.scoring import score
from levi.report import leaderboard_rows, to_crm_csv, to_csv
from levi.web import make_server

ROOT = Path(__file__).resolve().parents[1]
DAY = 86400
REAL_READ_LISTS = owner.read_lists


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        s = Settings()
        s.home, s.backend = self.tmp, "codex"
        self.levi = Levi(s, log=lambda m: None)
        self.addCleanup(self.levi.db.conn.close)
        self.db = self.levi.db
        p = mock.patch.object(owner, "read_lists", lambda levi, quick=False: [])  # no test reads the buyers' real pages
        p.start()
        self.addCleanup(p.stop)

    def co(self, name, **kw):
        cid = self.db.upsert_company({"name": name} | kw)
        self.levi.score_company(cid)
        return cid

    def past(self, cid, signal, value, days, source="free"):
        self.db.conn.execute("INSERT INTO snapshots VALUES (?,?,?,?,?,?)",
                             (cid, signal, value, json.dumps(value), source, time.time() - days * DAY))

    def csv(self, text):
        p = self.tmp / "list.csv"
        p.write_text(text)
        return str(p)


class StoreTests(Case):
    def test_same_domain_and_overlapping_name_is_one_company(self):
        a = self.co("Anchor Heating", website="https://www.anchor.com/")
        self.assertEqual(a, self.co("Anchor Heating Inc.", website="anchor.com"))
        self.assertNotEqual(a, self.co("Zebra Plumbing", website="anchor.com"))  # sister brand on a shared site

    def test_social_pages_are_not_identity(self):
        self.assertNotEqual(self.co("Joe Pizza", website="https://facebook.com/joe"),
                            self.co("Joe Pizza Truck", website="https://facebook.com/truck"))

    def test_custom_and_free_text_theses_survive_the_run_that_made_them(self):
        (self.tmp / "mine.toml").write_text('name = "my-fund"\nrevenue_band = [1000000, 2000000]\n')
        self.db.save_thesis(load_thesis(str(self.tmp / "mine.toml")))
        cid = self.co("B", thesis="my-fund")
        self.assertEqual(self.levi._thesis_for(self.db.company(cid))["revenue_band"], [1000000, 2000000])
        words = "independent veterinary clinics in the great state of Texas"
        self.db.save_thesis(load_thesis(words))
        self.assertEqual(self.levi.thesis(words)["description"], words)
        self.assertEqual(self.levi.thesis(load_thesis(words)["name"])["description"], words)

    def test_passed_companies_can_be_left_out(self):
        self.db.set_status(self.co("Gone"), "passed")
        self.assertEqual(self.db.leaderboard(include_passed=False), [])
        self.assertEqual(len(self.db.leaderboard()), 1)


class VelocityTests(Case):
    def test_counts_from_different_sources_are_never_compared(self):
        cid = self.co("A")
        self.past(cid, "review_count", 250, 30, "seed")
        self.past(cid, "review_count", 9000, 0, "free")
        self.levi._velocity(cid)
        self.assertNotIn("review_velocity", self.db.latest_signals(cid))

    def test_velocity_uses_a_recent_window_not_all_history(self):
        cid = self.co("A")
        for value, days in ((0, 700), (1000, 30), (1100, 0)):
            self.past(cid, "review_count", value, days)
        self.levi._velocity(cid)
        self.assertAlmostEqual(self.db.latest_signals(cid)["review_velocity"], 100, delta=1)

    def test_only_locations_seen_both_times_count(self):
        now = time.time()
        sweeps = [(now - 30 * DAY, {"p1": {"reviews": 100}, "p2": {"reviews": 50}}),
                  (now, {"p1": {"reviews": 130}, "p3": {"reviews": 5000}})]
        self.assertAlmostEqual(intel.review_velocity(sweeps), 30, places=1)

    def test_review_spike_needs_a_pace_of_its_own_to_compare_with(self):
        now = time.time()

        def sweep(d, n):
            return now - d * DAY, {"p": {"reviews": n, "address": "1 Main St"}}
        self.assertEqual(intel.review_spikes([sweep(30, 100), sweep(0, 900)]), [])
        self.assertEqual(len(intel.review_spikes([sweep(60, 100), sweep(30, 110), sweep(0, 400)])), 1)
        self.assertEqual(intel.review_spikes([sweep(60, 100), sweep(30, 200), sweep(0, 320)]), [])


class TellTests(Case):
    def test_headlines(self):
        for title, name, want in [
            ("Marzetti acquires Bachan ' s for $400M", "Bachan's", "sold"),
            ("Bachan's acquired by Marzetti", "Bachan's", "sold"),
            ("Hounds Town USA acquires two kennels", "Hounds Town USA", "acquirer"),
            ("Acme explores sale, sources say", "Acme", "sale_process"),
            ("Acme raises $50M Series B", "Acme", "raised"),
            ("Acme opens third Dallas shop", "Acme", "expansion"),
            ("Acme names new CFO", "Acme", "leadership"),
            ("Acme recalls sauce", "Acme", "trouble"),
            ("Mars acquires snack rival; Acme reacts", "Acme", None),
            ("Why customers love Acme", "Acme", None),
        ]:
            self.assertEqual(intel.classify_headline(title, name), want, title)

    def test_events_are_recorded_once(self):
        cid = self.co("Acme")
        raw = {"news": {"articles": [{"title": "Acme explores sale", "url": "https://n.example/1", "date": "20261201"}]},
               "jobs": {"finance_roles": ["Controller"]}}
        intel.detect(self.db, cid, raw)
        intel.detect(self.db, cid, raw)
        self.assertEqual(sorted(e["kind"] for e in self.db.events(cid)), ["finance_hire", "sale_process"])

    def test_a_cut_off_search_never_invents_new_locations(self):
        cid, now = self.co("Acme"), time.time()
        self.db.save_places(cid, [{"id": "a", "address": "A"}], now - 30 * DAY)
        self.db.save_places(cid, [{"id": "a", "address": "A"}, {"id": "b", "address": "B"}], now)
        intel.detect(self.db, cid, {"places": {"truncated": True}})
        self.assertEqual(self.db.events(cid), [])
        intel.detect(self.db, cid, {"places": {"truncated": False}})
        self.assertEqual([e["title"] for e in self.db.events(cid)], ["First seen at B"])

    def test_news_counts_only_headlines_with_the_full_name(self):
        arts = [{"title": "Summer Moon Coffee opens", "url": "u1", "seendate": "20261201T000000Z"},
                {"title": "Summer Moon Coffee opens", "url": "u2", "seendate": "20261201T000000Z"},
                {"title": "A bright summer moon tonight", "url": "u3"}]
        http = mock.Mock(json=mock.Mock(return_value={"articles": arts}))
        vals, raw = C.news(http, "Summer Moon Coffee")
        self.assertEqual((vals, len(raw["articles"])), ({"press_velocity": 1}, 1))
        http.json.return_value = {"articles": arts[2:]}
        self.assertEqual(C.news(http, "Summer Moon Coffee")[0], {})  # none found means unknown, not zero

    def test_places_must_match_every_identifying_word(self):
        body = json.dumps({"places": [
            {"id": "1", "displayName": {"text": "The Peach Cobbler Factory - Austin"}, "rating": 4.5, "userRatingCount": 100},
            {"id": "2", "displayName": {"text": "The Home Depot"}, "rating": 4.0, "userRatingCount": 9000}]})
        vals, raw = C.google_places(mock.Mock(get=mock.Mock(return_value=(200, body))), "k", "The Peach Cobbler Factory", None)
        self.assertEqual((vals["review_count"], raw["places_found"]), (100, 1))

    def test_job_board_found_on_the_careers_page(self):
        pages = {"https://acme.com/": '<a href="/careers">Jobs</a>',
                 "https://acme.com/careers": '<script src="https://boards.greenhouse.io/embed/job_board/js?for=acmeco"></script>'}
        http = mock.Mock(get=lambda u, **k: (200, pages[u]) if u in pages else (404, ""), landed=lambda u: None)
        self.assertEqual(C.website(http, "acme.com")[1]["ats"], ("greenhouse", "acmeco"))

    def test_absence_from_wikipedia_or_hacker_news_is_not_held_against_anyone(self):
        base = {"founder_owned": True, "review_rating": 4.8}
        self.assertEqual(score(base).alpha, score(base | {"wikipedia_page": False, "community_mentions": 0}).alpha)
        self.assertGreater(score(base | {"wikipedia_page": True}).alpha, score(base).alpha)

    def test_refusing_sources_are_named(self):
        http = Http(self.levi.s, self.db)
        err = urllib.error.HTTPError("u", 429, "slow down", {}, None)
        with mock.patch("levi.http._open", side_effect=err), mock.patch("time.sleep"):
            http.json("https://en.wikipedia.org/w/api.php")
        self.assertIn("en.wikipedia.org (rate limited, 1x)", http.quiet_sources())

    def test_role_mix(self):
        self.assertEqual(C.role_mix(["Controller", "General Manager", "Store Manager", "Barista"]),
                         {"operations": 2, "finance": 1, "frontline & other": 1})


class AnalysisTests(Case):
    def test_explain_matches_the_scorer_and_ranks_unknowns(self):
        cid = self.co("A")
        self.db.snap(cid, "founder_owned", True)
        self.db.snap(cid, "review_rating", 4.8)
        card = self.levi.score_company(cid)
        e = A.explain(self.levi, cid)
        self.assertEqual((e["alpha"], e["score"]), (card.alpha, card.score))
        swings = [n["swing"] for n in e["next"]]
        self.assertEqual(swings, sorted(swings, reverse=True))
        self.assertTrue(all(n["if_good"] >= n["if_bad"] for n in e["next"]))

    def test_similar_and_addons_follow_the_trade(self):
        plat = self.co("Paws Inn", category="Dog boarding and daycare", state="TX", model="franchisor")
        self.co("Happy Tails", category="Dog daycare", state="OK", model="default")
        self.co("Bean House", category="Coffee franchise", state="TX", model="franchisor")
        passed = self.co("Old Kennel", category="Dog boarding", state="TX")
        self.db.set_status(passed, "passed")
        self.assertEqual({x["name"] for x in A.similar(self.levi, plat, 2)}, {"Old Kennel", "Happy Tails"})
        self.assertEqual([x["name"] for x in A.addons(self.levi, plat)], ["Happy Tails"])
        self.assertIn("neighbouring state", A.addons(self.levi, plat)[0]["why"])

    def test_state_borders_are_symmetric(self):
        for a, near in A._ADJ.items():
            for b in near:
                self.assertIn(a, A._ADJ[b], f"{a}-{b}")

    def test_calibration_refuses_small_or_random_evidence(self):
        import random
        self.assertFalse(A.calibrate({"companies": [{"outcome": "acquired", "values": {}}] * 3})["ok"])
        rng = random.Random(3)
        accepted = 0
        for _ in range(8):
            noise = [{"outcome": o, "values": {"review_rating": 4 + rng.random(), "open_roles": rng.randint(1, 80),
                                               "social_followers": rng.randint(1000, 10**6)}} for o in ["acquired", "control"] * 14]
            accepted += A.calibrate({"companies": noise}, repeats=1)["ok"]
        self.assertLessEqual(accepted, 1)

    def test_calibration_finds_a_real_pattern(self):
        import random
        rng = random.Random(3)
        rows = [{"outcome": o, "values": {"open_roles": rng.randint(1, 80), "social_followers": rng.randint(1000, 10**6),
                                          "review_rating": (4.6 if o == "acquired" else 4.3) + rng.random() * 0.3}}
                for o in ["acquired", "control"] * 14]
        r = A.calibrate({"companies": rows}, repeats=2)
        self.assertTrue(r["ok"], r)
        self.assertGreater(r["weights"]["love"], 1.2)


class FDDTests(Case):
    def setUp(self):
        super().setUp()
        self.text = (ROOT / "tests/fixtures/fdd_sample.txt").read_text()

    def test_parse(self):
        d = fdd.parse(self.text)
        self.assertEqual(d["issued"], "May 31, 2025")
        self.assertEqual(d["outlets"]["total"][2024], {"start": 51, "end": 66})
        self.assertEqual((d["outlets"]["latest_year"]["opened"], d["outlets"]["latest_year"]["closure_rate"]), (20, round(5 / 45, 3)))
        f = d["financials"]
        # the unaudited quarter comes first in the file and must not be taken for the year
        self.assertEqual((f["revenue"], f["prior_revenue"], f["net_income"], f["year"], f["audited"]),
                         (5_000_000, 4_000_000, -1_250_000, 2024, True))
        self.assertTrue(any("2022 closing count" in w for w in d["warnings"]))
        self.assertEqual(len(d["item19_lines"]), 1)

    def test_scanned_statements_are_reported_not_guessed(self):
        cut = self.text[:self.text.index("STATEMENTS OF OPERATIONS\n")].replace("Our total revenue during our last fiscal year was $5,000,000", "")
        d = fdd.parse(cut)
        self.assertEqual(d["financials"], {})
        self.assertTrue(any("Item 21" in w for w in d["warnings"]))

    def test_other_documents_are_refused(self):
        with self.assertRaises(fdd.FDDError):
            fdd.parse("A lease agreement.")

    def test_a_filed_loss_beats_the_benchmark_margin(self):
        cid = self.co("Example Studio", model="fitness")
        fdd.apply(self.levi, cid, fdd.parse(self.text), "https://x.example/fdd.pdf")
        d = self.levi.dossier(cid)
        self.assertAlmostEqual(d["financials"]["mid"], 5e6, delta=6e5)
        self.assertEqual(d["financials"]["indicative_pnl"]["filed_net_income"], -1_250_000)
        self.assertLess(self.levi.score_inputs(cid)["margin_profile"], 0)
        self.assertEqual(d["signals"]["new_locations_12m"], 20)


class ListTests(Case):
    def test_money(self):
        self.assertEqual(lists.money("$5.1 million"), 5.1e6)
        self.assertEqual(lists.money("$10-50M"), [10e6, 50e6])
        self.assertEqual(lists.money("$2 million to $5 million"), [2e6, 5e6])
        self.assertEqual(lists.money("1,234,567"), 1234567)
        self.assertIsNone(lists.money("n/a"))

    def test_inc_list_matches_and_converts_three_year_growth(self):
        cid = self.co("Summer Moon Coffee", state="TX", thesis="emerging-restaurants")
        path = self.csv("Rank,Company,3-Year Growth %,Revenue,City,State,Industry\n"
                        "12,The Summer Moon Coffee Co.,700%,$10-50M,Austin,TX,Food\n40,New Name LLC,100,$5 million,Reno,NV,Health\n")
        r = lists.ingest(self.levi, path, "Inc. 5000 2026", "https://inc.example")
        self.assertEqual((r["matched"], r["added"], r["growth_years"]), (1, 1, 3))
        sig = self.db.latest_signals(cid)
        self.assertAlmostEqual(sig["revenue_growth"], 1.0, places=2)  # 8x in three years = doubling yearly
        self.assertEqual((sig["_facts"]["inc_band"], sig["awards"]), ([10e6, 50e6], 1.0))
        self.assertEqual(self.db.company(cid)["thesis"], "emerging-restaurants")

    def test_unverified_revenue_stays_an_estimate(self):
        lists.ingest(self.levi, self.csv("Company,Revenue\nAcme,$5M\n"), "Some list")
        facts = self.db.latest_signals(self.db.company("Acme")["id"])["_facts"]
        self.assertEqual((facts.get("press_estimate"), facts.get("reported_revenue")), (5e6, None))

    def test_known_companies(self):
        self.co("Acme", website="acme.com")
        r = lists.import_known(self.levi, self.csv("Account Name,Website\nAcme Holdings,https://www.acme.com\n"), "DealCloud")
        self.assertEqual(r["already_tracked"], ["Acme"])
        self.assertEqual(leaderboard_rows(self.levi)[0]["in_crm"], "DealCloud")
        self.assertEqual(leaderboard_rows(self.levi, hide_known=True), [])
        found = {"companies": [{"name": "Acme Group", "website": "acme.com", "why": "x"}, {"name": "Fresh Co", "why": "x"}]}
        with mock.patch.object(LLM, "_codex", return_value=found):
            ids = self.levi.discover(load_thesis("vertical-saas"), angles=["a"])
        self.assertEqual([self.db.company(i)["name"] for i in ids], ["Fresh Co"])

    def test_missing_name_column_is_an_error(self):
        with self.assertRaises(ValueError):
            lists.read(self.csv("foo,bar\n1,2\n"))

    def test_exports_cannot_carry_formulas(self):
        self.co("=HYPERLINK(\"http://evil\")", city="Reno", state="NV")
        rows = leaderboard_rows(self.levi)
        for text in (to_csv(rows), to_crm_csv(rows, "hubspot"), to_crm_csv(rows, "affinity")):
            row = list(csv.reader(io.StringIO(text)))[1]
            self.assertTrue(row[0].startswith("'="))
            self.assertNotIn("'", row)  # an empty cell stays empty


class DigestTests(Case):
    def test_sections(self):
        up, sale = self.co("Riser"), self.co("Shopped")
        self.db.conn.execute("UPDATE scores SET ts=ts-20*86400, alpha=1 WHERE company_id=?", (up,))
        self.db.conn.execute("UPDATE companies SET first_seen=first_seen-20*86400")
        self.db.snap(up, "founder_owned", True)
        self.db.snap(up, "review_rating", 4.9)
        self.levi.score_company(up)
        self.db.add_event(sale, "sale_process", "Shopped [explores] sale", "https://n.example/1")
        d = D.build(self.levi)
        self.assertEqual([m["name"] for m in d["movers"]], ["Riser"])
        self.assertEqual([r["name"] for r in d["first_calls"]], ["Riser"])  # never suggest a company in a sale process
        md = D.to_md(d)
        self.assertIn("[Shopped (explores) sale](https://n.example/1)", md)

    def test_follow_ups(self):
        a, b, c = self.co("Due"), self.co("Quiet"), self.co("Handled")
        self.db.add_touch(a, "note", "call back", time.time() - DAY)
        self.db.set_status(b, "contacted")
        self.db.conn.execute("UPDATE companies SET updated=updated-40*86400 WHERE id=?", (b,))
        self.db.add_touch(c, "note", "call back", time.time() - DAY)
        self.db.add_touch(c, "call", "spoke")
        self.assertEqual([f["name"] for f in D.follow_ups(self.levi)], ["Quiet", "Due"])


class OutreachTests(Case):
    def test_bad_news_is_never_a_hook(self):
        cid = self.co("Acme")
        self.db.add_event(cid, "trouble", "Acme sued", "https://n.example/1")
        self.db.add_event(cid, "expansion", "Acme opens in Reno", "https://n.example/2")
        h = O.hooks(self.levi, cid)
        self.assertEqual([x["hook"] for x in h["hooks"]], ["Acme opens in Reno"])
        self.assertEqual(len(h["read_first"]), 1)

    def test_no_hook_no_draft(self):
        with mock.patch.object(LLM, "_codex") as m, self.assertRaises(ValueError):
            O.draft(self.levi, self.co("Acme"))
        m.assert_not_called()


class RunTests(Case):
    def test_passed_companies_never_cost_tokens(self):
        self.co("Live", thesis="vertical-saas")
        self.db.set_status(self.co("Gone", thesis="vertical-saas"), "passed")
        with mock.patch.object(Levi, "collect_free") as collect, mock.patch.object(Levi, "ai_probe"), \
                mock.patch.object(Levi, "enrich") as enrich, mock.patch.object(Levi, "memo") as memo:
            self.levi.run("vertical-saas", discover=False)
        self.assertEqual([m.call_count for m in (collect, enrich, memo)], [1, 1, 1])

    def test_backend_failures_become_llm_errors(self):
        with mock.patch.object(LLM, "_codex", side_effect=TimeoutError("slow")), self.assertRaises(LLMError):
            self.levi.llm.ask("q", {}, purpose="t")

    def test_zero_budget_means_zero(self):
        with mock.patch("levi.cli.Settings", return_value=self.levi.s):
            self.assertEqual(cli._levi(mock.Mock(backend=None, max_llm_calls=0)).s.max_llm_calls, 0)

    def test_a_slow_down_page_is_not_cached_as_an_answer(self):
        http = Http(self.levi.s, self.db)
        reply = mock.MagicMock(status=200, headers={})
        reply.__enter__.return_value = reply
        reply.geturl.return_value = "https://api.gdeltproject.org/x"
        reply.read.side_effect = [b"Please limit requests", b'{"articles": []}']
        with mock.patch("levi.http._open", return_value=reply), mock.patch("time.sleep"):
            self.assertIsNone(http.json("https://api.gdeltproject.org/x"))
            self.assertEqual(http.json("https://api.gdeltproject.org/x"), {"articles": []})


class MCPTests(Case):
    def ask(self, server, method, **params):
        return server.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    def test_protocol(self):
        self.co("Acme")
        out = io.StringIO()
        lines = ['{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}',
                 '{"jsonrpc":"2.0","method":"notifications/initialized"}', "not json",
                 '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"levi_top","arguments":{}}}']
        mcp.serve(self.levi, stdin=io.StringIO("\n".join(lines)), stdout=out)
        got = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual([g["id"] for g in got], [1, None, 2])
        self.assertEqual(got[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(json.loads(got[2]["result"]["content"][0]["text"])[0]["name"], "Acme")

    def test_every_read_tool_answers(self):
        self.co("Acme", city="Waco", state="TX", category="plumbing"), self.co("Beta")
        s = mcp.Server(self.levi)
        args = {"company": "Acme", "companies": ["Acme", "Beta"], "query": "ac"}
        for t in self.ask(s, "tools/list")["result"]["tools"]:
            if t["annotations"]["readOnlyHint"]:
                r = self.ask(s, "tools/call", name=t["name"], arguments={k: args[k] for k in t["inputSchema"]["required"]})
                self.assertFalse(r["result"]["isError"], r)

    def test_spending_tools_are_opt_in_and_errors_explain(self):
        self.co("Acme Coffee")
        names = lambda s: {t["name"] for t in self.ask(s, "tools/list")["result"]["tools"]}  # noqa: E731
        self.assertEqual(names(mcp.Server(self.levi, allow_llm=True)) - names(mcp.Server(self.levi)), {"levi_enrich", "levi_fill"})
        r = self.ask(mcp.Server(self.levi), "tools/call", name="levi_show", arguments={"company": "acme"})["result"]
        self.assertTrue(r["isError"])
        self.assertIn("Acme Coffee", r["content"][0]["text"])


class WebTests(Case):
    def setUp(self):
        super().setUp()
        self.cid = self.co("Acme <script>")
        self.srv = make_server(self.levi, 0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def call(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=5)
        h = {"Content-Type": "application/json"} | {k.replace("_", "-"): v for k, v in headers.items()}
        c.request(method, path, json.dumps(body) if body is not None else None, h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def test_pages(self):
        self.assertIn(b"<title>Levi</title>", self.call("GET", "/")[1])
        for p in ("/api/board", f"/api/company?id={self.cid}", "/api/digest?days=7"):
            self.assertEqual(self.call("GET", p)[0], 200, p)
        self.assertEqual(self.call("GET", "/api/company?id=999")[0], 400)

    def test_writes(self):
        self.assertEqual(self.call("POST", "/api/status", {"id": self.cid, "state": "contacted"})[0], 200)
        self.assertEqual(self.db.company(self.cid)["status"], "contacted")
        self.assertEqual(self.call("POST", "/api/status", {"id": self.cid, "state": "nonsense"})[0], 400)
        self.assertEqual(self.call("POST", "/api/note", {"id": self.cid, "kind": "call", "text": "hi", "follow_up": "2030-01-31"})[0], 200)
        self.assertGreater(self.db.touches(self.cid)[0]["due"], time.time())

    def test_other_websites_are_refused(self):
        body = {"id": self.cid, "state": "passed"}
        self.assertEqual(self.call("GET", "/api/board", Host="evil.example")[0], 403)
        self.assertEqual(self.call("POST", "/api/status", body, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("POST", "/api/status", body, Content_Type="text/plain")[0], 403)
        self.assertEqual(self.db.company(self.cid)["status"], "new")


if __name__ == "__main__":
    unittest.main()
