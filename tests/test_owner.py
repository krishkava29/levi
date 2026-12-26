"""levi owner: a sale counts only when a page really shows it is this company. No network, no LLM."""
import unittest
from unittest import mock

from tests.test_features import Case, REAL_READ_LISTS

from levi import digest as D, mcp, outreach as O, owner as OW
from levi.llm import LLMError
from levi.report import dossier_md

BUYER = {"name": "Big Trades Group", "backing": "Some Capital", "brands": ["https://bigtrades.com/brands"], "press": ["https://news.com/big-trades"]}
PAGES = {
    "https://bigtrades.com/brands": """<a href="https://www.acmeheating.com/?utm=1"><img alt="Acme"></a><a href="https://facebook.com/x">f</a>
        <a href="/brand/dunns">Dunn’s HVAC, Plumbing</a><h3>Davis Heating &amp; Cooling</h3><a href="mailto:a@b.c">m</a><a href="http://[bad">x</a>""",
    "https://bigtrades.com/brand/dunns": "Dunn’s HVAC joined Big Trades Group in 2024. It serves Anniston, Alabama.",
    "https://news.com/big-trades": "<a href='/r/1'>Big Trades Group Acquires Nick's Plumbing in Houston</a><a href='https://vendor.com'>ad</a>",
    "https://news.com/r/1": "Big Trades Group acquires Nick's Plumbing of Houston. More at www.nicksplumbing.com.",
}


class OwnerCase(Case):
    def setUp(self):
        super().setUp()
        self.pages = dict(PAGES)
        for p in (mock.patch.object(OW, "read_lists", REAL_READ_LISTS), mock.patch.object(OW, "buyers", lambda *a: [dict(BUYER, domain="bigtrades.com")]),
                  mock.patch.object(self.levi.http, "get", side_effect=lambda url, **k: (200, self.pages[url]) if url in self.pages else (404, ""))):
            p.start()
            self.addCleanup(p.stop)

    def check(self, cid, **kw):
        return OW.run(self.levi, [{"id": cid}], **({"ai": False} | kw))["companies"][0]


class NameTests(unittest.TestCase):
    def test_a_name_needs_more_than_one_common_word(self):
        self.assertEqual(OW.phrase("Sun Plumbing, Inc."), " sun plumbing ")
        self.assertEqual(OW.phrase("The Dunn’s HVAC Plumbing & Electrical"), " dunns hvac ")
        self.assertEqual(OW.phrase("Burns & McBride Home Comfort"), " burns mcbride ")
        self.assertIsNone(OW.phrase("Heating & Cooling Services"))
        self.assertFalse(OW.named_in(OW.phrase("Sun Plumbing"), "The sun shines on plumbing"))
        self.assertFalse(OW.named_in(None, "anything"))


class BuyerTests(unittest.TestCase):
    def test_a_buyer_is_nobody_to_call(self):
        known = [{"name": "Friendly Group", "domain": "friendlygroup.com"}, {"name": "Sila Services", "domain": "sila.com"}]
        for n in ("Friendly Home Services Group", "Sila Services"):
            self.assertTrue(OW.is_buyer(n, None, known), n)
        self.assertTrue(OW.is_buyer("FHSG", "https://www.friendlygroup.com/", known))
        for n in ("Friendly Plumbing", "Friendly", "Sila Roofing Services Group", "Home Services Group"):
            self.assertFalse(OW.is_buyer(n, "https://x.test", known), n)


class ListTests(OwnerCase):
    def test_a_link_on_the_brand_list_is_proof_and_beats_family_owned(self):
        cid = self.co("Acme Heating", website="https://acmeheating.com", ownership="family_owned")
        self.levi._apply_facts(cid, {"ownership": "family_owned"}, "seed")
        before = self.levi.score_company(cid).alpha
        self.assertEqual(self.check(cid)["verdict"], "sold")
        self.assertEqual(self.db.company(cid)["ownership"], "pe_backed")
        self.assertLess(self.db.leaderboard(cid=cid)[0]["alpha"], before)
        # later research that reads "family-owned" on the company's site must not undo it
        self.db.upsert_company({"name": "Acme Heating", "ownership": "family_owned"})
        self.levi._apply_facts(cid, {"ownership": "family_owned"}, "llm")
        self.assertEqual((self.db.company(cid)["ownership"], self.db.latest_signals(cid)["founder_owned"]), ("pe_backed", 0.0))
        self.assertIn("Ownership check: already sold", dossier_md(self.levi.dossier(cid)))
        self.assertEqual(len(O.hooks(self.levi, cid)["read_first"]), 1)
        self.assertEqual(D.build(self.levi)["first_calls"], [])

    def test_a_shared_name_needs_the_website_or_the_town(self):
        self.assertEqual(self.check(self.co("Dunn's HVAC", website="calldunns.com", city="Anniston"))["verdict"], "sold")
        self.assertEqual(self.check(self.co("Nick's Plumbing", website="nicksplumbing.com"))["verdict"], "sold")
        self.assertEqual(self.check(self.co("Davis Heating", website="davis.com", city="Camden"))["verdict"], "possible")

    def test_other_town_same_name_is_only_possible(self):
        cid = self.co("Dunns HVAC", website="dunns-ohio.com", city="Dayton")
        self.assertEqual(self.check(cid)["verdict"], "possible")
        self.assertIsNone(self.db.latest_signals(cid).get("founder_owned"))

    def test_links_in_a_press_listing_and_the_buyer_itself_do_not_count(self):
        self.assertEqual(self.check(self.co("Vendor Works", website="vendor.com"))["verdict"], "none")
        self.assertEqual(self.check(self.co("Big Trades Group", website="bigtrades.com"))["verdict"], "none")

    def test_the_announcement_names_whom_the_headline_does_not(self):
        self.pages["https://news.com/big-trades"] = "<a href='/r/2'>Big Trades Group Acquires Two Machine Shops</a><a href='/deals'>Acquisitions, mergers and takeovers</a>"
        self.pages["https://news.com/r/2"] = ("<p>Big Trades Group has acquired Able Tool of Dayton and Planet Products. It ships with Lunar Freight of Dayton.</p>")
        cid = self.co("Able Tool", city="Dayton", state="OH")
        fast = OW.run(self.levi, [{"id": cid}], ai=False, quick=True)  # nobody waits a minute for one company, but the answer says what is missing
        self.assertEqual((fast["companies"][0]["verdict"], fast["unread"]), ("none", 1))
        self.assertIn("Announcements by buyers not read yet: 1", OW.to_md(fast))
        self.assertEqual(self.check(cid)["verdict"], "sold")
        self.assertEqual(self.check(self.co("Able Tool Works", city="Tampa", state="FL"))["verdict"], "none")
        self.assertEqual(self.check(self.co("Lunar Freight", city="Dayton", state="OH"))["verdict"], "none", "named, but not in a sentence about a deal")

    def test_none_found_is_never_called_independent(self):
        self.pages["https://indie.com/"] = "<p>We have never been sold to private equity.</p>"
        cid = self.co("Indie Heating", website="indie.com")
        r = OW.run(self.levi, [{"id": cid}], ai=False)
        self.assertEqual(r["companies"][0]["verdict"], "none")
        self.assertIsNone(self.db.latest_signals(cid).get("founder_owned"))
        self.assertIn("not proof of independence", OW.to_md(r))
        self.assertIn("never been sold", OW.to_md(r))

    def test_own_homepage_linking_to_a_buyer(self):
        self.pages["https://quiet.com/"] = '<a href="https://www.bigtrades.com/careers">Careers</a>'
        cid = self.co("Quiet Heating", website="quiet.com")
        self.assertEqual(self.check(cid)["verdict"], "sold")
        self.assertEqual(self.check(cid, deep=False)["verdict"], "sold")  # the quick check must not forget it

    def test_silent_pages_are_reported(self):
        self.pages.clear()
        r = OW.run(self.levi, [{"id": self.co("Acme Heating", website="acmeheating.com")}], ai=False)
        self.assertEqual((r["buyers"], len(r["silent"])), (0, 2))
        self.assertIn("did not answer", OW.to_md(r))

    def test_dismissing_restores_and_is_remembered(self):
        cid = self.co("Acme Heating", website="acmeheating.com", ownership="family_owned")
        self.levi._apply_facts(cid, {"ownership": "family_owned"}, "seed")
        before = self.levi.score_company(cid).alpha
        self.check(cid)
        self.check(cid)  # a second run must not mistake "pe_backed" for the original answer
        OW.dismiss(self.levi, cid, "different Acme")
        self.assertEqual((self.db.company(cid)["ownership"], self.db.leaderboard(cid=cid)[0]["alpha"]), ("family_owned", before))
        self.assertEqual([e for e in self.db.events(cid) if e["kind"] == "sold"], [])
        self.assertEqual(self.check(cid)["verdict"], "none")
        with self.assertRaises(ValueError):
            OW.dismiss(self.levi, cid, "again")

    def test_unknown_owner_is_unknown_again_after_dismissing(self):
        cid = self.co("Acme Heating", website="acmeheating.com")
        before = self.db.leaderboard(cid=cid)[0]["alpha"]
        self.check(cid)
        OW.dismiss(self.levi, cid, "no")
        self.assertEqual(self.db.leaderboard(cid=cid)[0]["alpha"], before)

    def test_mcp_tool_spends_nothing(self):
        self.co("Acme Heating", website="acmeheating.com")
        r = mcp.Server(self.levi).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                         "params": {"name": "levi_owner", "arguments": {"company": "Acme Heating"}}})
        self.assertIn("already sold", r["result"]["content"][0]["text"])
        self.assertEqual(self.levi.llm.calls, 0)


class SearchTests(OwnerCase):
    QUOTE = "Zed Heating was acquired by Northwind Partners last spring"

    def setUp(self):
        super().setUp()
        self.cid = self.co("Zed Heating", website="zedheating.com", city="Toledo")
        self.pages["https://paper.com/a"] = f"<p>{self.QUOTE}, the Toledo firm said.</p>"

    def answer(self, **kw):
        s = {"buyer": "Northwind Partners", "url": "https://paper.com/a", "quote": self.QUOTE, "date": "2025-04"} | kw
        self.levi.llm.ask = mock.Mock(return_value={"sales": [s]})
        return self.check(self.cid, ai=True, again=True)

    def test_a_checked_quote_counts_and_is_kept(self):
        self.assertEqual(self.answer()["verdict"], "sold")
        self.levi.llm.ask = mock.Mock(side_effect=AssertionError("must not be asked again so soon"))
        self.assertEqual(self.check(self.cid, ai=True)["verdict"], "sold")

    def test_what_cannot_be_shown_is_only_possible(self):
        self.pages["https://paper.com/buys"] = "Toledo news. Zed Heating acquires Northwind Partners assets today"
        self.pages["https://paper.com/other"] = f"{self.QUOTE} in Reno"
        self.pages["https://paper.com/no"] = "Toledo: Zed Heating was never acquired by Northwind Partners at all"
        for kw, why in (({"quote": "Zed Heating was acquired by Northwind Partners in secret"}, "not on the page"),
                        ({"url": "https://gone.com/a"}, "could not be opened"), ({"url": "http://127.0.0.1/a"}, "no public web address"),
                        ({"buyer": "Someone Else"}, "name the buyer"), ({"url": "https://paper.com/other"}, "same name"),
                        ({"url": "https://paper.com/buys", "quote": "Zed Heating acquires Northwind Partners assets today"}, "may be the buyer"),
                        ({"url": "https://paper.com/no", "quote": "Zed Heating was never acquired by Northwind Partners at all"}, "state a sale")):
            r = self.answer(**kw)
            self.assertEqual(r["verdict"], "possible", kw)
            self.assertIn(why, r["evidence"][0]["why"])
        self.assertIsNone(self.db.latest_signals(self.cid).get("founder_owned"))

    def test_junk_and_failures(self):
        for junk in ({}, {"sales": None}, {"sales": ["x", {"buyer": ""}]}, []):
            self.levi.llm.ask = mock.Mock(return_value=junk)
            self.assertEqual(self.check(self.cid, ai=True, again=True)["verdict"], "none")
        self.levi.llm.ask = mock.Mock(side_effect=LLMError("down"))
        rows = [{"id": self.co(f"Firm{i} Heating")} for i in range(5)]
        self.assertIn("three failed calls", OW.run(self.levi, rows)["stopped"])
        self.assertEqual(self.levi.llm.ask.call_count, 3)

    def test_free_proof_saves_the_call(self):
        self.levi.llm.ask = mock.Mock(side_effect=AssertionError("not needed"))
        self.assertEqual(self.check(self.co("Acme Heating", website="acmeheating.com"), ai=True)["verdict"], "sold")


class BuyerFileTests(Case):
    def test_shipped_list_loads_and_users_can_add_and_replace(self):
        shipped = OW.buyers()
        self.assertTrue(len(shipped) >= 15 and all(b["domain"] for b in shipped))
        (self.tmp / "buyers.toml").write_text('[[buyer]]\nname="Vet Rollup"\nbrands=["https://vets.com/all"]\n[[buyer]]\nname="Sila Services"\nbrands=["https://x.com/b"]\n')
        mine = {b["name"]: b for b in OW.buyers(self.tmp)}
        self.assertEqual(len(mine), len(shipped) + 1)
        (self.tmp / "buyers.toml").write_text("[[buyer]\nname=")
        said = []
        self.assertEqual(len(OW.buyers(self.tmp, said.append)), len(shipped))
        self.assertIn("not valid TOML", said[0])
        self.assertEqual((mine["Vet Rollup"]["domain"], mine["Sila Services"]["brands"]), ("vets.com", ["https://x.com/b"]))


if __name__ == "__main__":
    unittest.main()
