"""Bring in lists: growth rankings (Inc. 5000, Franchise 500...) and the fund's own CRM export.

Any CSV works. Columns are recognised by their headers, and what was recognised is reported back, so a
silent mis-mapping can't quietly corrupt the numbers.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from .db import core_name

HEADERS = {  # field -> header patterns, most specific first
    "name": [r"^(company|organi[sz]ation|account|business|brand)( name)?$", r"^name$"],
    "website": [r"website", r"^(company )?(domain|url)( name)?$", r"^company domain name$"],
    "city": [r"city"], "state": [r"^(hq )?state", r"region"],
    "category": [r"industry", r"category", r"sector"],
    "growth": [r"growth"], "revenue": [r"revenue", r"^sales$"],
    "employees": [r"employees|headcount|workers"], "units": [r"^(units|locations|stores|outlets)"], "rank": [r"rank"],
}
GROWTH_LIST = re.compile(r"inc\.? ?5000|fast ?500|future ?50|franchise ?500|fastest", re.I)
_MULT = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mm": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9}


def number(s) -> float | None:
    m = re.search(r"(-?[\d,]*\.?\d+)\s*(thousand|million|billion|mm|bn|[kmb])?\b", str(s or "").lower().replace("$", ""))
    if not m:
        return None
    return float(m.group(1).replace(",", "")) * _MULT.get(m.group(2) or "", 1)


def money(s) -> float | list | None:
    """'$5.1 million' -> 5100000.0 and '$10M - $50M' -> [1e7, 5e7]"""
    parts = re.split(r"\s*(?:-|–|—|\bto\b)\s*", str(s or "").strip())
    if len(parts) == 2 and all(re.search(r"\d", p) for p in parts):
        lo, hi = number(parts[0]), number(parts[1])
        unit = re.search(r"[a-z]+\s*$", parts[1].lower())
        if unit and not re.search(r"[a-z]", parts[0].lower()):  # '10-50M': the unit covers both ends
            lo *= _MULT.get(unit.group(0).strip(), 1)
        return [lo, hi] if lo and hi and lo < hi else None
    return number(s)


def map_columns(fields: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, pats in HEADERS.items():
        for pat in pats:
            hit = next((f for f in fields if f not in out.values() and re.search(pat, (f or "").strip().lower())), None)
            if hit:
                out[key] = hit
                break
    return out


def read(path: str) -> tuple[list[dict], dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.DictReader(f)
        cols = map_columns(rd.fieldnames or [])
        if "name" not in cols:
            raise ValueError(f"no company-name column in {Path(path).name}; found: {', '.join(rd.fieldnames or []) or 'nothing'}")
        rows = [{k: (r.get(c) or "").strip() for k, c in cols.items()} for r in rd]
    return [r for r in rows if r["name"]], cols


def ingest(levi, path: str, source: str, url: str | None = None, thesis: str | None = None, growth_years: int | None = None,
           verified: bool = False, only_known: bool = False) -> dict:
    """Attach a list's facts to tracked companies and add the rest as new leads."""
    rows, cols = read(path)
    if growth_years is None:  # Inc. 5000 and Fast 500 publish three-year growth; most other lists publish one year
        growth_years = 3 if re.search(r"inc\.? ?5000|fast ?500", source, re.I) or \
            re.search(r"3|three", cols.get("growth", ""), re.I) else 1
    award = bool(GROWTH_LIST.search(source))
    matched = added = 0
    for r in rows:
        hit = levi.db.company(r["name"]) if not r["name"].isdigit() else None
        hit = hit or levi.db._same_company(r["name"], r.get("website")) or _by_name(levi, r)
        if not hit and only_known:
            continue
        cid = levi.db.upsert_company({
            "name": levi.db.company(hit["id"])["name"] if hit else r["name"], "website": None if hit else r.get("website") or None,
            "city": None if hit else r.get("city") or None, "state": None if hit else r.get("state") or None,
            "category": None if hit else r.get("category") or None, "thesis": None if hit else thesis,
            "profile": {f"list:{source}": {k: v for k, v in r.items() if v}} | ({} if hit else {"evidence": [url] if url else []})})
        matched, added = matched + bool(hit), added + (not hit)
        g, rev = number(r.get("growth")), money(r.get("revenue"))
        facts: dict = {"has_growth_award": award or None, "employees": number(r.get("employees")), "units_or_locations": number(r.get("units"))}
        if g is not None:
            total = g / 100  # '248%' and '248' both mean 248 percent
            facts["growth_rate_estimate"] = round((1 + total) ** (1 / growth_years) - 1, 3) if total > -1 else None
        if isinstance(rev, list):
            facts["inc5000_revenue_band_usd"] = rev
        elif rev and verified:
            facts |= {"revenue_reported_usd": rev, "revenue_source_url": url}
        elif rev:
            facts |= {"third_party_revenue_estimate_usd": rev, "third_party_source_url": url}
        levi._apply_facts(cid, facts, source="list")
        levi.score_company(cid)
    return {"rows": len(rows), "matched": matched, "added": added, "columns": cols, "growth_years": growth_years}


def _by_name(levi, r: dict):
    """Same identifying words and same state: 'The Summer Moon Coffee Co.' in TX is Summer Moon Coffee, TX."""
    want = core_name(r["name"])
    hits = [c for c in levi.db.companies() if core_name(c["name"]) == want
            and (not r.get("state") or not c["state"] or c["state"].upper() == r["state"].upper())]
    return hits[0] if len(hits) == 1 else None


def import_known(levi, path: str, source: str) -> dict:
    """Load a CRM export so Levi stops presenting companies the team already knows as discoveries."""
    rows, cols = read(path)
    for r in rows:
        levi.db.add_known(r["name"], r.get("website"), source)
    in_crm = levi.db.known_matcher()
    overlap = [c["name"] for c in levi.db.companies() if in_crm(c["name"], c["website"])]
    return {"rows": len(rows), "columns": cols, "already_tracked": overlap}
