"""Get franchise filings onto the right companies with as little human work as the rules allow. Mostly zero tokens.

State registries do not let programs fetch filings: checked in December 2026, Wisconsin's search and documents sit behind
a bot challenge, Indiana's and NASAA's behind a CAPTCHA, Minnesota refuses, California's robots.txt says no. Levi does not
work around any of that. It automates what is left:

  1. Wisconsin's open list of active registrations: who is registered, under which legal name, and who just renewed
  2. filings hosted openly: the franchisor's own site, then web search (SerpAPI key), then an AI search (one call)
  3. for the rest, the exact name to type into the registry, and a folder Levi reads and sorts by itself
"""
from __future__ import annotations

import hashlib
import re
import time
import unicodedata
import urllib.parse
from datetime import date, datetime
from html import unescape
from pathlib import Path
from urllib.parse import urljoin

from . import fdd
from . import prompts as P
from .db import DB, LEGAL, domain_of, slugify
from .fill import _public
from .llm import BudgetExceeded, LLMError

LIST_URL = "https://apps.dfi.wi.gov/apps/FranchiseEFiling/activeFilings.aspx"
SEARCH_URL = "https://apps.dfi.wi.gov/apps/FranchiseSearch/MainSearch.aspx"
# These sell filings or keep them for subscribers. A guessable link does not make a file free.
PAID_HOSTS = ("restfinance.com", "scribd.com", "franchisehelp.com", "researchforsale.com")
FRESH_DAYS = 550    # a filing is renewed yearly; older than about 18 months it no longer describes the business
RENEW_DAYS = 330
RETRY_DAYS = 30
MAX_DOWNLOADS = 4   # per company
FOREVER = 1e6

GENERIC = LEGAL | set("franchise franchises franchising franchisor franchisors system systems international global worldwide us "
                      "america american north enterprises brand brands development spv spe l c s a and of concepts".split())
TRADE = set("coffee house pizza chicken wings hot burger burgers grill kitchen cafe restaurant restaurants bar bakery studio "
            "studios fitness pilates yoga gym sauna spa wellness hydration car wash cleaning plumbing heating air services "
            "service daycare salon factory yemeni".split())


def _words(name: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()  # Foundrié files as Foundrie
    return [w for w in slugify(plain).split("-") if w]


# ---------------------------------------------------------------- 1. the public list
def match(name: str, legal: str) -> str | None:
    """'exact', 'likely' (only trade words such as 'coffee' are missing from the legal name) or None."""
    mine, theirs = set(_words(name)) - LEGAL, set(_words(legal))
    if not mine or theirs - mine - GENERIC:
        return None  # another word in the legal name means another business
    if mine <= theirs:
        return "exact"
    core = mine - TRADE
    return "likely" if core and core <= theirs and max(map(len, core)) >= 5 else None


def registry(levi) -> list[dict]:
    """[{name, expires}] from one page, remembered for six days. Empty when the page did not answer or changed shape."""
    status, page = levi.http.get(LIST_URL, cache_days=6, timeout=40)
    rows = [{"name": unescape(n).strip(), "expires": datetime.strptime(d, "%m/%d/%Y").date().isoformat()}
            for n, d in re.findall(r"<td>([^<]+)</td>\s*<td>(\d{1,2}/\d{1,2}/\d{4})</td>", page if status == 200 else "")]
    if len(rows) < 200:
        return []
    key, now = DB.key("registry", "wi"), time.time()
    old = levi.db.cache_get(key, FOREVER)
    seen = (old or {}).get("seen", {})
    levi.db.cache_put(key, {"since": (old or {}).get("since", now),
                            "seen": seen | {r["name"]: now for r in rows if r["name"] not in seen}})
    return rows


def newly_listed(levi, days: int = 30) -> list[str]:
    """Franchisors that appeared on the list after Levi first read it: brands that just started franchising, mostly."""
    d = levi.db.cache_get(DB.key("registry", "wi"), FOREVER) or {"since": 0, "seen": {}}
    return sorted(n for n, ts in d["seen"].items() if ts > d["since"] and ts > time.time() - days * 86400)


def link_registry(levi, companies: list, rows: list[dict]) -> None:
    for c in companies:
        hits = [(match(c["name"], r["name"]), r) for r in rows]
        best = [r | {"match": m} for want in ("exact", "likely") for m, r in hits if m == want]
        if not best:
            continue
        best = max((b for b in best if b["match"] == best[0]["match"]), key=lambda b: b["expires"])
        old = levi.db.latest_signals(c["id"]).get("_registry")
        renewed = bool(old) and best["expires"] > old["expires"]
        if renewed:
            levi.db.add_event(c["id"], "fdd_renewed", f"{best['name']} renewed its franchise registration in Wisconsin", SEARCH_URL,
                              key=f"wi {best['name']} {best['expires']}")
        if not old or renewed or old["name"] != best["name"]:
            levi.db.snap(c["id"], "_registry", None, raw=best | {"state": "Wisconsin", "renewed": time.time() if renewed else None},
                         source="registry")


# ---------------------------------------------------------------- 2. filings hosted openly
def franchisors(levi, thesis: str | None = None) -> list[dict]:
    return [r for r in levi.db.leaderboard(thesis, limit=100_000, include_passed=False)
            if r["model"] == "franchisor" or "franchis" in (r["category"] or "").lower()]


def issued_on(doc: dict) -> date | None:
    try:
        return datetime.strptime(re.sub(r"\s+", " ", doc.get("issued") or ""), "%B %d, %Y").date()
    except ValueError:
        return None


def due(levi, cid: int) -> bool:
    sig = levi.db.latest_signals(cid)
    held, when = sig.get("_fdd"), levi.db.last_seen(cid, "_fdd")
    if not held:
        return True
    d = issued_on(held)
    return d is None or (date.today() - d).days > RENEW_DAYS or ((sig.get("_registry") or {}).get("renewed") or 0) > when


def names_company(text: str, name: str) -> int:
    """How often the cover and first pages name this company; 0 when the cover does not."""
    words = [w for w in _words(name) if w not in LEGAL]
    while len(words) > 1 and words[-1] in TRADE:  # 'Summer Moon Coffee' files as 'Summer Moon'
        words.pop()
    phrase = f"-{'-'.join(words)}-"
    slug = lambda t: f"-{'-'.join(_words(t))}-"  # noqa: E731
    return slug(text[:12000]).count(phrase) if phrase in slug(text[:4000]) else 0


def own_site(http, website: str | None) -> list[str]:
    """Filing links on the franchisor's own homepage and franchise pages."""
    d = domain_of(website)
    if not d:
        return []
    base = f"https://{d}/"
    home = http.get(base)[1]

    def links(page, at):
        out = []
        for h in re.findall(r"""href=["']([^"']+)["']""", page):
            try:
                out.append(urljoin(at, unescape(h)).split("#")[0])
            except ValueError:
                continue
        return out

    def ours(u):
        host = domain_of(u) or ""
        return host == d or host.endswith("." + d)
    first = links(home, base)
    pages = [u for u in dict.fromkeys(first) if ours(u) and "franchis" in u.lower() and not u.lower().endswith(".pdf")][:3]
    found = first + [u for p in pages for u in links(http.get(p)[1], p)]
    return list(dict.fromkeys(u for u in found if re.search(r"fdd|disclosure", urllib.parse.unquote(u), re.I)
                              and re.search(r"\.pdf\b|/s/|download", u, re.I)))


def web_search(http, key: str | None, name: str) -> list[str]:
    if not key:
        return []
    q = urllib.parse.urlencode({"engine": "google", "q": f'"{name}" "franchise disclosure document" filetype:pdf', "num": 10, "api_key": key})
    j = http.json(f"https://serpapi.com/search.json?{q}", cache_days=RETRY_DAYS) or {}
    return [r["link"] for r in j.get("organic_results", []) if r.get("link")]


def ai_search(llm, name: str, legal: str | None) -> list[str]:
    out = llm.ask(f"Find direct links to the franchise disclosure document (FDD) PDF of '{name}'{f' ({legal})' if legal else ''}, newest first. "
                  "Only files anyone can open without paying, signing up or logging in, such as the franchisor's own site. "
                  "An empty list is a good answer.",
                  {"type": "object", "properties": {"urls": {"type": "array", "items": {"type": "string"}}}},
                  purpose="find_fdd", tier="fast", web=True, system=P.SYSTEM)
    urls = out.get("urls") if isinstance(out, dict) else None
    return [u for u in urls if isinstance(u, str)] if isinstance(urls, list) else []


def judge(levi, row, text: str, by_hand: bool = False) -> tuple[dict | None, str]:
    """(parsed filing, "") when it is this company's and worth using, else (None, why not)."""
    doc = fdd.parse(text)
    if not names_company(text, row["name"]):
        return None, "it is another company's filing"
    d = issued_on(doc)
    if d is None and not by_hand:
        return None, "it has no readable issue date"
    if d and (date.today() - d).days > FRESH_DAYS:
        if not by_hand:
            return None, f"it is old (issued {doc['issued']}); to use it anyway: levi fdd \"{row['name']}\" <link>"
        doc["warnings"].append(f"this filing was issued {doc['issued']}: look for a newer one")
    held = issued_on(levi.db.latest_signals(row["id"]).get("_fdd") or {})
    if d and held and d <= held:
        return None, f"Levi already has the filing issued {held:%B %-d, %Y}" if d == held else "Levi already has a newer one"
    if not doc["outlets"] and not doc["financials"]:
        return None, "nothing in it could be read"
    return doc, ""


def find(levi, row, ai: bool = True) -> dict:
    """Look for an openly hosted filing and put it on record. Only ai=True can spend a call."""
    legal = (levi.db.latest_signals(row["id"]).get("_registry") or {}).get("name")
    tried, skipped = set(), []
    sources = [lambda: own_site(levi.http, row["website"]), lambda: web_search(levi.http, levi.s.serpapi_key, row["name"])]
    if ai:
        sources.append(lambda: ai_search(levi.llm, row["name"], legal))
    # an AI search that fails raises here, before the search is recorded as done, so it is tried again next time
    for source in sources:
        best = None
        for url in source():
            if url in tried or len(tried) >= MAX_DOWNLOADS or not _public(url):
                continue
            host = domain_of(url) or ""
            if any(host == h or host.endswith("." + h) for h in PAID_HOSTS):
                skipped.append({"url": url, "why": "the site keeps filings for paying customers"})
                continue
            tried.add(url)
            try:
                if not levi.http.allowed(url):
                    raise fdd.FDDError("robots.txt asks bots not to read it")
                doc, why = judge(levi, row, fdd.fetch(levi.http, url))
            except (ValueError, OSError) as e:
                doc, why = None, str(e)
            if doc and (best is None or issued_on(doc) > issued_on(best[0])):
                best = (doc, url)
            elif not doc:
                skipped.append({"url": url, "why": why})
        if best:
            fdd.apply(levi, row["id"], best[0], best[1])
            return {"doc": best[0], "url": best[1], "skipped": skipped}
    levi.db.snap(row["id"], "_fdd_tried", None, raw={"skipped": skipped, "ai": ai}, source="filings")
    return {"doc": None, "url": None, "skipped": skipped}


# ---------------------------------------------------------------- 3. the folder
def read_inbox(levi, folder: str | Path) -> dict:
    """Sort the PDFs a person saved from a registry onto the right companies. Files are read, never moved or changed."""
    p = Path(folder).expanduser()
    if not p.is_dir():
        raise ValueError(f"{p} is not a folder")
    rows, read, skipped, other = franchisors(levi), [], [], 0
    for f in sorted(x for x in p.iterdir() if x.is_file() and x.suffix.lower() == ".pdf"):
        key = DB.key("fdd_file", hashlib.sha256(f.read_bytes()).hexdigest())
        if levi.db.cache_get(key, FOREVER):
            continue
        try:
            text = fdd.read_document(f)
        except (ValueError, OSError) as e:
            if "pdftotext" in str(e):
                raise ValueError(str(e)) from e
            skipped.append({"file": f.name, "why": str(e)})
            continue
        if not re.search(r"franchise\s+disclosure\s+document", text[:20000], re.I):
            other += 1  # an ordinary PDF that happens to be in the folder
            continue
        hits = sorted(((names_company(text, r["name"]), r) for r in rows), key=lambda x: -x[0])
        if not hits or not hits[0][0]:
            skipped.append({"file": f.name, "why": "no tracked franchisor is named on its cover"})
            continue
        if len(hits) > 1 and hits[1][0] == hits[0][0]:
            skipped.append({"file": f.name, "why": f"could be {hits[0][1]['name']} or {hits[1][1]['name']}: use `levi fdd`"})
            continue
        row = hits[0][1]
        try:
            doc, why = judge(levi, row, text, by_hand=True)
        except ValueError as e:
            doc, why = None, str(e)
        if doc:
            fdd.apply(levi, row["id"], doc, f.name)
            levi.db.cache_put(key, row["id"])
            read.append({"name": row["name"], "file": f.name, "doc": doc})
        else:
            skipped.append({"file": f.name, "why": f"{row['name']}: {why}"})
    return {"read": read, "skipped": skipped, "other": other}


# ---------------------------------------------------------------- all of it
def run(levi, rows: list[dict], ai: bool = True, again: bool = False) -> dict:
    listed = registry(levi)
    link_registry(levi, rows, listed)
    found, todo, current, note = [], [], 0, None
    for r in rows:
        if not due(levi, r["id"]):
            current += 1
            continue
        last = levi.db.last_seen(r["id"], "_fdd_tried")
        before = levi.db.latest_signals(r["id"]).get("_fdd_tried") or {}
        res = {"doc": None, "skipped": before.get("skipped") or []}
        if again or not last or (ai and not before.get("ai")) or time.time() - last > RETRY_DAYS * 86400:
            levi.log(f"  looking for {r['name']}'s filing")
            try:
                res = find(levi, r, ai)
            except (BudgetExceeded, LLMError) as e:
                ai, note = False, f"AI search stopped: {e}"  # the free steps go on for the rest
        if res["doc"]:
            found.append({"name": r["name"], "url": res["url"], "doc": res["doc"]})
        else:
            reg = levi.db.latest_signals(r["id"]).get("_registry")
            todo.append({"name": r["name"], "registry": reg, "skipped": res["skipped"]})
    return {"listed": len(listed), "found": found, "todo": todo, "current": current, "note": note}


def summary(doc: dict) -> str:
    from .financials import fmt_usd
    f, o = doc["financials"], doc["outlets"]
    bits = [f"issued {doc['issued'] or 'date not found'}"]
    if f.get("revenue"):
        bits.append(f"franchisor revenue {fmt_usd(f['revenue'])}{' in ' + str(f['year']) if f.get('year') else ''}"
                    f"{'' if f.get('audited') else ', not confirmed as audited'}")
    if o.get("total"):
        y = max(o["total"])
        bits.append(f"{o['total'][y]['end']} outlets at the end of {y}")
    return "; ".join(bits) + (f"; {len(doc['warnings'])} to check, see `levi show`" if doc["warnings"] else "")


def to_md(r: dict) -> str:
    L = [f"{len(r['found'])} filings found and read, {r['current']} already up to date, {len(r['todo'])} need a browser."]
    if not r["listed"]:
        L.append("Wisconsin's list of registrations did not answer, so legal names may be missing below.")
    if r["note"]:
        L.append(r["note"])
    if r["found"]:
        L += ["", "## Read", ""] + [f"- {x['name']}: {summary(x['doc'])}. {x['url']}" for x in r["found"]]
    if r["todo"]:
        L += ["", "## Two minutes in a browser", "", f"Registries only let people download filings. Open {SEARCH_URL},",
              "search each name, save the PDFs in one folder, then run: levi filings --inbox <folder>", ""]
        for t in r["todo"]:
            g = t["registry"]
            L.append(f"- {t['name']}: " + (f"search \"{g['name']}\" (registered until {g['expires']}{', name is a likely match' if g['match'] == 'likely' else ''})"
                                          if g else "not on Wisconsin's list under a name Levi recognises; try the brand name"))
            L += [f"  - skipped {s['url']}: {s['why']}" for s in t["skipped"][:3]]
    return "\n".join(L)


def inbox_md(r: dict) -> str:
    L = [f"{len(r['read'])} filings read" + (f", {r['other']} other PDFs ignored" if r["other"] else "") + "."]
    L += [f"- {x['name']}: {summary(x['doc'])} ({x['file']})" for x in r["read"]]
    return "\n".join(L + [f"- not used, {s['file']}: {s['why']}" for s in r["skipped"]])
