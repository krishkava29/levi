"""Staff retirement and health plans as a second, newer look at a company's size, without AI.

Source: the yearly Form 5500 filings that the US Department of Labor publishes as plain files. A company with such a plan reports
how many people are in it. Levi compares 2020, the time of the loan records, with the two newest years, and keeps the company's
name, place, phone, tax number and that head count. The files also name the people who signed; those are never stored, nor are plans that
cover only an owner.

A plan that stopped being filed is a reason to look before calling: buyers often move a company's people to their own plan. It is
not proof. A plan also ends when a company closes, drops the benefit or joins a shared plan.
"""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import sqlite3
import time
import zipfile
from bisect import bisect_left
from pathlib import Path

from .directory import DBA, _brand, fold
from .register import STATES, _key, _title

PAGE = "https://www.dol.gov/agencies/ebsa/about-ebsa/our-activities/public-disclosure/foia/form-5500-datasets"
FILE = "https://askebsa.dol.gov/FOIA%20Files/{0}/Latest/{1}_{0}_Latest.zip"
FORMS = {  # name, trade name, city, state, ZIP, tax number, kind of plan (one employer), people at the end, at the start, last filing, end of year, phone, industry
    "F_5500_SF": ("SF_SPONSOR_NAME", "SF_SPONSOR_DFE_DBA_NAME", "SF_SPONS_US_CITY", "SF_SPONS_US_STATE", "SF_SPONS_US_ZIP", "SF_SPONS_EIN", "SF_PLAN_ENTITY_CD", "1",
                  "SF_TOT_ACT_PARTCP_EOY_CNT", "SF_TOT_ACT_PARTCP_BOY_CNT", "SF_FINAL_FILING_IND", "SF_TAX_PRD", "SF_SPONS_PHONE_NUM", "SF_BUSINESS_CODE"),
    "F_5500": ("SPONSOR_DFE_NAME", "SPONS_DFE_DBA_NAME", "SPONS_DFE_MAIL_US_CITY", "SPONS_DFE_MAIL_US_STATE", "SPONS_DFE_MAIL_US_ZIP", "SPONS_DFE_EIN", "TYPE_PLAN_ENTITY_CD", "2",
               "TOT_ACTIVE_PARTCP_CNT", "TOT_ACT_PARTCP_BOY_CNT", "FINAL_FILING_IND", "FORM_TAX_PRD", "SPONS_DFE_PHONE_NUM", "BUSINESS_CODE")}
THEN = 2020
LEAST = 5  # smaller plans come and go, and say little
PERSON = re.compile(r"\b(D\.?V\.?M|D\.?D\.?S|D\.?M\.?D|M\.?D)\b", re.I)  # a practice filed under the doctor: the name adds nothing
ROOM = 1_500_000_000
UNPACKED = 4_000_000_000


def path(home: Path) -> Path:
    return home / "plans.db"


def keys(legal: str) -> set[str]:
    """A company files under its trade name or its legal one: 'Old Co LLC dba Bright Air' is found under both."""
    first = _key(DBA.split(legal)[0])
    return {_brand(legal), fold(first)} - {""}


def tel(v) -> str | None:
    d = re.sub(r"\D", "", v or "")[-10:]
    return f"({d[:3]}) {d[3:6]}-{d[6:]}" if re.fullmatch(r"[2-9]\d{2}[2-9]\d{6}", d) and len(set(d)) > 2 else None


def _count(v) -> int:
    try:
        return max(0, int(float(v or 0)))
    except ValueError:
        return 0


def rows(source: Path, form: str, tick=lambda n: None):
    name, dba, city, state, zip5, ein, kind, one, end, start, last, period, phone, code = FORMS[form]
    with zipfile.ZipFile(source) as z:
        inside = [i for i in z.infolist() if i.filename.lower().endswith(".csv")]
        if len(inside) != 1 or inside[0].file_size > UNPACKED:
            raise ValueError("this is not a Department of Labor plan file")
        with z.open(inside[0]) as raw:
            reader = csv.DictReader(io.TextIOWrapper(raw, "utf-8", "replace", newline=""))
            if not set(FORMS[form]) - {one} <= set(reader.fieldnames or []):
                raise ValueError("the Department of Labor changed its file: columns are missing")
            for n, r in enumerate(reader):
                if n % 20_000 == 0:
                    tick(n)
                people, year = _count(r[end]) or _count(r[start]), (r[period] or "")[:4]
                if r[kind] != one or not people or not r[name] or not re.fullmatch(r"\d{9}", r[ein] or "") or not year.isdigit():
                    continue
                legal, trade = " ".join(r[name].split()), " ".join((r[dba] or "").split())
                for key in keys(legal) | (keys(trade) if trade else set()):
                    yield r[ein], key, legal, (r[city] or "").strip().title(), (r[state] or "").strip().upper(), (r[zip5] or "")[:5], int(year), people, r[last] == "1", tel(r[phone]), (r[code] or "").strip()


def build(home: Path, files: list[tuple[Path, str, bool]], log=lambda m: None, stop=lambda: False) -> dict:
    """`files` holds (zip, form, is it the old year). Into a new file that replaces the old one at the end."""
    def tick(n):
        if stop():
            from .http import Cancelled
            raise Cancelled
        time.sleep(0.002)  # let the web app answer in between

    new = path(home).with_suffix(".new")
    new.unlink(missing_ok=True)
    db = sqlite3.connect(new)
    try:
        db.executescript("""PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
            CREATE TABLE raw (old INTEGER, ein TEXT, key TEXT, name TEXT, city TEXT, state TEXT, zip TEXT, year INTEGER, people INTEGER, last INTEGER, phone TEXT, code TEXT);""")
        for source, form, old in files:
            log(f"reading {source.name}")
            db.executemany("INSERT INTO raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ((old, *r) for r in rows(source, form, tick)))
        tick(0)
        # an old year's file has late filings for other years; and one company can have several plans, so its largest one counts
        db.executescript(f"""CREATE TABLE firms AS SELECT ein, old, MAX(year) year, 0 people, 0 last, NULL phone, NULL code FROM raw GROUP BY ein, old;
            CREATE UNIQUE INDEX one ON firms (ein, old);
            CREATE TABLE top AS SELECT r.ein, r.old, MAX(r.people) people, MIN(r.last) last, MAX(r.phone) phone, MAX(r.code) code FROM raw r JOIN firms f ON f.ein=r.ein AND f.old=r.old AND f.year=r.year GROUP BY r.ein, r.old;
            CREATE UNIQUE INDEX two ON top (ein, old);
            UPDATE firms SET people=(SELECT people FROM top t WHERE t.ein=firms.ein AND t.old=firms.old), last=(SELECT last FROM top t WHERE t.ein=firms.ein AND t.old=firms.old),
              phone=(SELECT phone FROM top t WHERE t.ein=firms.ein AND t.old=firms.old), code=(SELECT code FROM top t WHERE t.ein=firms.ein AND t.old=firms.old);
            -- a number that many companies give belongs to whoever files for them
            UPDATE firms SET phone=NULL WHERE phone IN (SELECT phone FROM firms WHERE NOT old GROUP BY phone HAVING COUNT(*)>3);
            DELETE FROM firms WHERE ein NOT IN (SELECT ein FROM firms WHERE people>={LEAST});
            CREATE TABLE names AS SELECT DISTINCT key, state, zip, city, ein, old, name FROM raw WHERE ein IN (SELECT ein FROM firms);
            DROP TABLE raw; DROP TABLE top;
            CREATE INDEX by_key ON names (key, state); CREATE INDEX by_ein ON names (ein);
            CREATE TABLE about (firms INTEGER, newest INTEGER, source TEXT, loaded REAL);""")
        n = db.execute("SELECT COUNT(DISTINCT ein) FROM firms").fetchone()[0]
        newest = db.execute("SELECT year FROM firms WHERE NOT old GROUP BY year ORDER BY COUNT(*) DESC").fetchone()  # a few plans end their year early
        if not n or not newest:
            raise ValueError("no company plan was found in these files")
        db.execute("INSERT INTO about VALUES (?,?,?,?)", (n, newest[0], PAGE, time.time()))
        db.commit()
        db.execute("VACUUM")
        db.close()
        new.replace(path(home))
        extend(home, log)
    finally:
        db.close()
        new.unlink(missing_ok=True)
    return about(home)


ENOUGH = 30  # companies, before their middle pay per head stands for an industry
MORE = 10  # people: smaller plans belong to firms below what this tool looks for
NOT_FOR_SALE = re.compile(r"\b(church|volunteers?|fire (department|dept|district)|ministr\w*|diocese|parish|foundation|univers\w+|college|school|academy|hospital|county|city of|town of|village of|authority|district|union|local \d+|"
                          r"association|assn|society|council|charit\w*|trust|museum|ymca|ywca|humane|shelter|club|cooperative|credit union|"
                          r"acquisitions?|buyer|bidco|midco|intermediate|parent)\b", re.I)  # the last ones are shells that investors set up


def _whole(name: str) -> str:
    """Some filers' software cuts a name, often at 35 letters: drop what is left of an 'Incorporated' or an 'and'."""
    name = re.sub(r"[ ,&]+(INCORP\w*|AND)$", "", name, flags=re.I)
    return re.sub(r"[ ,&]+(I|IN|INCO\w*|L|LL|C|CO|COR|LI|LIM\w*|LT|P|AN|A|OF?|THE?|D ?B?)$", "", name, flags=re.I) if len(name) == 35 else name


def extend(home: Path, log=lambda m: None) -> int:
    """Add to the directory the companies that file a plan but are not among the loans over $150,000 (they took none, a smaller one, or one under another name). Nothing is known of their payroll, so it is the usual pay
    per head in their industry times the people in the plan, and the revenue range is a little wider. For 170,000 companies whose
    loan is known too, the middle of the payroll estimate was inside the plain range nine times in ten."""
    from . import directory as D
    if not path(home).exists() or not D.path(home).exists():
        return 0
    p, d = _open(home), sqlite3.connect(D.path(home), timeout=60)
    try:
        if not about(home)["industries"]:
            return 0  # loaded by 1.6
        with d:  # a loan file read by an older version has 'Smith and Sons' and 'Smith & Sons' as two companies
            if d.execute("UPDATE firms SET key=REPLACE(key, ' AND ', ' & '), name=REPLACE(REPLACE(name, ' And ', ' & '), ' and ', ' & ') WHERE key LIKE '% AND %'").rowcount:
                d.execute("DELETE FROM firms WHERE id IN (SELECT id FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY key, state, zip ORDER BY payroll DESC, id) n "
                          "FROM firms WHERE key LIKE '% & %') WHERE n > 1)")
        have, pay, sorted_keys = set(), {}, {}
        for key, state, code, jobs, payroll, odd in d.execute("SELECT key, state, naics, jobs, payroll, odd FROM firms WHERE id < ?", (D.FILED,)):
            have.add((key, state))
            if jobs and 10 <= jobs < 500 and not odd:
                for n in (6, 4, 2):
                    pay.setdefault(code[:n], []).append(payroll / jobs)
        for key, state in sorted(have):
            sorted_keys.setdefault(state, []).append(key)

        def known(key, state):  # 'First Choice Ambulance Service' and a name cut short are the longer one in the loan file
            v = sorted_keys.get(state, [])
            i = bisect_left(v, key)
            return i < len(v) and (v[i] == key or len(key) >= 20 and v[i].startswith(key))
        pay = {k: sorted(v)[len(v) // 2] for k, v in pay.items() if len(v) >= ENOUGH}
        taken = {r["ein"] for r in p.execute("SELECT ein, key, state FROM names") if (r["key"], r["state"]) in have}
        newest, seen, out = about(home)["newest"], set(), []
        for r in p.execute("SELECT f.ein, f.people, f.year, f.code, n.key, n.name, n.city, n.state, n.zip FROM firms f JOIN names n ON n.ein=f.ein AND NOT n.old "
                           "WHERE NOT f.old AND NOT f.last AND f.year>=? AND f.people BETWEEN ? AND 500 ORDER BY f.people DESC, f.ein, n.name", (newest - 1, MORE)):
            key = _brand(_whole(r["name"]))
            if r["ein"] in taken or (key, r["state"]) in seen or known(key, r["state"]) or r["state"] not in STATES or not key or not re.fullmatch(r"\d{6}", r["code"] or "") \
                    or r["code"].startswith(("813", "92", "622", "525", "551", "999")) or NOT_FOR_SALE.search(r["name"]):
                continue
            taken.add(r["ein"])
            seen.add((key, r["state"]))
            head = next((pay[r["code"][:n]] for n in (6, 4, 2) if r["code"][:n] in pay), None)
            low, high = D.revenue(head * r["people"], r["people"], r["code"]) or (None, None) if head else (None, None)
            out.append((D.FILED + int(r["ein"]), _title(key), r["name"], key, r["city"], r["state"], r["zip"], r["code"], r["people"], None,
                        low and round(low * 0.8), high and round(high * 1.2), 0, r["year"], None, 0, 0))
        with d:
            d.execute("DELETE FROM firms WHERE id >= ?", (D.FILED,))
            d.executemany(f"INSERT INTO firms VALUES ({','.join('?' * 17)})", out)
            d.execute("UPDATE about SET firms=(SELECT COUNT(*) FROM firms)")
        log(f"{len(out):,} companies that are not in the loan file joined the directory")
        return len(out)
    finally:
        p.close()
        d.close()


def about(home: Path) -> dict | None:
    if not path(home).exists():
        return None
    c = _open(home)
    try:
        return dict(c.execute("SELECT * FROM about").fetchone()) | {"industries": "code" in {r["name"] for r in c.execute("PRAGMA table_info(firms)")}}  # not when 1.6 loaded it
    finally:
        c.close()


def _open(home: Path) -> sqlite3.Connection:
    c = sqlite3.connect(f"{path(home).absolute().as_uri()}?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def load(levi) -> dict:
    """Download 2020 and the two newest years, build the file, and tell the companies already tracked."""
    stop = lambda: bool(levi.http.stop and levi.http.stop.is_set())  # noqa: E731
    status, page = levi.http.get(PAGE, cache_days=0, timeout=60)
    years = sorted({int(y) for y in re.findall(r"/F_5500_SF_(\d{4})_Latest\.zip", page or "")})[-2:]
    if len(years) < 2 or years[0] <= THEN:
        raise RuntimeError(f"the Department of Labor's page did not list the files ({status}). Try again later")
    if shutil.disk_usage(levi.s.home).free < ROOM:
        raise RuntimeError("loading the plan filings needs about 1.5 GB of free disk space for a while, and there is less")
    files = []
    for year in (THEN, *years):
        for form in FORMS:
            part = levi.s.home / f"{form}_{year}.zip"
            if not part.exists():
                levi.log(f"downloading {part.name}")
                levi.http.save(FILE.format(year, form), part, log=levi.log)
            files.append((part, form, year == THEN))
    try:
        return build(levi.s.home, files, levi.log, stop)
    finally:  # when a person stops it halfway, the downloads are still good for the next try
        if not stop():
            for f, _, _ in files:
                f.unlink(missing_ok=True)


# ---------------------------------------------------------------- one company
def look(c: sqlite3.Connection, legal: str, state: str | None, zip5: str | None = None, city: str | None = None) -> dict | None:
    """The plan of the company with this name at this place, or None. Without a place there is no answer: names repeat."""
    mine = keys(legal or "")
    mine |= {k.replace(" & ", " AND ") for k in mine}  # as 1.6 wrote it
    if not mine or not state or not (zip5 or city):
        return None
    named = c.execute(f"SELECT * FROM names WHERE key IN ({','.join('?' * len(mine))}) AND state=?", (*mine, state)).fetchall()
    here = [r for r in named if (zip5 and r["zip"][:3] == zip5[:3]) or (city and r["city"].lower() == city.lower())]
    if not here:
        return None
    firms = [dict(r) for e in {r["ein"] for r in here} for r in c.execute("SELECT * FROM firms WHERE ein=?", (e,))]
    then = max((f for f in firms if f["old"]), key=lambda f: f["people"], default=None)
    newer = [f for f in firms if not f["old"]]
    same = [f for f in newer if then and f["ein"] == then["ein"]]
    now = max(same or newer, key=lambda f: (f["year"], f["people"]), default=None)
    out = {"then": then and then["people"], "then_year": then and then["year"], "now": now and now["people"], "now_year": now and now["year"], "phone": now and now["phone"], "url": PAGE, "status": "filed"}
    if then and then["people"] >= LEAST and (not now or now["last"]):
        if any(r["ein"] not in {f["ein"] for f in firms} and not r["old"] for r in named):
            return None  # the same name files elsewhere in the state: it may have moved, or be another company
        out |= {"status": "ended", "now": None, "now_year": None, "phone": None, "then_year": now["year"] if now else then["year"], "then": now["people"] if now else then["people"],
                "gone_by": None if now else c.execute("SELECT newest FROM about").fetchone()[0] - 1}  # the years between are not read, so do not name one
    elif now and then and not same:
        out["status"] = "new"
    if out["now"]:
        names = [r["name"] for r in c.execute("SELECT name, key FROM names WHERE ein=? AND NOT old", (now["ein"],))]
        flat = {re.sub(r"\W", "", k)[:10] for k in mine}
        other = names and not any(re.sub(r"\W", "", k)[:10] in flat for n in names for k in keys(n)) and not PERSON.search(names[0])
        out["as"] = names[0] if other else None
    return out


def note(p: dict | None) -> str | None:
    """What to look at before calling, in words, or None when nothing stands out."""
    if not p or p["status"] == "filed":
        return None
    if p["status"] == "ended":
        when = f"was filed for {p['then_year']} and no longer by {p['gone_by']}" if p.get("gone_by") else f"was filed for the last time for {p['then_year']}"
        return f"Its staff plan ({p['then']} people) {when}. That often follows a sale, and also a closure or a change of plan"
    return "Its staff plan is now filed by a new legal entity, which can follow a sale"


def words(p: dict | None) -> str | None:
    """The head count in one line, with its year, for lists and pages."""
    if not p or not p.get("now"):
        return None
    return f"{p['now']} people in its staff plan in {p['now_year']}" + (f", {p['then']} in {p['then_year']}" if p.get("then") else "")


def add_to(home: Path, found: list[dict]) -> list[dict]:
    """Give directory rows their plan, when the filings are loaded."""
    if path(home).exists():
        c = _open(home)
        try:
            for r in found:
                r["plan"] = look(c, r["legal"], r["state"], r["zip"], r["city"])
        finally:
            c.close()
    return found


def attach(levi, companies=None) -> dict:
    """Give tracked companies their plan. It widens the payroll estimate when the company grew or shrank; it never decides who owns it."""
    out = {"matched": [], "ended": []}
    if not path(levi.s.home).exists():
        return out
    c = _open(levi.s.home)
    try:
        for co in companies if companies is not None else levi.db.companies():
            if co["model"] == "franchisor":
                continue
            profile = json.loads(co["profile"] or "{}")
            d = profile.get("directory") or {}
            p = look(c, d.get("legal") or co["name"], co["state"] or d.get("state"), d.get("zip"), d.get("city") or co["city"])
            if p:
                out["ended" if p["status"] == "ended" else "matched"].append(co["name"])
            if p == profile.get("plan"):
                continue
            levi.db.upsert_company({"name": co["name"], "profile": {"plan": p}})
            facts = levi.db.latest_signals(co["id"]).get("_facts") or {}
            facts["plan"] = p
            levi.db.snap(co["id"], "_facts", None, raw=facts, source="dol")
            levi.score_company(co["id"])
    finally:
        c.close()
    return out


def to_text(a: dict, r: dict) -> str:
    L = [f"{a['firms']:,} companies with a staff plan are ready, up to {a['newest']}. {len(r['matched'])} you track are among them and got a newer head count."]
    if r["ended"]:
        L.append(f"{len(r['ended'])} you track stopped filing. Look before you call, because that often follows a sale: {', '.join(r['ended'][:20])}" + (" and more." if len(r["ended"]) > 20 else "."))
    return "\n".join(L)
