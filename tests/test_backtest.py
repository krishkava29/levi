import json
import tempfile
import unittest
import urllib.parse
from datetime import date
from pathlib import Path

from levi import backtest as B


class FakeHttp:
    """Answers by URL substring; records every URL asked for."""

    def __init__(self, routes):
        self.routes = routes
        self.urls = []

    def get(self, url, **kw):
        self.urls.append(url)
        for key, body in self.routes.items():
            if key in url:
                if callable(body):
                    body = body(url)
                return (200, body if isinstance(body, str) else json.dumps(body))
        return (404, "")

    def json(self, url, **kw):
        status, text = self.get(url, **kw)
        return json.loads(text) if status == 200 and text else None

    def add_secret(self, value):
        pass


def deal(name="Acme", outcome="acquired", when="2024-06-15", **kw):
    return B.Deal(name=name, outcome=outcome, event_date=B.parse_date(when), **kw)


class Dates(unittest.TestCase):
    def test_months_before_clamps_month_end(self):
        self.assertEqual(B.months_before(date(2024, 3, 31), 1), date(2024, 2, 29))
        self.assertEqual(B.months_before(date(2023, 3, 31), 1), date(2023, 2, 28))
        self.assertEqual(B.months_before(date(2024, 6, 15), 18), date(2022, 12, 15))


class DealSet(unittest.TestCase):
    def write(self, text, suffix=".csv"):
        f = tempfile.NamedTemporaryFile("w", suffix=suffix, delete=False)
        f.write(text)
        f.close()
        return f.name

    def test_reads_csv_skips_comments_and_parses_manual_signals(self):
        p = self.write("# comment\nname,outcome,event_date,website,sig_review_count,sig_founder_owned\n"
                       "Acme,acquired,2024-06-15,acme.com,420,yes\n# another\nBeta,control,2024-06-15,,,\n")
        deals = B.load_deals(p)
        self.assertEqual([d.name for d in deals], ["Acme", "Beta"])
        self.assertEqual(deals[0].manual, {"review_count": 420.0, "founder_owned": True})
        self.assertEqual(deals[1].manual, {})

    def test_rejects_bad_rows_with_row_numbers(self):
        p = self.write("name,outcome,event_date,sig_made_up\nAcme,bought,2024-06-15,\nBeta,control,soon,\n"
                       "Gamma,control,2024-01-01,3\n")
        with self.assertRaises(ValueError) as e:
            B.load_deals(p)
        msg = str(e.exception)
        self.assertIn("row 1", msg)
        self.assertIn("row 2", msg)
        self.assertIn("unknown signal column sig_made_up", msg)

    def test_template_round_trips(self):
        p = Path(tempfile.mkdtemp()) / "deals.csv"
        B.write_template(p)
        self.assertEqual(B.load_deals(p), [])


class Leakage(unittest.TestCase):
    def test_evidence_after_as_of_is_dropped(self):
        d = deal()
        as_of = d.as_of(18)
        ev = [B.Evidence("open_roles", 12, as_of, "t"),
              B.Evidence("site_expansion", 0.9, date(2024, 1, 1), "t")]  # after as-of
        r = B.score_deal(d, as_of, ev, None)
        self.assertIn("open_roles", r.values)
        self.assertNotIn("site_expansion", r.values)
        self.assertTrue(any(s == "site_expansion" for s, _ in r.dropped))

    def test_ai_signals_excluded_unless_hand_safe(self):
        d = deal(manual={"ai_share_of_voice": 0.5, "founder_owned": True})
        r = B.score_deal(d, d.as_of(18), [], None)
        self.assertNotIn("ai_share_of_voice", r.values)
        self.assertIn("founder_owned", r.values)
        r2 = B.score_deal(d, d.as_of(18), [], None, allow_ai_signals=True)
        self.assertIn("ai_share_of_voice", r2.values)


class Stats(unittest.TestCase):
    def test_auc(self):
        self.assertEqual(B.auc([3, 4], [1, 2]), 1.0)
        self.assertEqual(B.auc([1, 2], [3, 4]), 0.0)
        self.assertEqual(B.auc([2, 2], [2, 2]), 0.5)
        self.assertIsNone(B.auc([], [1]))

    def test_summary_finds_the_separating_signal(self):
        results = []
        for i in range(30):
            for outcome, vel in (("acquired", 300 + i * 10), ("control", 20 + i)):
                d = deal(f"{outcome}{i}", outcome, pair_id=str(i))
                results.append(B.score_deal(d, d.as_of(18), [
                    B.Evidence("review_velocity", vel, d.as_of(18), "t"),
                    B.Evidence("local_pack", False, d.as_of(18), "t")], None))
        s = B.summarise(results)
        self.assertGreater(s["auc_score"], 0.9)
        self.assertEqual(s["pair_win_rate"], 1.0)
        self.assertEqual(s["signals"][0]["signal"], "review_velocity")
        self.assertEqual(s["acquired_flagged"], 30)  # every bought company beat 3 in 4 controls
        self.assertEqual(s["lift"], 2.0)
        self.assertIn("Strong", B.verdict(s))

    def test_warns_when_data_availability_explains_the_result(self):
        results = []
        for i in range(25):
            a, c = deal(f"a{i}"), deal(f"c{i}", "control")
            results.append(B.score_deal(a, a.as_of(18), [
                B.Evidence("review_velocity", 100, a.as_of(18), "t"),
                B.Evidence("open_roles", 80, a.as_of(18), "t")], None))
            results.append(B.score_deal(c, c.as_of(18), [B.Evidence("review_velocity", 100, c.as_of(18), "t")], None))
        s = B.summarise(results)
        self.assertTrue(any("Data availability alone" in w for w in s["warnings"]))

    def test_warns_on_small_sample(self):
        a, c = deal(), deal("B", "control")
        s = B.summarise([B.score_deal(a, a.as_of(18), [], None), B.score_deal(c, c.as_of(18), [], None)])
        self.assertTrue(any("Small sample" in w for w in s["warnings"]))


class Collectors(unittest.TestCase):
    def test_website_history_ignores_captures_after_as_of(self):
        rows = [["timestamp"]] + [[f"2022{m:02d}01000000"] for m in range(1, 13)] \
            + [[f"2023{m:02d}01000000"] for m in range(1, 13)] + [["20240301000000"]]
        http = FakeHttp({"cdx/search/cdx": rows})
        pit = B.PointInTime(http)
        d = deal(website="acme.com", when="2024-06-30")  # as-of 2022-12-30 at 18 months
        ev, info = pit.website_history(d, d.as_of(18))
        self.assertIn("to=20221230", http.urls[0])
        self.assertEqual(info["months_recent"], 12)
        self.assertEqual(ev, [])  # no prior-year captures before 2022, so no growth figure

    def test_hn_query_is_bounded_by_dates(self):
        http = FakeHttp({"hn.algolia.com": {"nbHits": 7}})
        d = deal()
        ev, _ = B.PointInTime(http).hn_mentions(d, d.as_of(18))
        q = urllib.parse.parse_qs(urllib.parse.urlparse(http.urls[0]).query)
        self.assertIn(f"created_at_i<={B.epoch(d.as_of(18))}", q["numericFilters"][0])
        self.assertEqual(ev[0].value, 7)

    def test_wikipedia_created_after_as_of_counts_as_absent(self):
        http = FakeHttp({"wikipedia.org": {"query": {"pages": {"12": {"revisions": [{"timestamp": "2024-01-02T00:00:00Z"}]}}}}})
        d = deal()
        ev, _ = B.PointInTime(http).wikipedia_then(d, d.as_of(18))
        self.assertIs(ev[0].value, False)

    def reviews_http(self, pages):
        def answer(url):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            i = int(q.get("next_page_token", ["0"])[0])
            body = {"reviews": pages[i]}
            if i + 1 < len(pages):
                body["serpapi_pagination"] = {"next_page_token": str(i + 1)}
            return body
        return FakeHttp({"engine=google_maps_reviews": answer,
                         "engine=google_maps": {"place_results": {"data_id": "x", "reviews": 100, "title": "Acme"}}})

    def test_reviews_counted_back_to_as_of(self):
        d = deal(when="2024-06-15")  # as-of 2022-12-15
        pages = [[{"iso_date": "2024-05-01", "rating": 5}] * 30,
                 [{"iso_date": "2023-01-01", "rating": 5}] * 10 + [{"iso_date": "2022-10-01", "rating": 4}] * 6
                 + [{"iso_date": "2021-06-01", "rating": 3}]]
        ev, info = B.PointInTime(self.reviews_http(pages), "k").reviews_then(d, d.as_of(18))
        got = {e.signal: e.value for e in ev}
        self.assertEqual(got["review_count"], 60)  # 100 today minus 40 posted after as-of
        self.assertEqual(got["review_velocity"], 6)
        self.assertTrue(info["complete"])

    def test_reviews_unknown_when_page_cap_hit(self):
        d = deal(when="2024-06-15")
        pages = [[{"iso_date": "2024-05-01", "rating": 5}] * 20] * 5
        ev, info = B.PointInTime(self.reviews_http(pages), "k", max_review_pages=2).reviews_then(d, d.as_of(18))
        self.assertEqual(ev, [])
        self.assertFalse(info["complete"])

    def test_serpapi_budget_is_a_hard_cap(self):
        d = deal(when="2024-06-15")
        pages = [[{"iso_date": "2024-05-01", "rating": 5}] * 20] * 9
        http = self.reviews_http(pages)
        pit = B.PointInTime(http, "k", max_review_pages=9, max_serpapi_calls=3)
        ev, info = pit.reviews_then(d, d.as_of(18))
        self.assertEqual(ev, [])  # ran out before reaching as-of: unknown, not a number
        self.assertEqual(pit.serpapi_calls, 3)
        self.assertEqual(len([u for u in http.urls if "serpapi" in u]), 3)
        ev, info = pit.reviews_then(d, d.as_of(18))
        self.assertEqual(info, {"skipped": "SerpAPI budget spent"})

    def test_hopeless_review_history_stops_after_one_page(self):
        d = deal(when="2024-06-15")  # as-of 2022-12-15
        busy = [{"iso_date": f"2026-11-{day:02d}", "rating": 5} for day in range(1, 21)]  # 20 a month
        pit = B.PointInTime(self.reviews_http([busy] * 30), "k", max_review_pages=15)
        ev, info = pit.reviews_then(d, d.as_of(18))
        self.assertEqual(info["pages"], 1)
        self.assertEqual(pit.serpapi_calls, 2)  # place search + one review page
        self.assertEqual(ev, [])

    def test_api_key_never_cached_or_returned(self):
        from levi.http import Http
        from levi.db import DB
        from levi.config import Settings
        import tempfile
        from pathlib import Path
        from unittest import mock
        h = Http(Settings(), DB(Path(tempfile.mkdtemp()) / "t.db"))
        h.add_secret("SECRET123")
        class R:
            status = 200
            headers = {}
            def read(self, n=-1): return b'{"next": "https://serpapi.com/x?api_key=SECRET123"}'
            def geturl(self): return "https://elsewhere.test/?api_key=SECRET123"
            def __enter__(self): return self
            def __exit__(self, *a): pass
        with mock.patch("levi.http._open", return_value=R()):
            status, text = h.get("https://serpapi.com/search.json?api_key=SECRET123", cache_days=1)
        self.assertNotIn("SECRET123", text)
        rows = list(h.db.conn.execute("SELECT value FROM cache"))
        self.assertTrue(rows and all("SECRET123" not in r[0] for r in rows))

    def test_location_growth_from_archived_pages(self):
        def cdx(url):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            return [["timestamp", "statuscode"], [q["to"][0] + "000000", "200"]]

        def page(url):
            ts = url.split("/web/")[1][:8]
            n = 9 if ts >= "20221201" else 5
            if "/locations/" in url:
                return "".join(f'<a href="/locations/site-{i}">x</a>' for i in range(n))
            return "<html>home</html>"
        http = FakeHttp({"cdx/search/cdx": cdx, "/web/": page})
        d = deal(website="acme.com", when="2024-06-15")  # as-of 2022-12-15
        ev, info = B.PointInTime(http).homepage_then(d, d.as_of(18))
        got = {e.signal: e.value for e in ev}
        self.assertEqual(info["locations_then_now"], [5, 9])
        self.assertEqual(got["new_locations_12m"], 4)
        r = B.score_deal(d, d.as_of(18), ev, None)
        self.assertIn("new_locations_12m", r.values)  # measured from archives, so allowed

    def test_thin_evidence_is_inconclusive_not_no_edge(self):
        s = {"auc_score": 0.5, "median_coverage": 0.02}
        self.assertIn("Inconclusive", B.verdict(s))
        s = {"auc_score": 0.5, "median_coverage": 0.3, "distinct_scores": 1}
        self.assertIn("Inconclusive", B.verdict(s))
        s = {"auc_score": 0.5, "median_coverage": 0.4, "distinct_scores": 9}
        self.assertIn("No edge", B.verdict(s))

    def test_job_titles_from_archived_greenhouse(self):
        html = ('<div class="opening"><a href="/acme/jobs/123">Senior Controller</a></div>'
                '<div class="opening"><a href="/acme/jobs/124">Store <b>Manager</b></a></div>')
        self.assertEqual(B.job_titles("greenhouse", "acme", html), ["Senior Controller", "Store Manager"])


class ArchiveOutage(unittest.TestCase):
    """'The archive did not answer' must never be scored as 'this company has no history'."""

    class Down(FakeHttp):
        def __init__(self, routes, bad=lambda url: True, status=429):
            super().__init__(routes)
            self.bad, self.status = bad, status

        def get(self, url, **kw):
            if "web.archive.org" in url and self.bad(url):
                self.urls.append(url)
                return self.status, ""
            return super().get(url, **kw)

    def run_with(self, http, n=6, **kw):
        deals = [deal(f"C{i}", ("acquired", "control")[i % 2], website=f"c{i}.com") for i in range(n)]
        pit = B.PointInTime(http, **kw)
        return pit, B.run(deals, pit, log=lambda m: None)

    def test_outage_leaves_companies_out_and_stops_asking(self):
        http = self.Down({"hn.algolia.com": {"nbHits": 0}})
        pit, results = self.run_with(http, serpapi_key=None)
        s = B.summarise(results)
        self.assertEqual((s["incomplete"], s["n_acquired"], s["auc_score"]), (6, 0, None))
        self.assertIn("Not finished", B.verdict(s))
        self.assertEqual(sum("web.archive.org" in u for u in http.urls), B.GIVE_UP_AFTER)
        B.save(results, s, tempfile.mkdtemp(), lookback=18, thesis=None)

    def test_one_unanswered_company_does_not_spoil_the_rest(self):
        http = self.Down({"hn.algolia.com": {"nbHits": 0}, "cdx": [["timestamp"]]}, bad=lambda u: "c0.com" in u, status=0)
        s = B.summarise(self.run_with(http)[1])
        self.assertEqual((s["incomplete"], s["n_acquired"], s["n_control"]), (1, 2, 3))
        self.assertTrue(any("Run the same command again" in w for w in s["warnings"]))

    def test_no_copies_is_an_answer(self):
        for status in (404, 403):
            s = B.summarise(self.run_with(self.Down({"hn.algolia.com": {"nbHits": 0}}, status=status))[1])
            self.assertEqual((s["incomplete"], s["n_acquired"]), (0, 3))

    def test_searches_already_paid_for_do_not_count_against_the_cap(self):
        http = FakeHttp({"serpapi.com": {"ok": 1}})
        http.cached = lambda url, days: "old" in url
        pit = B.PointInTime(http, "KEY", max_serpapi_calls=1)
        self.assertTrue(pit._serp({"q": "old"}) and pit._serp({"q": "old"}) and pit._serp({"q": "new"}))
        self.assertIsNone(pit._serp({"q": "newer"}))
        self.assertEqual(pit.serpapi_calls, 1)

    def test_published_rating_is_used_with_the_date_of_the_copy(self):
        ld = '<script type="application/ld+json">{"aggregateRating":{"ratingValue":"4.8","reviewCount":"1,250"}}</script>'
        http = FakeHttp({"cdx/search/cdx": [["timestamp", "statuscode"], ["20220901000000", "200"]], "/web/": ld})
        d = deal(website="acme.com")
        got = {e.signal: e for e in B.PointInTime(http).homepage_then(d, d.as_of(18))[0]}
        self.assertEqual((got["review_count"].value, str(got["review_count"].evidence_date)), (1250, "2022-09-01"))
        self.assertLess(got["review_rating"].value, 4.8)


class ShippedDealSet(unittest.TestCase):
    def test_home_trades_set_is_balanced_and_sourced(self):
        deals = B.load_deals(Path(__file__).parents[1] / "data/backtest/verified/multi_site_home_trades.csv")
        sold = [d for d in deals if d.outcome == "acquired"]
        self.assertEqual((len(sold), len(deals)), (59, 118))
        self.assertEqual(len({d.website for d in deals}), 118)
        self.assertTrue(all(d.source_url.startswith("https://") and d.acquirer for d in sold))
        pairs = {}
        for d in deals:
            if d.pair_id:
                pairs.setdefault(d.pair_id, []).append((d.outcome, d.event_date))
        for pid, rows in pairs.items():
            self.assertEqual(sorted(o for o, _ in rows), ["acquired", "control"], pid)
            self.assertEqual(len({day for _, day in rows}), 1, pid)


class EndToEnd(unittest.TestCase):
    def test_offline_cli_writes_report(self):
        tmp = Path(tempfile.mkdtemp())
        rows = ["name,outcome,event_date,pair_id,source_url,sig_review_count,sig_review_velocity,sig_open_roles"]
        for i in range(6):
            rows.append(f"Bought {i},acquired,2024-0{i + 1}-01,{i},https://example.com/{i},{900 + i},{200 + i},{12 + i}")
            rows.append(f"Control {i},control,2024-0{i + 1}-01,{i},,{80 + i},{10 + i},{1 + i % 2}")
        (tmp / "deals.csv").write_text("\n".join(rows) + "\n")
        from levi import cli
        import os
        os.environ["LEVI_HOME"] = str(tmp / "home")
        cli.main(["backtest", str(tmp / "deals.csv"), "--offline", "--out", str(tmp / "out")])
        report = (tmp / "out" / "backtest_report.md").read_text()
        data = json.loads((tmp / "out" / "backtest_results.json").read_text())
        self.assertIn("Strong", report)
        self.assertIn("[Bought 0](https://example.com/0)", report)
        self.assertEqual(data["summary"]["pair_win_rate"], 1.0)


if __name__ == "__main__":
    unittest.main()
