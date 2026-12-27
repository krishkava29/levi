"""Where to hunt, before a search starts: one industry across the states, or one state across industries. Free, no AI, no network.

Everything is counted from the company directory and the staff plan filings on this computer. There is no overall score: each
column says one thing, and the person chooses which one matters. What the numbers cannot say is written next to them (`limits`).

Growth is the hard one. It compares a company's staff plan of 2020 with its newest one, and only for companies in the loan file.
Those were picked by what they were in 2020-21. A company known only from a plan filing is in the directory because its plan is
large today, so counting it would find growth that is not there.
"""
from __future__ import annotations

import csv
import heapq
import io
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path
from statistics import median

from . import directory as D
from . import plans as P
from .sites import STATE

ENOUGH = 20  # companies, before a middle, a share or a growth figure is shown
VERSION = 1  # of the file below
SIZE = ("min_jobs", "max_jobs", "min_revenue", "max_revenue")
SORTS = {"companies": ("n", True), "newer": ("newer", True), "size": ("median", True), "top10": ("top10", False), "growth": ("growth", True), "name": ("title", False)}
_one = threading.Lock()
_busy: set = set()
_failed: dict = {}


# ---------------------------------------------------------------- which company has which plan, worked out once per load
def path(home: Path) -> Path:
    return home / "markets.db"


def _stamp(home: Path) -> str:
    """Changes whenever the directory or the filings are loaded again."""
    d, p = D.about(home), P.about(home)
    return f"{VERSION} {d['loaded']} {d['firms']} {p['loaded']}"


def ready(home: Path) -> bool:
    if not path(home).exists():
        return False
    c = sqlite3.connect(f"{path(home).absolute().as_uri()}?mode=ro", uri=True, timeout=10)
    try:
        return c.execute("SELECT stamp FROM about").fetchone()[0] == _stamp(home)
    finally:
        c.close()


def link(home: Path, log=lambda m: None) -> int:
    """Look up the plan of every company in the loan file, the same way a company's own page does. About a minute, then kept."""
    for old in home.glob("markets.*.new"):  # left by a process that was stopped
        if time.time() - old.stat().st_mtime > 3600:
            old.unlink(missing_ok=True)
    new, stamp = home / f"markets.{os.getpid()}.new", _stamp(home)
    new.unlink(missing_ok=True)
    log("matching the directory with the staff plan filings; this is needed once after each load")
    c, p, out = D._open(home), P._open(home), sqlite3.connect(new)
    try:
        out.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; CREATE TABLE about (stamp TEXT); "
                          "CREATE TABLE links (firm INTEGER PRIMARY KEY, then_ INTEGER, now INTEGER, asof INTEGER, ended INTEGER, pair INTEGER);")
        seen, batch, n = set(), [], 0
        for i, r in enumerate(c.execute("SELECT id, legal, key, state, zip, city FROM firms WHERE id < ? ORDER BY jobs DESC, id", (D.FILED,))):
            if i % 500 == 0:
                time.sleep(0.001)  # let the web app answer in between
            x = P.look(p, r["legal"], r["state"], r["zip"], r["city"])
            if not x:
                continue
            who = (r["key"], r["state"], x["then"], x["now"])
            # one company, one vote: a firm with two addresses in the loan file has one plan
            pair = x["status"] == "filed" and (x["then"] or 0) >= P.LEAST and bool(x["now"]) and who not in seen
            seen.add(who)
            batch.append((r["id"], x["then"], x["now"], x["now_year"], x["status"] == "ended", pair))
        n = len(batch)
        out.executemany("INSERT INTO links VALUES (?,?,?,?,?,?)", batch)
        out.execute("INSERT INTO about VALUES (?)", (stamp,))
        out.commit()
        out.close()
        os.chmod(new, 0o600)
        os.replace(new, path(home))
        return n
    finally:
        for x in (c, p, out):
            x.close()
        new.unlink(missing_ok=True)


def link_later(home: Path) -> None:
    """In the background, once at a time. After a failure it waits ten minutes, so a full disk is not tried on every page view."""
    def work():
        try:
            link(home)
        except (OSError, sqlite3.Error, TypeError) as e:  # TypeError: a file was being replaced
            _failed[home] = time.time()
            print(f"could not match the directory with the plan filings: {e}", file=sys.stderr)
        finally:
            with _one:
                _busy.discard(home)
    with _one:
        if home in _busy or time.time() - _failed.get(home, 0) < 600:
            return
        _busy.add(home)
    threading.Thread(target=work, daemon=True, name="markets").start()


# ---------------------------------------------------------------- comparing
def _parts() -> dict:
    """A plan filing often names only a wider trade (541600). The directory counts it in each narrower one, and so does this."""
    out: dict = {}
    for c in D.naics():
        if len(c) == 6:
            for w in {c[:4] + "00", c[:5] + "0"} - {c}:
                out.setdefault(w, []).append(c)
    return out


def _sum(rows: list, everyone: list, plans: bool, linked: bool) -> dict:
    """`rows` are inside the size range; `everyone` is the head counts of the whole market."""
    heads = [r["jobs"] for r in rows if r["jobs"] and not r["odd"]]
    change = [r["now"] / r["then_"] - 1 for r in rows if r["pair"]]
    people = sum(everyone)
    return {"n": len(rows), "filed": sum(r["filed"] for r in rows),
            "newer": sum(r["filed"] or bool(r["fresh"]) for r in rows) if plans and linked else None,
            "median": round(median(heads)) if len(heads) >= ENOUGH else None,
            "top10": round(sum(heapq.nlargest(10, everyone)) / people, 4) if len(everyone) >= ENOUGH and people else None,
            "growth": round(median(change), 4) if len(change) >= ENOUGH else None, "growth_n": len(change) if linked else None,
            "ended": sum(bool(r["ended"]) for r in rows) if linked else None}


def compare(home: Path, by: str, q: dict, sort: str = "companies", reverse: bool = False, wait: bool = False, log=lambda m: None) -> dict:
    """`q` as the directory page takes it. `wait`: match the plan filings now when that was not done yet, instead of in the background."""
    if by not in ("state", "industry"):
        raise ValueError("compare by state or by industry")
    about, plans = D.about(home), P.about(home)
    if not about:
        D._open(home)  # says how to load it
    f = D.clean({k: q.get(k) for k in (*SIZE, "franchise", "naics" if by == "state" else "state")} | {"middle": True})
    if sort not in SORTS:
        raise ValueError("sort by " + ", ".join(SORTS))
    out = {"by": by, "filters": f, "sort": sort, "reverse": bool(reverse), "loaded": about, "newest": plans and plans["newest"], "plans": bool(plans), "working": False, "rows": [], "all": None,
           "unsorted": 0, "none": []}
    if not f.get("naics" if by == "state" else "state"):
        return out | {"limits": []}
    linked = bool(plans) and ready(home)
    if plans and not linked:
        if wait:
            link(home, log)
            linked = True
        else:
            link_later(home)
            out["working"] = True
    market, args = D._where({k: v for k, v in f.items() if k not in SIZE})
    inside, more = D._where({k: v for k, v in f.items() if k in (*SIZE, "middle")})
    c = D._open(home)
    try:
        if linked:
            c.execute("ATTACH ? AS m", (f"{path(home).absolute().as_uri()}?mode=ro",))
        found = c.execute(f"SELECT naics, state, jobs, odd, id >= {D.FILED} filed, ({inside}) inside, "
                          + (f"then_, now, asof >= {plans['newest'] - 1} fresh, ended, pair FROM firms LEFT JOIN m.links ON firm = id" if linked else
                             "NULL then_, NULL now, NULL fresh, NULL ended, NULL pair FROM firms") + f" WHERE {market}", more + args).fetchall()
    finally:
        c.close()
    parts, codes, rows, heads = _parts(), D.naics(), {}, {}
    for r in found:
        if by == "state":
            where = [r["state"]]
        else:
            where = [r["naics"]] if r["naics"] in codes and len(r["naics"]) == 6 else parts.get(r["naics"], ()) if r["filed"] else ()
            out["unsorted"] += bool(r["inside"]) and not where
        for k in where:
            if r["inside"]:
                rows.setdefault(k, []).append(r)
            if r["jobs"] and not r["odd"]:  # a lender's typing error of 500 people would be one of the ten largest
                heads.setdefault(k, []).append(r["jobs"])
    out["rows"] = [{"key": k, "title": STATE[k] if by == "state" else codes[k]["title"]} | _sum(v, heads.get(k, []), bool(plans), linked) for k, v in rows.items()]
    out["all"] = _sum([r for r in found if r["inside"]], [r["jobs"] for r in found if r["jobs"] and not r["odd"]], bool(plans), linked)
    if by == "state":
        out["none"] = sorted(set(STATE) - set(rows))
    order(out["rows"], sort, reverse)
    return out | {"limits": limits(out)}


def order(rows: list, sort: str, reverse: bool = False) -> None:
    key, down = SORTS[sort]
    rows.sort(key=lambda r: (-r["n"], r["title"]))
    rows.sort(key=lambda r: r[key] or 0 if key != "title" else r[key], reverse=down != reverse)
    rows.sort(key=lambda r: r[key] is None)  # what is not known goes last, whichever way it is sorted


def limits(r: dict) -> list[str]:
    """What these numbers cannot say, in the order a person should worry about it."""
    f, L = r["filters"], []
    span = f"{r['newest'] - 1}-{str(r['newest'])[2:]}" if r["newest"] else None
    if f.get("min_revenue") is not None or f.get("max_revenue") is not None:
        L.append("Revenue is an estimate, a wide range for each company. A company counts when the middle of its range is inside yours, so some here are really smaller or larger.")
    L.append("Companies are those with a loan over $150,000 in 2020-21" + (f", plus those known only from a staff plan filed for {span}" if r["plans"] else "") + ". It is not every company, and some have since closed or been sold.")
    if r["plans"]:
        L.append("The filings add more companies where staff plans are common, such as offices and clinics, and few where they are rare, such as restaurants. That makes some markets look larger than others."
                 + (" A filing that names only a wider industry counts in each of its parts, so rows overlap." if r["by"] == "industry" else ""))
    L.append("Size is the middle head count: from 2020-21 for the loan file" + (", and people in the plan for the rest. Not all staff are in a plan, so those companies look smaller than they are." if r["plans"] else "."))
    L.append("The share of the ten largest is of all sizes, whatever range you set. It is higher in a small market simply because there are fewer companies, so compare markets of similar size. "
             "Loan records stop at 500 people and one owner can hold several companies, so the true share is probably higher.")
    if r["plans"]:
        L.append(f"Growth is the middle change in people in the staff plan, 2020 to the newest filing ({span} for most), for companies in the loan file with both. It leaves out every company whose plan ended, by a sale, a closure or a "
                 "change of plan, so it shows those that lasted and is probably too rosy. A company can also grow its plan by letting more of its staff in, and 2020 was a pandemic year. "
                 "Companies known only from a filing are left out because they are listed for the size of their plan today.")
        L.append("Small differences in growth are chance. By drawing companies again and again, the figure moved by up to about 20 points either way with 20 companies behind it, 9 with 100 and 4 with 500.")
    return L + [f"A middle, a share or a growth figure is shown only when at least {ENOUGH} companies are behind it."]


# ---------------------------------------------------------------- showing it
def _pct(v, plus=False) -> str:
    n = None if v is None else round(v * 100)
    return "-" if n is None else f"{'+' if plus and n > 0 else ''}{n}%"


def _n(v) -> str:
    return "-" if v is None else f"{v:,}"


def to_text(r: dict, limit: int = 25) -> str:
    if not r["rows"]:
        return "No company matches. Try a wider size or another industry."
    L = [f"{r['all']['n']:,} companies in range." + (" The staff plan filings are being matched for the first time. Ask again in a minute for newer head counts and growth." if r["working"] else
         "" if r["plans"] else " Newer head counts and growth need the staff plan filings: `levi directory --plans` (free, about 460 MB)."), "",
         f"{'State' if r['by'] == 'state' else 'Industry':<44} {'Companies':>9} {'Newer count':>11} {'Middle size':>11} {'Ten largest':>11} {'Growth':>7}  {'Based on':>8} {'Plans ended':>11}"]
    for x in [*r["rows"][:limit], {"key": "", "title": "All of them"} | r["all"]]:
        name = f"{x['key']} {x['title']}".strip()
        L.append(f"{name[:44]:<44} {_n(x['n']):>9} {_n(x['newer']):>11} {_n(x['median']):>11} {_pct(x['top10']):>11} {_pct(x['growth'], True):>7}  {_n(x['growth_n']):>8} {_n(x['ended']):>11}")
    if len(r["rows"]) > limit:
        L.append(f"... and {len(r['rows']) - limit} more (--limit)")
    if r["none"]:
        L.append("No company in range in " + ", ".join(r["none"]) + ".")
    if r["unsorted"]:
        L.append(f"{r['unsorted']:,} companies give no industry, or a code that Census has retired. They are in the last line only.")
    return "\n".join([*L, "", "How to read this:", *("- " + t for t in r["limits"])])


def to_csv(r: dict) -> str:
    f = io.StringIO(newline="")
    w = csv.writer(f)
    w.writerow(["code" if r["by"] == "industry" else "state", "name", "companies_in_range", "of_these_only_from_plan_filings", "with_newer_head_count", "median_people", "ten_largest_share_of_people_all_sizes",
                "median_growth_of_plan_since_2020", "growth_based_on_companies", "plans_ended"])
    for x in r["rows"]:
        w.writerow([x[k] for k in ("key", "title", "n", "filed", "newer", "median", "top10", "growth", "growth_n", "ended")])
    w.writerows([[], *(["Note: " + t] for t in r["limits"])])
    return f.getvalue()
