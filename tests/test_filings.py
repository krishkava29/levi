"""levi filings: registry matching, openly hosted filings, and the folder. No network, no LLM."""
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from test_features import Case, ROOT

from levi import fdd, filings as F
from levi.llm import LLMError

SAMPLE = (ROOT / "tests/fixtures/fdd_sample.txt").read_text()


def filing(name="Acme Donuts", days_old=60):
    d = date.today() - timedelta(days=days_old)
    head = f"FRANCHISE DISCLOSURE DOCUMENT\n{name} Franchising LLC\nWe franchise {name} shops.\n"
    return head + SAMPLE.replace("May 31, 2025", f"{d:%B} {d.day}, {d.year}")


def listing(*rows):
    pad = [(f"Filler {i} Franchising, LLC", "4/1/2027") for i in range(250)]
    return "".join(f"<tr><td>{n}</td><td>{d}</td></tr>" for n, d in [*rows, *pad])


class MatchTests(unittest.TestCase):
    def test_names(self):
        for name, legal, want in (
                ("Ziggi's Coffee", "Ziggi's Coffee Franchise, LLC", "exact"),
                ("Face Foundrié", "Face Foundrie Franchising L.L.C.", "exact"),
                ("Hounds Town USA", "Hounds Town USA, LLC", "exact"),
                ("Summer Moon Coffee", "Summer Moon Franchising LLC", "likely"),
                ("Summer Moon Coffee", "Full Moon BBQ Franchising LLC", None),
                ("Prime Coffee", "Prime Franchising LLC", "likely"),
                ("Duck Donuts", "Hurts Donut Company, LLC", None),
                ("Acme", "Acme Plumbing Franchise LLC", None),   # another trade, another business
                ("Coffee House", "House Franchising LLC", None)):
            self.assertEqual(F.match(name, legal), want, (name, legal))

    def test_a_document_belongs_to_the_company_on_its_cover(self):
        self.assertTrue(F.names_company(filing("Summer Moon"), "Summer Moon Coffee"))
        self.assertFalse(F.names_company(filing("Zenith"), "Acme Donuts"))
        self.assertFalse(F.names_company(filing("Zenith") .replace("Zenith shops", "Zenith shops" + " x" * 3000 + " Acme Donuts"), "Acme Donuts"))


class FilingCase(Case):
    def setUp(self):
        super().setUp()
        self.cid = self.co("Acme Donuts", website="acmedonuts.com", model="franchisor")
        self.pages, self.docs = {}, {}
        for target, fn in ((self.levi.http, "get"),):
            p = mock.patch.object(target, fn, side_effect=lambda url, **k: (200, self.pages[url]) if url in self.pages else (404, ""))
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(fdd, "fetch", side_effect=self.fetch)
        self.fetched = p.start()
        self.addCleanup(p.stop)
        self.levi.http.allowed = lambda url: "forbidden" not in url

    def fetch(self, http, url):
        if url not in self.docs:
            raise fdd.FDDError("could not download it")
        return self.docs[url]

    def row(self):
        return self.db.leaderboard(cid=self.cid)[0]


class FindTests(FilingCase):
    def test_from_the_companys_own_franchise_page(self):
        self.pages = {"https://acmedonuts.com/": '<a href="/franchise">F</a><a href="/privacy.pdf">p</a>',
                      "https://acmedonuts.com/franchise": '<a href="/files/Acme-FDD.pdf">FDD</a><a href="/menu.pdf">menu</a>'}
        self.docs = {"https://acmedonuts.com/files/Acme-FDD.pdf": filing()}
        r = F.run(self.levi, [self.row()], ai=False)
        self.assertEqual(len(r["found"]), 1)
        self.assertEqual(self.fetched.call_count, 1)
        self.assertEqual(self.db.latest_signals(self.cid)["_fdd"]["financials"]["revenue"], 5_000_000)
        self.assertEqual(F.run(self.levi, [self.row()], ai=False)["current"], 1)  # and it is not looked for again

    def ai(self, *urls):
        self.levi.llm.ask = mock.Mock(return_value={"urls": list(urls)})
        return F.find(self.levi, self.row())

    def test_bad_candidates_are_refused_with_the_reason(self):
        self.docs = {"https://a.example/zenith.pdf": filing("Zenith"), "https://a.example/old.pdf": filing(days_old=900)}
        r = self.ai("https://www.restfinance.com/app/pdf/fdd/Acme-2026.pdf", "http://127.0.0.1/x.pdf",
                    "https://forbidden.example/x.pdf", "https://a.example/zenith.pdf", "https://a.example/old.pdf")
        self.assertIsNone(r["doc"])
        why = " | ".join(s["why"] for s in r["skipped"])
        for part in ("paying customers", "robots.txt", "another company", "it is old"):
            self.assertIn(part, why)
        self.assertEqual({c.args[1] for c in self.fetched.call_args_list}, set(self.docs))  # nothing refused was fetched

    def test_the_newest_filing_wins(self):
        self.docs = {"https://a.example/1.pdf": filing(days_old=400), "https://a.example/2.pdf": filing(days_old=30)}
        self.assertEqual(self.ai(*self.docs)["url"], "https://a.example/2.pdf")

    def test_downloads_are_capped(self):
        self.ai(*[f"https://a.example/{i}.pdf" for i in range(20)])
        self.assertEqual(self.fetched.call_count, F.MAX_DOWNLOADS)

    def test_a_failed_ai_search_is_tried_again_and_does_not_stop_the_rest(self):
        self.levi.llm.ask = mock.Mock(side_effect=LLMError("down"))
        other = self.co("Zenith Cafe", model="franchisor")
        rows = [self.row(), self.db.leaderboard(cid=other)[0]]
        r = F.run(self.levi, rows)
        self.assertEqual((len(r["todo"]), self.levi.llm.ask.call_count), (2, 1))
        self.assertIn("AI search stopped", r["note"])
        self.ai()
        self.levi.llm.ask.assert_called_once()
        F.run(self.levi, [self.row()])
        self.levi.llm.ask.assert_called_once()  # found nothing: not paid for again this month


class RegistryTests(FilingCase):
    def test_renewal_makes_an_up_to_date_filing_due_again(self):
        fdd.apply(self.levi, self.cid, fdd.parse(filing()), "x.pdf")
        self.pages[F.LIST_URL] = listing(("Acme Donuts Franchising, LLC", "4/2/2027"))
        self.assertEqual(F.run(self.levi, [self.row()], ai=False)["current"], 1)
        self.pages[F.LIST_URL] = listing(("Acme Donuts Franchising, LLC", "4/2/2028"))
        r = F.run(self.levi, [self.row()], ai=False)
        self.assertEqual(r["todo"][0]["registry"]["expires"], "2028-04-02")
        self.assertIn("fdd_renewed", [e["kind"] for e in self.db.events(self.cid)])
        self.assertIn('search "Acme Donuts Franchising, LLC"', F.to_md(r))

    def test_new_franchisors_are_only_those_after_the_first_reading(self):
        self.pages[F.LIST_URL] = listing()
        F.registry(self.levi)
        self.assertEqual(F.newly_listed(self.levi), [])
        self.pages[F.LIST_URL] = listing(("Newcomer Franchising &amp; Co", "4/2/2027"))
        F.registry(self.levi)
        self.assertEqual(F.newly_listed(self.levi), ["Newcomer Franchising & Co"])

    def test_a_changed_page_is_reported_not_trusted(self):
        self.pages[F.LIST_URL] = "<h1>Just a moment...</h1>"
        self.assertIn("did not answer", F.to_md(F.run(self.levi, [self.row()], ai=False)))


class InboxTests(FilingCase):
    def drop(self, name, text):
        (self.tmp / "in").mkdir(exist_ok=True)
        (self.tmp / "in" / name).write_bytes(b"%PDF-" + name.encode())
        self.docs[name] = text

    def read(self, n=-1):
        with mock.patch.object(fdd, "read_document", side_effect=lambda p: self.docs[Path(p).name]):
            return F.read_inbox(self.levi, self.tmp / "in")

    def test_sorts_filings_and_leaves_everything_else_alone(self):
        self.co("Zenith Cafe", model="franchisor")
        self.drop("a.pdf", filing("Acme Donuts", days_old=900))
        self.drop("b.pdf", filing("Zenith"))
        self.drop("c.pdf", filing("Unknown Brand"))
        self.drop("lease.pdf", "A lease agreement. " * 200)
        r = self.read()
        self.assertEqual({x["name"] for x in r["read"]}, {"Acme Donuts", "Zenith Cafe"})
        self.assertEqual((r["other"], [s["file"] for s in r["skipped"]]), (1, ["c.pdf"]))
        old = next(x for x in r["read"] if x["name"] == "Acme Donuts")
        self.assertTrue(any("look for a newer one" in w for w in old["doc"]["warnings"]))
        self.assertEqual(self.read()["read"], [])  # a second run does not read them again
        self.assertEqual(len(list((self.tmp / "in").iterdir())), 4)

    def test_an_older_filing_never_replaces_a_newer_one(self):
        fdd.apply(self.levi, self.cid, fdd.parse(filing(days_old=10)), "new.pdf")
        self.drop("old.pdf", filing(days_old=375))
        self.assertIn("already has a newer one", self.read()["skipped"][0]["why"])

    def test_not_a_folder(self):
        with self.assertRaises(ValueError):
            F.read_inbox(self.levi, self.tmp / "nope")


if __name__ == "__main__":
    unittest.main()
