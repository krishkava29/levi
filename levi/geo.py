"""Where a company is, and what lies near it. Positions of ZIP areas and towns are from the US Census (public domain), shipped with
Levi, so nothing is looked up anywhere. A position is the middle of a ZIP area or town: good for "within 50 miles", not for driving."""
from __future__ import annotations

import gzip
import json
import math
import re
from functools import lru_cache
from pathlib import Path


@lru_cache(1)
def _table() -> dict[str, tuple[float, float]]:
    rows = gzip.decompress(Path(__file__).with_name("geo.tsv.gz").read_bytes()).decode().split("\n")
    return {k: (float(a), float(b)) for k, a, b in (r.split("\t") for r in rows)}


@lru_cache(1)
def _zips() -> list[tuple[str, float, float]]:
    return [(k, *v) for k, v in _table().items() if len(k) == 5 and k.isdigit()]


def spot(zip5: str | None, city: str | None = None, state: str | None = None) -> tuple[float, float] | None:
    t = _table()
    if zip5 and zip5 in t:
        return t[zip5]
    if city and state:
        town = " ".join(re.sub(r"[^a-z0-9]+", " ", city.lower().replace("'", "")).split())
        short = re.sub(r"^saint ", "st ", re.sub(r"^ft ", "fort ", re.sub(r"^mt ", "mount ", town)))
        for name in (town, short, town + " city", "urban " + town, re.sub(r"^st ", "saint ", town)):
            if f"{state.upper()} {name}" in t:
                return t[f"{state.upper()} {name}"]
    return None


def miles(a: tuple[float, float], b: tuple[float, float]) -> float:
    la, lb = math.radians(a[0]), math.radians(b[0])
    h = math.sin((lb - la) / 2) ** 2 + math.cos(la) * math.cos(lb) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 7917.6 * math.asin(min(1, math.sqrt(h)))


def zips_near(at: tuple[float, float], within: float) -> dict[str, float]:
    dlat = within / 69
    dlon = dlat / max(.2, math.cos(math.radians(at[0])))
    near = ((z, miles(at, (la, lo))) for z, la, lo in _zips() if abs(la - at[0]) <= dlat and abs(lo - at[1]) <= dlon)
    return {z: d for z, d in near if d <= within}


def place(row) -> tuple[float, float] | None:
    """A tracked company's position."""
    zip5 = (json.loads(row["profile"] or "{}").get("directory") or {}).get("zip")
    return spot(zip5, row["city"], row["state"])


def near(levi, cid: int, within: float = 50, naics: list[str] | None = None, bigger: bool = False, limit: int = 300) -> dict:
    """Companies in the same trade around one you own, from your targets and the directory. Smaller ones only, unless bigger=True."""
    from . import directory, search
    row, home = levi.db.company(cid), levi.s.home
    fact = json.loads(row["profile"] or "{}").get("directory") or {}
    at = place(row)
    if not at:
        raise ValueError(f"Levi does not know where {row['name']} is. Add its US city and state first")
    if not 1 <= within <= 500:
        raise ValueError("choose a distance between 1 and 500 miles")
    codes = naics or ([fact["naics"]] if fact.get("naics") else (directory.understand(row["category"] or "").get("industry") or {}).get("code"))
    codes = [codes] if isinstance(codes, str) else codes or []
    mine = levi.db.latest_signals(cid).get("_financials") or {}
    jobs, rev, zips = fact.get("jobs"), mine.get("mid"), zips_near(at, within)
    out, seen, tracked = [], set(), {}
    everything = {r["id"]: r for r in search.rows(levi)}
    for c in levi.db.companies():
        d = json.loads(c["profile"] or "{}").get("directory") or {}
        if d:
            tracked[d["legal"], d["zip"]] = c["id"]
        r = everything.get(c["id"])
        if c["id"] == cid or not r or c["owned"]:
            continue
        code = d.get("naics") or (directory.understand(c["category"] or "").get("industry") or {}).get("code") if codes else None
        p = place(c) if codes and code and any(code.startswith(x) or x.startswith(code) for x in codes) else None
        if p and (far := miles(at, p)) <= within:
            seen.add(c["id"])
            out.append({"id": c["id"], "firm": None, "name": c["name"], "city": c["city"], "state": c["state"], "miles": round(far), "at": p, "jobs": d.get("jobs"),
                        "low": r["rev_low"], "high": r["rev_high"], "status": c["status"], "sold": r["sold"], "industry": c["category"], "alpha": r["alpha"]})
    loaded = directory.about(home)
    if codes and loaded:
        for r in directory.around(home, codes, list(zips)):
            known = tracked.get((r["legal"], r["zip"]))
            if known == cid or known in seen or r["legal"] == fact.get("legal"):
                continue
            out.append({"id": known, "firm": r["id"], "name": r["name"], "city": r["city"], "state": r["state"], "miles": round(zips[r["zip"]]), "at": spot(r["zip"]),
                        "jobs": r["jobs"], "low": r["low"], "high": r["high"], "status": None, "sold": False, "industry": r["industry"], "alpha": None})

    def smaller(x):
        if x["high"] and rev:
            return (x["low"] + x["high"]) / 2 < rev
        return not (x["jobs"] and jobs) or x["jobs"] < jobs
    kept = [x for x in out if bigger or smaller(x)]
    kept.sort(key=lambda x: (x["miles"], -(x["jobs"] or 0), x["name"]))
    names = [i for i in map(directory.industry, codes) if i]
    return {"company": {"id": cid, "name": row["name"], "city": row["city"], "state": row["state"], "at": at, "jobs": jobs, "rev_low": mine.get("low"), "rev_high": mine.get("high")},
            "within": within, "industries": [{"code": c, "title": n["title"]} for c, n in zip(codes, names)], "directory": bool(loaded),
            "size_known": bool(rev or jobs), "total": len(kept), "left_out": len(out) - len(kept), "rows": kept[:limit]}


def to_text(r: dict) -> str:
    from .financials import fmt_usd
    c, trade = r["company"], " or ".join(i["title"].lower() for i in r["industries"])
    if not r["industries"]:
        return f"Levi does not know what {c['name']} does. Name the industry: --industry \"hvac\""
    L = [f"{r['total']} {'' if not r['size_known'] else 'smaller '}companies in {trade} within {r['within']:.0f} miles of {c['name']} ({c['city']}, {c['state']})"
         + (f"; {r['left_out']} larger ones left out" if r["left_out"] else "") + "."]
    if not r["directory"]:
        L.append("Only companies you already track: the directory is not loaded (levi directory --load).")
    for x in r["rows"]:
        size = f"{fmt_usd(x['low'])}-{fmt_usd(x['high'])}" if x["low"] else "no estimate"
        L.append(f"{x['miles']:>4} mi  {x['name'][:38]:<38} {(x['city'] or '')[:16]}, {x['state']}  {x['jobs'] or '?':>4} people  {size}  "
                 + (f"tracked: {x['status'] or 'yes'}" if x["id"] else f"directory no. {x['firm']}") + (", already sold" if x["sold"] else ""))
    return "\n".join(L + ["", "Distances are between the middles of ZIP areas or towns. People and payroll are from 2020-21; revenue is estimated."])
