"""A directory of US companies on your own disk: search by industry, state, size and name, without AI.

Source: the Small Business Administration's public list of Paycheck Protection Program loans over $150,000 (2020-21), a US
Government Work. It covers companies that took such a loan, which is many but not all firms of roughly 10 to 500 people, as
they were then: some have since closed or been sold. Levi keeps company facts only. The file also holds the owners' race, sex
and veteran status, loan numbers and lenders; those are never stored, nor are sole proprietors, who are persons.

Payroll is worked back from the loan (2.5 months of it, by law). Revenue is an estimate: payroll times what companies of that
industry and size take in per payroll dollar (Census, Statistics of U.S. Businesses 2017).
"""
from __future__ import annotations

import csv
import os
import re
import shutil
import sqlite3
import time
from functools import lru_cache
from html import unescape
from pathlib import Path

from .db import slugify
from .register import STATES, _key, _title

PAGE = "https://data.sba.gov/dataset/ppp-foia"
FILE = re.compile(r'https://data\.sba\.gov/sites/default/files/[^"\s]*?/public_150k_plus_\d+\.csv')
KEEP_OUT = ("non-profit", "non profit", "sole prop", "self-employed", "independent contractor", "single member", "trust", "tenant", "housing co")
FIRST_CAP, SECOND_CAP = 10_000_000, 2_000_000
PER_PAGE = 100
FILED = 1_000_000_000  # ids from here on: a company known only from its staff plan filing (its tax number is added)
NEEDS = 1_000_000_000
WORDS = {  # what people type -> industry code
    "hvac": "238220", "heating": "238220", "plumbing": "238220", "plumber": "238220", "electrician": "238210", "electrical contractor": "238210",
    "roofing": "238160", "landscaping": "561730", "lawn care": "561730", "pest control": "561710", "janitorial": "561720", "cleaning": "561720",
    "security": "5616", "staffing": "5613", "dental": "621210", "dentist": "621210", "veterinary": "541940", "vet": "541940",
    "physical therapy": "621340", "home health": "621610", "home care": "621610", "med spa": "812199", "gym": "713940", "fitness": "713940",
    "car wash": "811192", "auto repair": "81111", "collision": "811121", "body shop": "811121", "childcare": "624410", "daycare": "624410",
    "funeral": "812210", "it services": "5415", "msp": "5415", "software": "5112", "saas": "5112", "accounting": "5412", "cpa": "541211",
    "law": "5411", "legal": "5411", "insurance agency": "524210", "insurance broker": "524210", "marketing agency": "541810", "engineering": "541330", "machine shop": "332710",
    "trucking": "484", "logistics": "488", "restaurant": "7225", "coffee": "722515", "bakery": "3118", "brewery": "312120", "self storage": "531130",
    "property management": "53131", "waste": "562", "dog boarding": "812910", "pet care": "812910", "laundry": "8123", "fire protection": "238220",
    "elevator": "238290", "painting": "238320", "flooring": "238330", "concrete": "238110", "paving": "237310", "garage door": "238290", "pool": "561790",
    "hotel": "7211", "motel": "72111", "school": "6111"}
SORTS = {"jobs": "jobs DESC", "revenue": "high DESC", "name": "name", "payroll": "payroll DESC"}


# ---------------------------------------------------------------- industries
@lru_cache(maxsize=1)
def naics() -> dict:
    out = {}
    with open(Path(__file__).with_name("naics.tsv"), encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            r["ratio"] = [float(r[k]) if r[k] else None for k in ("under20", "to99", "to499")]
            for code in _codes(r["code"]):
                out[code] = r | {"code": code}
    return out


def _codes(code: str) -> list[str]:
    a, _, b = code.partition("-")  # manufacturing is written 31-33
    return [str(n) for n in range(int(a), int(b) + 1)] if b else [code]


def industry(code: str) -> dict | None:
    """The industry, or the nearest wider one: some loans carry codes that Census has since retired."""
    return next((naics()[code[:n]] for n in range(len(code), 1, -1) if code[:n] in naics()), None)


def industries(text: str, limit: int = 12, typing: bool = True) -> list[dict]:
    """Codes for what a person typed: 'hvac', 'machine shops', or a code."""
    text = " ".join(text.lower().split())
    if not text:
        return []
    if text.isdigit():
        hits = [r for c, r in naics().items() if c.startswith(text)]
    else:
        first = [WORDS[w] for w in sorted(WORDS, key=len, reverse=True)  # "coffee roasting software" is about the longest word it knows
                 if (typing and w.startswith(text)) or re.search(rf"\b{re.escape(w[:-1])}(y|ies)\b" if w.endswith("y") else rf"\b{re.escape(w)}s?\b", text)]
        stems = [w[:-1] if len(w) > 4 and w.endswith("s") else w for w in re.findall(r"[a-z]{3,}", text) if w not in ("and", "the", "for")]
        said = [r for r in naics().values() if stems and all(s in r["title"].lower() for s in stems)]
        hits = [naics()[c] for c in dict.fromkeys(first)] + sorted(said, key=lambda r: (len(r["title"]), r["code"]))
    seen: dict = {}
    for r in hits:
        seen.setdefault(r["title"], {"code": r["code"], "title": r["title"]})
    return list(seen.values())[:limit]


def understand(text: str) -> dict:
    """'HVAC companies in Austin, TX' -> industry, state and city, for a search box that takes plain words. Words that are not an
    industry come back as `name`, so nothing the person typed is dropped without a trace."""
    from .sites import STATE
    text = " ".join(str(text).split())[:200].rstrip(" .?!")
    text = re.sub(r"\bnew york city\b|\bnyc\b", "New York, NY", re.sub(r"\bwashington,? d\.?c\b", "Washington, DC", text, flags=re.I), flags=re.I)
    low, state = text.lower(), None
    m = re.search(r"(?:\bin |, ?)([A-Za-z]{2})$|\b([A-Z]{2})$", text)  # "in tx", or capitals at the end; never a stray "in" or "or"
    if m and (m[1] or m[2]).upper() in STATES:
        state, low = (m[1] or m[2]).upper(), low[:m.start()]
    else:
        for code, name in sorted(STATE.items(), key=lambda kv: -len(kv[1])):  # West Virginia before Virginia; Kansas City is not Kansas
            if code != "DC" and (m := re.search(rf"\b{name.lower()}\b(?! city)", low)):
                state, low = code, low[:m.start()] + low[m.end():]
                break
    where = re.search(r"\b(?:in|near|around)\s+(?:the )?([a-z][a-z .'-]{2,}?)[\s,]*$", low)
    if where:
        low = low[:where.start()]
    low = " ".join(re.sub(r"\b(in|near|the|a|an|of|for|with|independent|private|founder|family|owned|run|small|local|businesses|business|companies|company|firms|firm|clinics|practices)\b|[^a-z0-9& ]", " ", low).split())
    hits = industries(low, 1, typing=False)  # "law" is not the start of "lawn care" in a finished phrase
    out = {"industry": hits[0] if hits else None, "state": state, "city": where[1].title() if where else None, "name": low if low and not hits else None}
    return {k: v for k, v in out.items() if v}


def revenue(payroll: float, jobs: int, code: str, capped: bool = False) -> tuple[int, int] | None:
    """A wide range, never a number, because firms in one industry differ widely. Its width was set on small listed companies
    that took such a loan and report their revenue to the SEC (tools/check_revenue.py)."""
    size = 0 if jobs < 20 else 1 if jobs < 100 else 2
    for n in range(len(code), 1, -1):
        r = naics().get(code[:n])
        near = r and (r["ratio"][size] or next((x for x in (r["ratio"][1], r["ratio"][0], r["ratio"][2]) if x), None))
        if near:
            return round(payroll * near * 0.4), round(payroll * near * (3 if capped else 1.9))
    return None


DBA = re.compile(r"\bd\s?[./]?\s?b\s?[./]?\s?a\b[./:]?", re.I)


def fold(key: str) -> str:
    """'Smith and Sons' and 'Smith & Sons' are one name."""
    return key.replace(" AND ", " & ")


def _brand(legal: str) -> str:
    """'Old Co LLC dba Bright Air' trades as Bright Air. The register cuts long names off, so a stub after 'dba' is ignored."""
    parts = DBA.split(legal)
    named = [p for p in (_key(x) for x in parts) if len(p) >= 5]
    return fold(named[-1] if len(parts) > 1 and named else _key(legal))


def doubtful(payroll: float, jobs: int) -> bool:
    """Some lenders typed 500 for the headcount. Under $9,000 a head a year, the headcount cannot be right for a whole company."""
    return jobs > 0 and payroll / jobs < 9000


# ---------------------------------------------------------------- the file on disk
def path(home: Path) -> Path:
    return home / "directory.db"


def _open(home: Path) -> sqlite3.Connection:
    p = path(home)
    if not p.exists():
        raise ValueError("the company directory is not on this computer yet. Load it first (free, about 450 MB to download)")
    c = sqlite3.connect(f"{p.absolute().as_uri()}?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def about(home: Path) -> dict | None:
    if not path(home).exists():
        return None
    c = _open(home)
    try:
        return dict(c.execute("SELECT * FROM about").fetchone())
    finally:
        c.close()


def rows(source: Path, tick=lambda n: None):
    """One company per name and ZIP code. A second loan updates the headcount; payroll comes from the first, which had a higher limit."""
    firms: dict = {}
    with open(source, encoding="latin-1", newline="") as f:
        reader = csv.DictReader(f)
        need = {"BorrowerName", "ProcessingMethod", "ProjectState", "ProjectCity", "ProjectZip", "NAICSCode", "JobsReported", "CurrentApprovalAmount", "BusinessType", "FranchiseName"}
        if not need <= set(reader.fieldnames or []):
            raise ValueError("this is not the SBA's list of loans over $150,000: columns are missing")
        for n, r in enumerate(reader):
            if n % 20_000 == 0:
                tick(n)
            kind = r["BusinessType"].lower()
            state = (r["ProjectState"] or r["BorrowerState"]).strip().upper()
            legal = " ".join(unescape(re.sub(r"&AMP;?(?=\W|$)", "&", r["BorrowerName"] or "", flags=re.I)).split())
            key = _brand(legal)
            if any(k in kind for k in KEEP_OUT) or r.get("NonProfit") == "Y" or state not in STATES or not key:
                continue
            try:
                amount, jobs = float(r["CurrentApprovalAmount"]), int(float(r["JobsReported"] or 0))
            except ValueError:
                continue
            code, second = r["NAICSCode"].strip(), r["ProcessingMethod"] == "PPS"
            months = 3.5 if second and code.startswith("72") else 2.5  # restaurants and hotels got more the second time
            payroll, capped = round(amount / months * 12), amount >= (SECOND_CAP if second else FIRST_CAP)
            zip5 = (r["ProjectZip"] or r["BorrowerZip"])[:5]
            old = firms.get((key, zip5))
            if old:
                if second:
                    old["jobs"], old["year"] = jobs or old["jobs"], 2021
                elif old["second"] or payroll > old["payroll"]:
                    old["payroll"], old["capped"], old["second"] = payroll, capped, False
                    old["jobs"] = old["jobs"] or jobs
                continue
            firms[key, zip5] = {"name": _title(key), "legal": legal, "key": key, "zip": zip5, "state": state,
                                "city": (r["ProjectCity"] or r["BorrowerCity"]).strip().title(), "naics": code, "jobs": jobs, "payroll": payroll,
                                "capped": capped, "second": second, "year": 2021 if second else 2020, "franchise": r["FranchiseName"].strip().title() or None,
                                "esop": "stock ownership" in kind}
    return firms.values()


def build(home: Path, source: Path, log=lambda m: None, stop=lambda: False) -> dict:
    """Into a new file that replaces the old one at the end, so searches keep working meanwhile."""
    def tick(n):
        if stop():
            from .http import Cancelled
            raise Cancelled
        if n and n % 200_000 == 0:
            log(f"{n:,} loans read")
        time.sleep(0.002)  # let the web app answer in between

    new = path(home).with_suffix(".new")
    new.unlink(missing_ok=True)
    db = sqlite3.connect(new)
    try:
        db.executescript("""PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
            CREATE TABLE firms (id INTEGER PRIMARY KEY, name TEXT, legal TEXT, key TEXT, city TEXT, state TEXT, zip TEXT, naics TEXT, jobs INTEGER,
              payroll INTEGER, low INTEGER, high INTEGER, capped INTEGER, year INTEGER, franchise TEXT, esop INTEGER, odd INTEGER);
            CREATE TABLE about (firms INTEGER, source TEXT, file TEXT, loaded REAL);""")
        firms, batch = rows(source, tick), []
        for i, f in enumerate(firms):
            if i % 20_000 == 0:
                tick(0)
            odd = doubtful(f["payroll"], f["jobs"])
            low, high = revenue(f["payroll"], round(f["payroll"] / 45_000) if odd else f["jobs"], f["naics"], f["capped"]) or (None, None)
            batch.append((f["name"], f["legal"], f["key"], f["city"], f["state"], f["zip"], f["naics"], f["jobs"], f["payroll"], low, high,
                          f["capped"], f["year"], f["franchise"], f["esop"], odd))
            if len(batch) == 20_000:
                db.executemany("INSERT INTO firms VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch)
                batch = []
        db.executemany("INSERT INTO firms VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch)
        log(f"{len(firms):,} companies, building the index")
        db.executescript("CREATE INDEX by_trade ON firms (naics, state, jobs); CREATE INDEX by_state ON firms (state, jobs); CREATE INDEX by_key ON firms (key); ANALYZE;")
        db.execute("INSERT INTO about VALUES (?,?,?,?)", (len(firms), PAGE, source.name, time.time()))
        db.commit()
        db.close()
        os.chmod(new, 0o600)
        os.replace(new, path(home))
        from . import plans
        plans.extend(home, log)
    finally:
        db.close()
        new.unlink(missing_ok=True)
    return about(home)


def load(levi, file: str | None = None) -> dict:
    """Download the SBA's current file (it continues where a broken download stopped) and build the directory from it."""
    stop = lambda: bool(levi.http.stop and levi.http.stop.is_set())  # noqa: E731
    if file:
        return build(levi.s.home, Path(file), levi.log, stop)
    status, page = levi.http.get(PAGE, cache_days=0, timeout=60)
    link = FILE.search(page or "")
    if not link:
        raise RuntimeError(f"the SBA's page did not list the file ({status}). Try later, or download it by hand from {PAGE}")
    part = levi.s.home / link[0].rsplit("/", 1)[1]
    for old in levi.s.home.glob("public_150k_plus_*"):  # pieces of an earlier edition of the file
        if not old.name.startswith(part.name):
            old.unlink()
    if not part.exists():
        if shutil.disk_usage(levi.s.home).free < NEEDS:
            raise RuntimeError("loading the directory needs about 1 GB of free disk space for a while, and there is less")
        levi.http.save(link[0], part, log=levi.log)
    try:
        return build(levi.s.home, part, levi.log, stop)
    finally:  # when a person stops it halfway, the download is still good for the next try
        if not stop():
            part.unlink(missing_ok=True)


# ---------------------------------------------------------------- searching
def clean(q: dict) -> dict:
    f: dict = {}
    for k in ("name", "city"):
        if q.get(k):
            f[k] = " ".join(str(q[k]).split())[:80]
    if q.get("naics"):
        f["naics"] = [c for c in str(q["naics"]).replace(",", "|").split("|") if c][:20]
        if not all(c.isdigit() and 2 <= len(c) <= 6 for c in f["naics"]):
            raise ValueError("an industry code has two to six digits. Choose one from the list")
    if q.get("state"):
        f["state"] = [s.strip().upper() for s in str(q["state"]).replace(",", "|").split("|")][:60]
        if not set(f["state"]) <= STATES:
            raise ValueError("which US state? Two letters, such as TX")
    for k in ("min_jobs", "max_jobs", "min_revenue", "max_revenue"):
        if q.get(k) not in (None, ""):
            f[k] = float(q[k])
            if not 0 <= f[k] < 1e12:
                raise ValueError(f"{k.replace('_', ' ')} is out of range")
    if q.get("franchise") in ("only", "none"):
        f["franchise"] = q["franchise"]
    if q.get("middle") and ("min_revenue" in f or "max_revenue" in f):
        f["middle"] = True
    return f


def _where(f: dict) -> tuple[str, list]:
    w, a = ["1"], []
    if f.get("naics"):
        w.append("(" + " OR ".join("(naics >= ? AND naics < ?)" for _ in f["naics"]) + ")")
        a += [x for c in f["naics"] for x in (c, c + ":")]  # ':' sorts right after '9'
        wide = sorted({w for c in f["naics"] for w in (c[:4] + "00", c[:5] + "0") if len(c) > 4 and w != c})
        if wide:  # plan filings know some trades only by a wider code: 332700 for machine shops
            w[-1] = f"({w[-1]} OR (id >= {FILED} AND naics IN ({','.join('?' * len(wide))})))"
            a += wide
    if f.get("state"):
        w.append(f"state IN ({','.join('?' * len(f['state']))})")
        a += f["state"]
    for word in [w for w in _key(f.get("name", "")).split() if w not in ("AND", "&")][:6]:
        w.append("key LIKE ?")
        a.append(f"%{word}%")
    if f.get("city"):
        w.append("city LIKE ?")
        a.append(f["city"].replace("%", "").replace("_", "") + "%")
    for k, test in (("min_jobs", "jobs >= ?"), ("max_jobs", "jobs <= ?"), ("min_revenue", "high >= ?"), ("max_revenue", "low <= ?")):
        if k in f:
            w.append({"min_revenue": "(low + high) / 2.0 >= ?", "max_revenue": "(low + high) / 2.0 <= ?"}.get(k, test) if f.get("middle") else test)
            a.append(f[k])
    if f.get("franchise"):  # f["middle"]: the middle of the estimate must be inside, not just its edge
        w.append("franchise IS NOT NULL" if f["franchise"] == "only" else "franchise IS NULL")
    return " AND ".join(w), a


def search(home: Path, f: dict, sort: str = "revenue", page: int = 1, per_page: int = PER_PAGE) -> dict:
    where, args = _where(f)
    c = _open(home)
    try:
        found = [dict(r) for r in c.execute(f"SELECT * FROM firms WHERE {where} ORDER BY {SORTS.get(sort, SORTS['revenue'])}, id LIMIT ? OFFSET ?",
                                            args + [per_page, (page - 1) * per_page])]
        states = [dict(r) for r in c.execute(f"SELECT state, COUNT(*) n, SUM(jobs) jobs FROM firms WHERE {where} GROUP BY state ORDER BY n DESC", args)]
    finally:
        c.close()
    for r in found:
        r["industry"] = (industry(r["naics"]) or {}).get("title")
    return {"rows": found, "total": sum(s["n"] for s in states), "states": states, "page": page, "page_size": per_page, "filters": f}


def around(home: Path, codes: list[str], zips: list[str]) -> list[dict]:
    """Every company of these industries in these ZIP codes."""
    where, args = _where({"naics": codes})
    c, out = _open(home), []
    try:
        for i in range(0, len(zips), 500):  # SQLite allows only so many values in one question
            part = zips[i:i + 500]
            out += [dict(r) for r in c.execute(f"SELECT * FROM firms WHERE {where} AND zip IN ({','.join('?' * len(part))})", args + part)]
    finally:
        c.close()
    for r in out:
        r["industry"] = (industry(r["naics"]) or {}).get("title")
    return out


def sizes(home: Path, f: dict) -> dict:
    """The shape of a market: how many companies of each size, and how much of the work force the largest ten have."""
    where, args = _where(f)
    c = _open(home)
    try:
        by = c.execute(f"""SELECT CASE WHEN jobs<20 THEN '1 to 19' WHEN jobs<50 THEN '20 to 49' WHEN jobs<100 THEN '50 to 99' WHEN jobs<250 THEN '100 to 249'
                           ELSE '250 and more' END size, COUNT(*) n, SUM(jobs) jobs, MIN(jobs) first FROM firms WHERE {where} GROUP BY size ORDER BY first""", args)
        out = [{k: r[k] for k in ("size", "n", "jobs")} for r in by]
        top = c.execute(f"SELECT SUM(jobs) s FROM (SELECT jobs FROM firms WHERE {where} ORDER BY jobs DESC LIMIT 10)", args).fetchone()["s"] or 0
    finally:
        c.close()
    jobs = sum(r["jobs"] or 0 for r in out)
    codes = f.get("naics") or []
    official = sum(int(naics()[c]["firms20to499"] or 0) for c in codes if c in naics())
    return {"sizes": out, "top10_share": round(top / jobs, 3) if jobs else None,
            "census_firms_20_to_499": official if codes and not set(f) - {"naics"} else None}


# ---------------------------------------------------------------- into the pipeline
MODEL = {"238": "home_services", "5617": "home_services", "621210": "dental", "541940": "veterinary", "713940": "fitness", "811192": "car_wash",
         "7225": "restaurant", "5112": "vertical_saas", "5415": "tech_services"}


def fact(r: dict) -> dict:
    from . import plans
    return {k: r[k] for k in ("legal", "city", "state", "zip", "naics", "jobs", "payroll", "low", "high", "year", "franchise")} | {
        "capped": bool(r["capped"]), "odd": bool(r["odd"]), "industry": (industry(r["naics"]) or {}).get("title"), "url": plans.PAGE if r["id"] >= FILED else PAGE, "filed": r["id"] >= FILED}


def _attach(levi, cid: int, r: dict) -> None:
    levi.db.upsert_company({"name": levi.db.company(cid)["name"], "profile": {"directory": fact(r)}})
    facts = levi.db.latest_signals(cid).get("_facts") or {}
    if r["low"]:
        facts["payroll_band"] = [r["low"], r["high"]]
        facts["payroll_year"], facts["payroll_from"] = r["year"], "plan" if r["id"] >= FILED else "loan"
    levi.db.snap(cid, "_facts", None, raw=facts, source="dol" if r["id"] >= FILED else "sba")
    levi.score_company(cid)


def add(levi, ids: list[int], thesis: str) -> dict:
    """Track these companies. Names are not unique across the country, so a namesake elsewhere gets its city added."""
    if not 0 < len(ids) <= 500:
        raise ValueError("choose between 1 and 500 companies")
    c = _open(levi.s.home)
    try:
        picked = [dict(r) for i in ids for r in c.execute("SELECT * FROM firms WHERE id=?", (int(i),))]
    finally:
        c.close()
    if len(picked) != len(ids):
        raise ValueError("the directory has changed. Search again")
    t = levi.thesis(thesis)
    levi.db.save_thesis(t)
    out = {"added": [], "tracked": [], "thesis": t["name"]}
    for r in picked:
        name = r["name"]
        old = levi.db.one("SELECT id, state, city FROM companies WHERE slug IN (?,?)", slugify(name), slugify(name.replace("&", "and")))
        if old and old["state"] and old["state"] != r["state"]:
            name = f"{name} ({r['city']}, {r['state']})"
            old = levi.db.one("SELECT id, state, city FROM companies WHERE slug IN (?,?)", slugify(name), slugify(name.replace("&", "and")))
        if old:
            cid = old["id"]
        else:
            model = next((m for code, m in MODEL.items() if r["naics"].startswith(code)), None)
            cid = levi.db.upsert_company({"name": name, "city": r["city"], "state": r["state"], "country": "US", "model": model, "thesis": t["name"],
                                          "category": (industry(r["naics"]) or {}).get("title")})
        _attach(levi, cid, r)
        out["tracked" if old else "added"].append(cid)
    from . import plans  # it reads names the way this file does
    plans.attach(levi, [levi.db.company(i) for i in out["added"] + out["tracked"]])
    return out


def match(levi) -> list[str]:
    """Give companies already tracked their payroll record, when exactly one company in their state has their name."""
    c, done = _open(levi.s.home), []
    try:
        for co in levi.db.companies():
            if not co["state"] or co["model"] == "franchisor":  # a brand's own loan says little about its franchisees
                continue
            hits = c.execute("SELECT * FROM firms WHERE key IN (?,?) AND state=?", (_key(co["name"]), fold(_key(co["name"])), co["state"])).fetchall()
            if len(hits) == 1:
                _attach(levi, co["id"], dict(hits[0]))
                done.append(co["name"])
    finally:
        c.close()
    return done


def to_text(r: dict, s: dict) -> str:
    from . import plans
    from .financials import fmt_usd
    L = [f"{r['total']:,} companies. " + ", ".join(f"{x['n']:,} with {x['size']} people" for x in s["sizes"]) + "."]
    if s["census_firms_20_to_499"]:
        L.append(f"Census counts {s['census_firms_20_to_499']:,} US firms with 20 to 499 people in this industry.")
    L.append("")
    for x in r["rows"]:
        L.append(f"{x['id']:>7}  {x['name'][:38]:<38} {x['city'][:16]}, {x['state']}  {x['jobs']:>3} people{'?' if x['odd'] else '*' if x['id'] >= FILED else ' '} "
                 + (f"{fmt_usd(x['low'])}-{fmt_usd(x['high'])}" if x["low"] else "") + f"  {x['industry'] or ''}")
        L += [f"         {t}" for t in (plans.words(x.get("plan")), plans.note(x.get("plan"))) if t]
    if any(x["id"] >= FILED for x in r["rows"]):
        L += ["", "* known only from its staff plan filing: people are those in the plan, and revenue is a rougher guess from the usual pay in its industry."]
    return "\n".join(L + ["", "People and payroll are from 2020-21 loan records; revenue is estimated from payroll. Some companies have since closed or been sold."])
