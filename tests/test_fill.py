"""levi fill: a fact counts only when the cited page really says it. No network, no LLM."""
import unittest
from datetime import date
from unittest import mock

from tests.test_features import Case

from levi import fill as F, mcp
from levi.llm import LLMError
from levi.report import dossier_md

YEAR = date.today().year
PAGE = f"""<html><body><h1>Acme Saunas</h1><p>Acme Saunas is a <b>founder-owned</b> company. Rated 4.8 stars, based on 2,310 reviews.</p>
<p>In {YEAR}, revenue grew 42% to $12.5 million. We opened four new locations in {YEAR}. Memberships start at $99 per month.</p></body></html>"""


def fact(field, value, quote, url="https://acme.com/about", as_of=str(YEAR)):
    return {"field": field, "value": value, "quote": quote, "url": url, "as_of": as_of}


OWNER = fact("ownership", "founder_owned", "Acme Saunas is a founder-owned company")
GROWTH = fact("growth_rate_estimate", "42%", f"In {YEAR}, revenue grew 42% to $12.5 million")
RATING = fact("review_rating", "4.8", "Rated 4.8 stars, based on 2,310 reviews")
COUNT = fact("review_count", "2310", "Rated 4.8 stars, based on 2,310 reviews")


class FillCase(Case):
    def setUp(self):
        super().setUp()
        self.cid = self.co("Acme Saunas", website="https://www.acme.com")
        self.status, self.page = 200, PAGE
        p = mock.patch.object(self.levi.http, "get", side_effect=lambda url, **k: (self.status, self.page))
        self.get = p.start()
        self.addCleanup(p.stop)

    def why(self, f):
        return F.check(self.levi.http, self.db.company(self.cid), F.BY_FIELD[f["field"]], f)[1]

    def answer(self, *facts):
        self.levi.llm.ask = mock.Mock(return_value={"facts": list(facts)})
        return F.fill_company(self.levi, self.cid, limit=20)


class CheckTests(FillCase):
    def test_facts_on_the_page_count(self):
        for f in (OWNER, GROWTH, RATING, COUNT,
                  fact("revenue_reported_usd", "12500000", f"In {YEAR}, revenue grew 42% to $12.5 million"),
                  fact("new_locations_or_doors_12m", "4", f"We opened four new locations in {YEAR}"),
                  fact("recurring_model", "yes", "Memberships start at $99 per month")):
            self.assertEqual(self.why(f), "", f["field"])

    def test_an_invented_quote_does_not(self):
        self.assertIn("not on the page", self.why(fact("review_rating", "4.9", "Rated 4.9 stars by everyone")))

    def test_the_number_must_be_in_the_quote(self):
        self.assertIn("contain the number", self.why(GROWTH | {"value": "85%"}))
        self.assertIn("contain the number", self.why(RATING | {"value": "4.9"}))

    def test_misleading_quotes(self):
        for f, reason in (
                (fact("growth_rate_estimate", "300%", "three-year revenue growth of 300%"), "something else"),
                (fact("growth_rate_estimate", "20%", "revenue growth fell to 20% last year"), "decline"),
                (fact("new_locations_or_doors_12m", "9", "The company will open 9 new locations"), "something else"),
                (fact("revenue_reported_usd", "30000000", "with systemwide sales of $30 million"), "something else"),
                (fact("revenue_reported_usd", "50000000", "$50M In Annual Revenue Across locations"), "something else"),
                (fact("revenue_reported_usd", "75000000", "$75M+ Revenue increase across practices"), "something else"),
                (fact("ownership", "founder_owned", "It was founded by Jo Smith in 2012"), "does not state"),
                (fact("ownership", "founder_owned", "the brand is no longer founder-owned after the sale"), "opposite")):
            self.assertIn(reason, self.why(f), f["quote"])

    def test_stale_or_undated_figures(self):
        self.assertIn("out of date", self.why(GROWTH | {"as_of": str(YEAR - 5)}))
        self.assertIn("no date", self.why(GROWTH | {"as_of": None}))
        self.assertIn("does not mention", self.why(GROWTH | {"as_of": str(YEAR - 1)}))

    def test_another_companys_page(self):
        self.page = PAGE.replace("Acme Saunas", "Zenith Spas")
        self.assertIn("does not name", self.why(RATING | {"url": "https://reviews.example/zenith"}))

    def test_unreadable_page_is_said_plainly(self):
        self.status = 999
        self.assertIn("robots.txt", self.why(RATING))
        self.status = 403
        self.assertIn("could not be opened", self.why(RATING))

    def test_never_opens_private_addresses(self):
        for url in ("http://127.0.0.1/x", "http://localhost/x", "http://169.254.169.254/latest", "http://[::1]/", "file:///etc/passwd",
                    "http://router.local/", "http://2130706433/", "https://acme.com:8443/", "http://a:b@acme.com/", "http://[bad"):
            self.assertIn("public web address", self.why(RATING | {"url": url}), url)
        self.get.assert_not_called()

    def test_numbers(self):
        self.assertEqual(F.numbers("$12.5M, 2,310 reviews, 30K+ fans, 3 members"), [12.5e6, 2310, 30000, 3])
        self.assertEqual(F.numbers("1.2 billion"), [1.2e9])


class FillTests(FillCase):
    def test_confirmed_facts_move_the_score_and_the_rest_is_kept_apart(self):
        before = self.db.leaderboard(cid=self.cid)[0]
        r = self.answer(OWNER, GROWTH, RATING, COUNT, fact("capital_raised_usd", "5000000", "raised a round of $5 million"))
        self.assertEqual({i["field"] for i in r["added"]}, {"ownership", "growth_rate_estimate", "review_rating", "review_count"})
        self.assertEqual([h["field"] for h in r["held"]], ["capital_raised_usd"])
        sig = self.db.latest_signals(self.cid)
        self.assertAlmostEqual(sig["revenue_growth"], 0.42)
        self.assertEqual(sig["review_count"], 2310)
        self.assertNotIn("capital_raised", sig)
        self.assertGreater(self.db.leaderboard(cid=self.cid)[0]["coverage"], before["coverage"])
        md = dossier_md(self.levi.dossier(self.cid))
        self.assertIn("one-year growth: 42%", md)
        self.assertIn("not scored, the quote is not on the page", md)

    def test_a_rating_without_its_count_is_held(self):
        r = self.answer(RATING)
        self.assertEqual(r["added"], [])
        self.assertIn("number of reviews", r["held"][0]["why"])
        self.assertNotIn("review_rating", self.db.latest_signals(self.cid))

    def test_a_known_count_is_not_swapped_for_another_platforms(self):
        self.db.snap(self.cid, "review_count", 9000, source="seed")
        self.answer(COUNT)
        self.assertEqual(self.db.latest_signals(self.cid)["review_count"], 9000)

    def test_misses_are_not_paid_for_twice(self):
        self.answer()
        self.assertEqual(F.questions(self.levi, self.cid), [])
        self.assertTrue(F.questions(self.levi, self.cid, retry_days=0))
        self.assertEqual(self.answer(OWNER)["asked"], [])
        self.levi.llm.ask.assert_not_called()

    def test_only_missing_facts_are_asked(self):
        self.db.snap(self.cid, "founder_owned", True, source="seed")
        self.assertNotIn("ownership", [a.field for a, _ in F.questions(self.levi, self.cid, 20)])

    def test_software_is_not_asked_about_store_openings(self):
        self.db.upsert_company({"name": "Acme Saunas", "model": "vertical_saas"})
        self.assertNotIn("new_locations_or_doors_12m", [a.field for a, _ in F.questions(self.levi, self.cid, 20)])

    def test_malformed_answers_do_not_crash(self):
        for bad in ({}, {"facts": None}, {"facts": ["x", {"field": "ownership"}, {"field": "nope"}, {"field": "review_rating", "value": None}]}, []):
            self.levi.llm.ask = mock.Mock(return_value=bad)
            self.assertEqual(F.fill_company(self.levi, self.cid, retry_days=0)["added"], [])

    def test_run_respects_the_budget_and_stops_on_a_broken_backend(self):
        ids = [self.co(f"Company {w}") for w in ("Alpha", "Beta", "Gamma", "Delta", "Omega")]
        rows = [self.db.leaderboard(cid=i)[0] for i in ids]
        self.levi.s.max_llm_calls = 2
        self.levi.llm._codex = mock.Mock(return_value={"facts": []})
        r = F.fill(self.levi, rows, collect=False)
        self.assertEqual((r["calls"], self.levi.llm._codex.call_count), (2, 2))
        self.assertIn("budget", r["stopped"])
        self.levi.s.max_llm_calls = 99
        self.levi.llm._codex = mock.Mock(side_effect=LLMError("down"))
        self.assertIn("three failed calls", F.fill(self.levi, rows, collect=False)["stopped"])
        self.assertEqual(self.levi.llm._codex.call_count, 3)

    def test_probe_runs_once_per_thesis_and_leaves_room_for_research(self):
        self.db.upsert_company({"name": "Acme Saunas", "thesis": "sauna studios"})
        self.levi.ai_probe = mock.Mock()
        self.levi.llm.ask = mock.Mock(return_value={"facts": []})
        rows = self.db.leaderboard()
        self.levi.s.max_llm_calls = 1
        F.fill(self.levi, rows, collect=False)
        self.levi.ai_probe.assert_not_called()
        self.levi.s.max_llm_calls = 10
        F.fill(self.levi, rows, collect=False)
        self.levi.ai_probe.assert_called_once()

    def test_recent_free_signals_are_not_collected_again(self):
        self.levi.collect_free = mock.Mock()
        self.levi.llm.ask = mock.Mock(return_value={"facts": []})
        self.db.snap(self.cid, "_raw_free", None, raw={}, source="free")
        F.fill(self.levi, self.db.leaderboard())
        self.levi.collect_free.assert_not_called()

    def test_mcp_hides_it_unless_llm_tools_are_allowed(self):
        self.assertNotIn("levi_fill", mcp.Server(self.levi).tools)
        self.assertIn("levi_fill", mcp.Server(self.levi, allow_llm=True).tools)


if __name__ == "__main__":
    unittest.main()
