"""Research by someone's own assistant, and websites from open map data. No network, no AI, no DuckDB."""
import sqlite3
from unittest import mock

from levi import fill as F, mcp, places, sites
from levi.report import dossier_md
from tests.test_features import Case
from tests.test_fill import COUNT, GROWTH, OWNER, PAGE, RATING, YEAR, fact
from tests.test_mcp import Remote

HOME = "<title>Bright Air</title><p>Bright Air fixes air conditioners. 1 Main St, Austin, TX 78701</p>"


class SubmitTests(Case):
    def setUp(self):
        super().setUp()
        self.cid = self.co("Acme Saunas", website="https://www.acme.com", city="Austin", state="TX")
        p = mock.patch.object(self.levi.http, "get", side_effect=lambda url, **k: (200, PAGE))
        self.get = p.start()
        self.addCleanup(p.stop)

    def test_only_what_the_page_says_is_scored(self):
        r = F.submit(self.levi, self.cid, [OWNER, GROWTH, RATING, COUNT, fact("capital_raised_usd", "5000000", "raised a round of $5 million")], "Ana (Claude)")
        self.assertEqual({i["field"] for i in r["added"]}, {"ownership", "growth_rate_estimate", "review_rating", "review_count"})
        self.assertEqual(self.get.call_count, 1)  # one page, read once for five answers
        self.assertEqual(r["added"][0]["by"], "Ana (Claude)")
        self.assertAlmostEqual(self.db.latest_signals(self.cid)["revenue_growth"], 0.42)
        self.assertNotIn("capital_raised", self.db.latest_signals(self.cid))
        said = F.submitted_md(r)
        self.assertIn("Confirmed and scored: 4. Not scored: 1.", said)
        self.assertIn("the quote is not on the page", said)

    def test_what_levi_knows_from_elsewhere_stays(self):
        self.db.snap(self.cid, "founder_owned", False, source="seed")
        r = F.submit(self.levi, self.cid, [OWNER], "Claude")
        self.assertEqual((r["added"], r["known"]), ([], ["ownership"]))
        self.assertFalse(self.db.latest_signals(self.cid)["founder_owned"])
        self.get.assert_not_called()

    def test_a_checked_fact_can_be_renewed_but_not_spoiled(self):
        F.submit(self.levi, self.cid, [GROWTH], "Claude")
        r = F.submit(self.levi, self.cid, [GROWTH | {"value": "85%"}], "Claude")
        self.assertEqual(len(r["held"]), 1)
        self.assertAlmostEqual(self.db.latest_signals(self.cid)["revenue_growth"], 0.42)
        ck = self.db.latest_signals(self.cid)["_checked"]
        self.assertEqual((list(ck["added"]), ck["held"]), (["growth_rate_estimate"], {}))
        self.assertEqual(F.submit(self.levi, self.cid, [GROWTH], "Claude")["known"], [])

    def test_never_opens_private_addresses(self):
        r = F.submit(self.levi, self.cid, [RATING | {"url": "http://169.254.169.254/latest"}], "Claude")
        self.assertIn("public web address", r["held"][0]["why"])
        self.get.assert_not_called()

    def test_a_failed_try_does_not_stop_paid_research(self):
        F.submit(self.levi, self.cid, [GROWTH | {"value": "85%"}], "Claude")
        self.assertIn("growth_rate_estimate", [a.field for a, _ in F.questions(self.levi, self.cid, 99)])

    def test_the_brief_asks_for_the_website_first(self):
        self.assertNotIn("levi_suggest_website", F.brief(self.levi, self.cid))
        self.assertIn("ownership", F.brief(self.levi, self.cid, 99))
        self.assertIn("levi_suggest_website", F.brief(self.levi, self.co("Bright Air", city="Austin", state="TX")))


class SuggestTests(Case):
    def test_a_suggested_website_needs_proof(self):
        cid = self.co("Bright Air", city="Austin", state="TX")
        pages = {"https://brightair.example/": HOME, "https://zenith.example/": "<title>Zenith Spas</title>"}
        with mock.patch.object(self.levi.http, "get", side_effect=lambda url, **k: (200, pages[url]) if url in pages else (404, "")):
            for url, why in (("https://zenith.example/", "names both"), ("https://gone.example", "could not be opened"), ("https://www.yelp.com/biz/bright-air", "own website"),
                             ("http://127.0.0.1/", "own website"), ("https://user:pw@brightair.example/", "own website")):
                with self.assertRaisesRegex(ValueError, why):
                    sites.suggest(self.levi, cid, url)
            self.assertIsNone(self.db.company(cid)["website"])
            self.assertIn("Austin", sites.suggest(self.levi, cid, "brightair.example"))
            self.assertEqual(self.db.company(cid)["website"], "https://brightair.example/")
            with self.assertRaisesRegex(ValueError, "already has"):
                sites.suggest(self.levi, cid, "https://zenith.example/")
            with self.assertRaisesRegex(ValueError, "Add its city"):
                sites.suggest(self.levi, self.co("Clear Pipes"), "https://zenith.example/")


class MapTests(Case):
    ROWS = [("Bright Air, LLC", "http://www.bright-tx.example/austin", "Austin", "78701"), ("Bright Air", "https://other.example", "Dallas", "75201"),
            ("Bright Air Duct Cleaning", "https://ducts.example", "Austin", "78701"), ("Parobek Plumbing & Air", "https://parobek.example", "Bastrop", "78602"),
            ("Face Page", "https://www.facebook.com/x", "Austin", "78701"), ("No Host", "not a url", "Austin", "78701")] + \
           [(f"Chain of {w}", "https://chain.example/" + w, "Austin", "78701") for w in ("Ash", "Birch", "Cedar", "Dogwood", "Elm")]

    def setUp(self):
        super().setUp()
        self.rows = mock.patch.object(places, "_rows", side_effect=lambda levi, st: iter([self.ROWS])).start()
        mock.patch.object(places, "ready", return_value=True).start()
        self.addCleanup(mock.patch.stopall)

    def http(self, pages):
        return mock.Mock(get=lambda url, **kw: (200, pages[url]) if url in pages else (404, ""), reached=lambda: 0, landed=lambda u: None, stop=None)

    def urls(self, *a):
        return [p.url for p in places.lookup(self.tmp, *a)]

    def test_the_likeliest_place_comes_first(self):
        places.load(self.levi, "TX")
        self.assertEqual(self.urls("Bright Air", "Austin", "TX", "78701"), ["http://www.bright-tx.example/austin", "https://other.example", "https://ducts.example"])
        self.assertEqual(self.urls("Parobek Plumbing", "Bastrop", "TX", "78602"), ["https://parobek.example"])
        self.assertEqual(self.urls("Parobek Plumbing", "Bastrop", "TX", "75201"), [])
        self.assertEqual(self.urls("Chain of Elm", "Austin", "TX", "78701"), [])  # the franchisor's site is not the franchisee's
        self.assertEqual(self.urls("Face Page", "Austin", "TX", "78701"), [])
        cols = [r[1] for r in sqlite3.connect(places.path(self.tmp, "TX")).execute("PRAGMA table_info(places)")]
        self.assertEqual(cols, ["key", "name", "city", "zip", "url", "host"])  # no phone numbers, e-mails or people

    def test_a_listed_site_still_needs_proof(self):
        at = places.Place("http://bright-tx.example/", "Bright Air", "78701", True)
        ask = ("Bright Air", "Austin", "TX", "78701")
        self.assertEqual(sites.find(self.http({"https://bright-tx.example/": HOME}), *ask, listed=[at])[0], "https://bright-tx.example/")
        bare = self.http({"http://bright-tx.example/": "<title>Bright Air</title>Welcome"})
        self.assertIn("Overture Maps lists", sites.find(bare, *ask, listed=[at])[1])
        self.assertIsNone(sites.find(bare, *ask, listed=[at._replace(zip="75201")]))
        self.assertTrue(sites.find(bare, *ask, listed=[at._replace(name="Bright Holdings", same=False)]))  # the address carries the name
        other = self.http({"http://elm.example/": "<title>Bright Air</title>Welcome"})
        self.assertIsNone(sites.find(other, *ask, listed=[at._replace(url="http://elm.example/", same=False)]))
        self.assertIsNone(sites.find(self.http({"https://bright-tx.example/": "<title>Zenith Spas</title>Austin, TX 78701"}), *ask, listed=[at]))

    def test_terms_and_conditions_are_not_air_conditioning(self):
        self.assertFalse(sites._same_trade(" dream team media terms conditions ", "Dream Team", "Plumbing, Heating, and Air-Conditioning Contractors"))
        self.assertTrue(sites._same_trade(" we fix heating ", "Dream Team", "Plumbing, Heating, and Air-Conditioning Contractors"))

    def test_an_old_address_can_show_a_sale_or_a_closure(self):
        at = places.Place("http://bright-tx.example/", "Bright Air", "78701", True)
        def after(html, to=None):
            http = self.http({"https://bright-tx.example/": html})
            http.landed = lambda u: to
            return sites.afterlife(http, [at], "Bright Air", "TX", "78701", "Heating and air conditioning")
        new = "<title>Big Cooling &amp; Heating</title>Air conditioning repair"
        self.assertEqual(after(new, "https://bigcooling.test/austin"), {"from": "bright-tx.example", "to": "https://bigcooling.test/austin", "title": "Big Cooling & Heating"})
        for html, to in ((new, None), (new, "https://facebook.com/x"),
                         ("<title>Casino</title>", "https://spin.test/")):
            self.assertIsNone(after(html, to), html)
        self.assertEqual(after("<title>Bright Air</title> new home of our heating team", "https://brightair.test/")["own"], "https://brightair.test/")
        self.assertEqual(after("<title>Brightworks</title>Heating repair", "https://brightworks.test/x")["own"], "https://brightworks.test/")
        self.assertEqual(after('<script>window.onload=function(){window.location.href="/lander"}</script>'), {"gone": "https://bright-tx.example/"})

    def test_a_practice_under_another_name(self):
        self.assertEqual(sites.people("Joseph J Cusumano D D S & David R Stuver D.D.S. PC"), [("joseph", "cusumano"), ("david", "stuver")])
        self.assertEqual(sites.people("Aspen Dental of Eastern Virginia"), [])
        self.assertEqual(places.name_key("Daniel M. Etheridge D.d.s., P.c"), places.name_key("DANIEL M ETHERIDGE DDS PC"))
        ask, at = ("Ann B Lee D D S", "Austin", "TX", "78701"), places.Place("https://smile.example/", "Ann B. Lee, Dds", "78701", True)
        page = lambda t: self.http({"https://www.smile.example/": t})  # noqa: E731
        self.assertIn("ZIP code 78701", sites.find(page("Dentist. Dr. Ann Lee, Austin, TX 78701"), *ask, listed=[at])[1])
        self.assertIn("under this name", sites.find(page("Your family dentist, Austin, TX 78701"), *ask, listed=[at], category="Offices of Dentists")[1])
        self.assertIsNone(sites.find(page("Zenith Spas, Austin, TX 78701"), *ask, listed=[at], category="Offices of Dentists"))
        self.assertIsNone(sites.proof("Ann Lee, hairdresser, Austin, TX 78701", *ask), "a namesake without the title")
        self.assertIsNone(sites.find(page("Situs slot dentist, Austin, TX 78701"), *ask, listed=[at], category="Offices of Dentists"), "taken over by spam")

    def test_a_site_that_turns_programs_away_is_passed_on_unread(self):
        at = places.Place("https://bright-tx.example/", "Bright Air", "78701", True)
        class No:
            def get(self, *a, **k): return 403, ""
        self.assertIn("has not read it", sites.find(No(), "Bright Air", "Austin", "TX", "78701", listed=[at])[1])
        self.assertIsNone(sites.find(No(), "Bright Air", "Austin", "TX", "78701", listed=[at._replace(zip="75201")]))

    def test_a_state_name_identifies_nobody(self):
        page = "Texas Auto Credit, 1 Main St, El Paso, TX 79915"
        self.assertIsNone(sites.proof(page, "Texas Mechanical Contractors", "El Paso", "TX", "79915"))
        self.assertIsNotNone(sites.proof("Stans, 1 Main St, El Paso, TX 79915", "Stans Heating & Air", "El Paso", "TX", "79915"))

    def test_loaded_once_and_only_when_it_pays(self):
        few = [self.db.company(self.co(f"Company {w}", city="Austin", state="TX")) for w in ("Alpha", "Beta")]
        self.assertEqual(places.prepare(self.levi, few), set())
        many = few + [self.db.company(self.co(f"Company {w}", city="Austin", state="TX")) for w in ("Gamma", "Delta", "Omega")]
        self.assertEqual(places.prepare(self.levi, many), {"TX"})
        self.assertEqual((places.prepare(self.levi, few), self.rows.call_count), ({"TX"}, 1))
        with mock.patch.dict("os.environ", LEVI_MAPS="off"):
            self.assertEqual(places.prepare(self.levi, many), set())

    def test_no_map_data_is_no_disaster(self):
        self.rows.side_effect = RuntimeError("down")
        rows = [self.db.company(self.co(f"Company {w}", city="Austin", state="TX")) for w in ("Alpha", "Beta", "Gamma", "Delta", "Omega")]
        self.assertEqual(places.prepare(self.levi, rows), set())
        self.assertEqual([p.name for p in self.tmp.glob("places*")], [])

    def test_run_uses_the_map(self):
        cid = self.db.upsert_company({"name": "Bright Air", "city": "Austin", "state": "TX", "profile": {"directory": {"zip": "78701"}}})
        self.levi.http = self.http({"https://www.bright-tx.example/": HOME})
        self.assertEqual(sites.run(self.levi, [self.db.company(cid)])["found"], [])
        places.load(self.levi, "TX")  # a miss without the map is looked for again with it
        self.assertEqual(sites.run(self.levi, [self.db.company(cid)])["found"][0]["url"], "https://www.bright-tx.example/")

    def test_only_overtures_own_files_are_read(self):
        host, index = "https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/release/2026-12-16.0/theme=places/", places.CATALOG + "2026-12-16.0/places/place/collection.json"
        item = {"bbox": [-120, 25, -90, 40], "assets": {"aws": {"href": host + "a.parquet"}}}
        web = {places.CATALOG + "catalog.json": {"latest": "2026-12-16.0"}, index: {"links": [{"rel": "item", "href": "./0/0.json"}, {"rel": "item", "href": "./1/1.json"}]},
               index.replace("collection.json", "0/0.json"): item, index.replace("collection.json", "1/1.json"): item | {"bbox": [0, 40, 20, 60]}}
        self.levi.http.json = lambda url, **k: web.get(url)
        self.assertEqual(places._files(self.levi, places._area("TX")), [host + "a.parquet"])
        for bad in ("https://evil.example/a.parquet", host + "a'); COPY x TO 'y.parquet"):
            item["assets"]["aws"]["href"] = bad
            with self.assertRaises(RuntimeError):
                places._files(self.levi, places._area("TX"))
        web[places.CATALOG + "catalog.json"] = {"latest": "../../x"}
        with self.assertRaises(RuntimeError):
            places._files(self.levi, places._area("TX"))


class AssistantTests(Remote):
    def setUp(self):
        super().setUp()
        self.person("admin")
        ana, look = self.person("analyst"), self.person("viewer")
        self.token, self.viewer = self.connect(ana, write=True)[2]["access_token"], self.connect(look)[2]["access_token"]
        self.cid = self.co("Acme Saunas", website="https://www.acme.com", city="Austin", state="TX")

    def test_research_from_question_to_score(self):
        self.assertIn("Acme Saunas", self.tool(self.viewer, "levi_research")[1])
        self.assertIn("review_rating", self.tool(self.viewer, "levi_research", company="Acme Saunas", limit=20)[1])
        with mock.patch("levi.http.Http.get", return_value=(200, PAGE)):
            self.assertTrue(self.tool(self.viewer, "levi_submit_facts", company="Acme Saunas", facts=[GROWTH])[0])
            wrong, said = self.tool(self.token, "levi_submit_facts", company="Acme Saunas", facts=[GROWTH])
        self.assertFalse(wrong, said)
        self.assertIn("42%", said)
        self.assertIn("(Claude)", self.db.latest_signals(self.cid)["_checked"]["added"]["growth_rate_estimate"]["by"])
        self.assertIn("added checked facts", [r["action"] for r in self.db.all("SELECT * FROM audit")])

    def test_facts_are_checked_for_shape(self):
        for facts in ([], [GROWTH] * 11, ["x"], [{"field": "ownership"}], [GROWTH | {"field": "ebitda"}], [GROWTH | {"extra": "x"}], [GROWTH | {"quote": 5.5}]):
            self.assertTrue(self.tool(self.token, "levi_submit_facts", company="Acme Saunas", facts=facts)[0], facts)

    def test_a_memo_carries_its_writer(self):
        memo = {"headline": "Loved local brand", "thesis": "Strong reviews.", "key_risks": ["One site", " "]}
        self.assertFalse(self.tool(self.token, "levi_save_memo", company="Acme Saunas", **memo)[0])
        kept = self.levi.dossier(self.cid)["memo"]
        self.assertEqual(kept["key_risks"], ["One site"])
        self.assertIn("(Claude)", kept["by"])
        self.assertIn("Loved local brand", dossier_md(self.levi.dossier(self.cid)))
        self.assertTrue(self.tool(self.token, "levi_save_memo", company="Acme Saunas", **memo | {"key_risks": []})[0])
        self.assertTrue(self.tool(self.viewer, "levi_save_memo", company="Acme Saunas", **memo)[0])

    def test_the_prompt_names_real_tools(self):
        text = mcp.PROMPTS["research"][3]
        for t in ("levi_show", "levi_research", "levi_submit_facts"):
            self.assertIn(t, text)
        self.assertIn(str(YEAR), F.brief(self.levi, self.cid))
