"""Comparing markets: small made-up loans and plan filings; no network."""
import io
import sqlite3
import threading
import time
from contextlib import redirect_stdout
from unittest import mock

from levi import cli, mcp
from levi import directory as D
from levi import markets as M
from tests import test_directory as T
from tests.test_app import ServerCase
from tests.test_directory import DirectoryCase, loan

class MarketCase(DirectoryCase):
    file, plans = T.PlanTests.file, T.PlanTests.plans  # not the class itself, whose tests would run twice

    def fill(self, filings=True):
        """25 firms in Texas and 21 in Ohio; in Texas 22 plans went on (each +50%), 2 ended, 1 never was."""
        tx = [loan(f"TEXAS AIR {i:03d} LLC", 20 + i) for i in range(25)]
        oh = [loan(f"OHIO AIR {i:03d} LLC", 40, state="OH", city="AKRON", zip5="44301") for i in range(21)]
        rest = [loan("OHIO TYPO", 500, 200_000, state="OH", city="AKRON", zip5="44301"), loan("LONE DENTIST", 9, naics="621210"), loan("OLD CODE", 30, naics="722110"),
                loan("BIG SHOP", 300, 8_000_000, naics="332710"), loan("UTAH TACO", 30, naics="238220", state="UT", city="PROVO", zip5="84601", FranchiseName="AIR KING")]
        D.build(self.tmp, self.sba(tx + oh + rest))
        if filings:
            then = [{"name": f"TEXAS AIR {i:03d} LLC", "ein": f"1000000{i:02d}", "people": 20} for i in range(24)] + [{"name": "NEWCOMER INC", "ein": "300000001", "people": 10, "code": "238220"}]
            now = [{"name": f"TEXAS AIR {i:03d} LLC", "ein": f"1000000{i:02d}", "people": 30} for i in range(22)]
            now += [{"name": "NEWCOMER INC", "ein": "300000001", "people": 400, "code": "238220"}, {"name": "WIDE WORKS INC", "ein": "300000002", "people": 25, "code": "332700"}]
            self.plans(then, now)

    def go(self, by="state", **q):
        opts = {k: q.pop(k) for k in ("sort", "reverse") if k in q}
        r = M.compare(self.tmp, by, q, wait=True, **opts)
        return r, {x["key"]: x for x in r["rows"]}


class CompareTests(MarketCase):
    def test_states(self):
        self.fill()
        r, by = self.go(naics="238220")
        self.assertEqual([x["key"] for x in r["rows"]], ["TX", "OH", "UT"])
        tx, oh, ut = by["TX"], by["OH"], by["UT"]
        self.assertEqual((tx["n"], tx["filed"], tx["newer"], tx["growth_n"], tx["ended"]), (26, 1, 23, 22, 2))
        self.assertEqual(tx["growth"], 0.5)  # not the newcomer's 40-fold: it is listed because of what it is today
        self.assertEqual(tx["median"], 32)  # 20 to 44, and 400
        self.assertEqual(tx["top10"], round((400 + sum(range(36, 45))) / (sum(range(20, 45)) + 400), 4))
        self.assertEqual((oh["n"], oh["median"], oh["newer"], oh["growth"]), (22, 40, 0, None))
        self.assertEqual(oh["top10"], round(400 / 840, 4))  # the 500 that a lender typed is not one of the ten largest
        self.assertEqual((ut["n"], ut["median"], ut["top10"], ut["growth"]), (1, None, None, None))  # one company is no market
        self.assertEqual((r["all"]["n"], r["all"]["growth_n"], len(r["none"]), "UT" in r["none"]), (49, 22, 48, False))

    def test_a_size_range_limits_the_companies_and_not_the_ten_largest(self):
        self.fill()
        whole = self.go(naics="238220")[1]["TX"]
        r, by = self.go(naics="238220", min_jobs="25", max_jobs=100)
        self.assertEqual((by["TX"]["n"], by["TX"]["top10"]), (20, whole["top10"]))
        self.assertEqual(by["TX"]["growth_n"], 17)
        self.assertIsNone(by["TX"]["growth"])  # 17 are too few
        self.assertNotIn("UT", self.go(naics="238220", franchise="none")[1])

    def test_a_revenue_range_wants_the_middle_and_the_directory_shows_the_same_companies(self):
        self.fill()
        for q in ({"min_revenue": 6e6}, {"min_revenue": 1e6, "max_revenue": 9e6}, {}):
            r, by = self.go("industry", state="TX", **q)
            for code, x in by.items():
                self.assertEqual(x["n"], D.search(self.tmp, D.clean({"naics": code, "state": "TX", "middle": "1", **q}))["total"], (code, q))
        wide = D.clean({"min_revenue": 6e6, "middle": 1})
        self.assertTrue(wide["middle"])
        self.assertNotIn("middle", D.clean({"middle": 1}))

    def test_industries(self):
        self.fill()
        r, by = self.go("industry", state="TX")
        self.assertEqual((by["238220"]["n"], by["621210"]["n"]), (26, 1))
        self.assertEqual((by["332710"]["n"], by["332710"]["filed"]), (2, 1))  # a filing under 332700 may be a machine shop
        self.assertEqual(by["332721"]["n"], 1)
        self.assertNotIn("722110", by)
        self.assertEqual((r["unsorted"], r["all"]["n"]), (1, 30))  # and there each company counts once
        self.assertIn("rows overlap", " ".join(r["limits"]))

    def test_order(self):
        self.fill()
        keys = lambda **o: [x["key"] for x in self.go(naics="238220", **o)[0]["rows"]]  # noqa: E731
        self.assertEqual(keys(sort="name"), ["OH", "TX", "UT"])
        self.assertEqual(keys(sort="size"), ["OH", "TX", "UT"])
        self.assertEqual(keys(sort="top10"), ["OH", "TX", "UT"])  # the most fragmented first
        self.assertEqual(keys(sort="top10", reverse=True), ["TX", "OH", "UT"])  # unknown stays last
        with self.assertRaisesRegex(ValueError, "sort by"):
            keys(sort="best")

    def test_the_text_says_what_is_missing(self):
        self.fill()
        said = M.to_text(self.go(naics="238220", min_revenue=1e6)[0])
        for words in ("Revenue is an estimate", "2020-21", "whose plan ended", "probably too rosy", "Not all staff", "where staff plans are common", "at least 20 companies", "No company in range in AK"):
            self.assertIn(words, said)
        self.assertRegex(said, r"TX Texas +2\d +2\d")
        self.assertNotIn("score", said.lower())

    def test_without_filings_there_is_no_growth(self):
        self.fill(filings=False)
        r, by = self.go(naics="238220")
        self.assertEqual((by["TX"]["n"], by["TX"]["newer"], by["TX"]["growth"], r["plans"]), (25, None, None, False))
        self.assertIn("levi directory --plans", M.to_text(r))
        self.assertFalse(M.path(self.tmp).exists())

    def test_without_a_directory_or_a_market(self):
        with self.assertRaisesRegex(ValueError, "not on this computer"):
            self.go(naics="238220")
        self.fill(filings=False)
        self.assertEqual(self.go()[0]["rows"], [])
        with self.assertRaisesRegex(ValueError, "which US state"):
            self.go("industry", state="ZZ")


class LinkTests(MarketCase):
    def test_kept_until_something_is_loaded_again(self):
        self.fill()
        with mock.patch.object(M, "link", wraps=M.link) as link:
            self.go(naics="238220")
            self.go("industry", state="TX")
            self.assertEqual(link.call_count, 1)
            self.assertEqual(M.path(self.tmp).stat().st_mode & 0o777, 0o600)
            self.fill()
            self.assertFalse(M.ready(self.tmp))
            self.go(naics="238220")
            self.assertEqual(link.call_count, 2)
        self.assertEqual(list(self.tmp.glob("markets.*.new")), [])

    def test_one_plan_has_one_vote(self):
        D.build(self.tmp, self.sba([loan("TWO SITES INC", 40), loan("TWO SITES INC", 50, zip5="78750")]))
        self.plans([{"name": "TWO SITES INC", "ein": "100000001", "people": 20}], [{"name": "TWO SITES INC", "ein": "100000001", "people": 30}])
        x = self.go(naics="238220")[1]["TX"]
        self.assertEqual((x["n"], x["newer"], x["growth_n"]), (2, 2, 1))

    def test_in_the_background_once(self):
        self.fill()
        hold, real = threading.Event(), M.link
        with mock.patch.object(M, "link", side_effect=lambda home: hold.wait(5) and real(home)) as link:
            for _ in range(3):
                r = M.compare(self.tmp, "state", {"naics": "238220"})
                self.assertEqual((r["working"], r["rows"][0]["n"], r["rows"][0]["newer"], r["rows"][0]["growth_n"]), (True, 26, None, None))
            self.assertIn("Ask again in a minute", M.to_text(r))
            hold.set()
            self.wait()
            self.assertEqual(link.call_count, 1)
        r = M.compare(self.tmp, "state", {"naics": "238220"})
        self.assertEqual((r["working"], r["rows"][0]["growth"]), (False, 0.5))

    def test_a_failure_is_not_tried_on_every_visit(self):
        self.fill()
        with mock.patch.object(M, "link", side_effect=sqlite3.OperationalError("disk full")) as link, mock.patch("sys.stderr", io.StringIO()):
            for _ in range(2):
                M.compare(self.tmp, "state", {"naics": "238220"})
                self.wait()
            self.assertEqual(link.call_count, 1)

    def wait(self):
        for _ in range(500):
            if self.tmp not in M._busy:
                return
            time.sleep(0.01)
        self.fail("the matching did not end")


class DoorTests(ServerCase, MarketCase):
    public = "https://levi.fund.test"
    """The same table through the web app, the assistant's tool and the command line."""

    def test_web(self):
        self.person("admin")
        who = self.person("viewer")
        get = lambda q, cookie=who: self.req("GET", "/api/markets?" + q, cookie=cookie)  # noqa: E731
        self.assertEqual(get("compare=state&naics=238220"), (200, {"loaded": None}))
        self.assertEqual(get("compare=state", None)[0], 401)
        self.fill()
        M.link(self.tmp)
        r = get("compare=state&naics=238220&sort=growth")[1]
        self.assertEqual((r["rows"][0]["key"], r["rows"][0]["growth"], r["industries"][0]["code"], r["enough"]), ("TX", 0.5, "238220", 20))
        self.assertEqual(get("compare=industry")[1]["rows"], [])
        for bad in ("compare=x", "compare=state&naics=abc", "compare=industry&state=TX&sort=best"):
            self.assertEqual(get(bad)[0], 400, bad)

    def test_tool(self):
        self.fill()
        M.link(self.tmp)
        run = mcp.Server(self.levi).tools["levi_markets"]
        self.assertEqual(run[5], "read")
        self.assertIn("TX Texas", run[4]({"industry": "hvac"}))
        self.assertIn("238220 Plumbing", run[4]({"state": "TX", "sort": "size"}))
        for bad in ({}, {"industry": "hvac", "state": "TX"}, {"industry": "zzzz"}):
            with self.assertRaises(ValueError):
                run[4](bad)

    def test_command(self):
        self.fill()
        out, file = io.StringIO(), self.tmp / "m.csv"
        with mock.patch.object(cli, "_levi", return_value=self.levi), redirect_stdout(out):
            cli.main(["markets", "hvac", "--max-people", "100"])
            cli.main(["markets", "--state", "TX", "--csv", str(file)])
            for bad in (["markets"], ["markets", "hvac", "--state", "TX"], ["markets", "zzzz"]):
                with self.assertRaises(SystemExit):
                    cli.main(bad)
        self.assertRegex(out.getvalue(), r"TX Texas +25 ")
        lines = file.read_text().splitlines()
        self.assertTrue(lines[0].startswith("code,name,companies_in_range"))
        self.assertTrue(any(x.startswith("238220,") and ",26,1,23," in x for x in lines))
        self.assertIn("Note: ", lines[-1])
