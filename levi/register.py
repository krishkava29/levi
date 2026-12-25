"""Find multi-location groups in an official register, without AI: the US register of health-care providers (NPPES).

Free, public, made for programs (npiregistry.cms.hhs.gov/api-page). Only organisations are read, never the people the
register names, and only groups with two or more addresses are kept, which leaves out sole practitioners.
The register keeps old addresses, so a count is "registered locations", never a fact about size, and no score uses it.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from urllib.parse import quote, urlencode

API, PAGE, DEEPEST = "https://npiregistry.cms.hhs.gov/api/?", 200, 1000
SECTORS = {  # name -> (what to ask the register for, Levi's business model)
    "dental": (["Dental", "Dentist"], "dental"), "dermatology": (["Dermatology"], None), "physical therapy": (["Physical Therap"], None),
    "optometry": (["Optometr"], None), "behavioral health": (["Mental Health", "Behavioral"], None), "home health": (["Home Health"], None),
    "hospice": (["Hospice"], None), "urgent care": (["Urgent Care"], None), "ophthalmology": (["Ophthalmology"], None),
    "podiatry": (["Podiatrist"], None), "chiropractic": (["Chiropractor"], None), "pharmacy": (["Pharmacy"], None)}
STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC "
             "SD TN TX UT VT VA WA WV WI WY".split())
LEGAL = re.compile(r"(\s+(INC|INCORPORATED|LLC|L L C|PLLC|P L L C|PC|P C|PA|P A|LTD|LLP|LP|L P|CORP|CORPORATION|COMPANY|CO|PS|SC|PROFESSIONAL|THE))+$")


def _key(name: str) -> str:
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()  # Café and CAFE are one name
    name = " ".join(re.sub(r"[^A-Z0-9& ]", " ", name.upper().replace("'", "")).split())
    name = LEGAL.sub("", re.sub(r"^(D ?B ?A|THE) ", "", name))
    return re.sub(r"\bOF TX$", "OF TEXAS", name).strip("& ")


def _title(name: str) -> str:
    small = {"OF", "AND", "THE", "FOR", "AT", "IN"}
    ws = name.split()
    keep = re.compile(r"[^AEIOUY]{1,3}|I{1,3}|IV|USA?|[A-Z0-9]{1,2}(&[A-Z0-9]{1,2})+")  # initials and numerals
    return " ".join(w.lower() if i and w in small else w if keep.fullmatch(w) else w.capitalize() for i, w in enumerate(ws))


def _ask(levi, **params) -> tuple[list, bool]:
    """All pages of one question. The register stops at 1,200 answers: then the second value is True."""
    out = []
    for skip in range(0, DEEPEST + 1, PAGE):
        r = levi.http.json(API + urlencode({"version": "2.1", "enumeration_type": "NPI-2", "limit": PAGE, "skip": skip} | params, quote_via=quote), cache_days=7, timeout=40)
        if r is None or "results" not in r:
            raise RuntimeError("the provider register did not answer. Try again later")
        out += r["results"]
        if len(r["results"]) < PAGE:
            return out, False
    return out, True


def _area(levi, ask: dict, zips: str, short: list) -> list:
    """Everything in the ZIP codes that start so. A crowded area is asked one digit deeper, down to single ZIP codes."""
    rows, more = _ask(levi, **ask, postal_code=zips + ("*" if len(zips) < 5 else ""))
    if more and len(zips) < 5:
        for digit in "0123456789":
            rows += _area(levi, ask, zips + digit, short)
    elif more:
        short.append(zips)
    return rows


def groups(levi, sector: str, state: str, least: int = 2) -> dict:
    sector, state = " ".join(sector.lower().split()), state.strip().upper()
    if sector not in SECTORS:
        raise ValueError("the register covers: " + ", ".join(SECTORS))
    if state not in STATES:
        raise ValueError("which US state? Two letters, such as TX")
    found, short = {}, []
    for word in SECTORS[sector][0]:
        ask = {"taxonomy_description": word + "*", "state": state}
        rows, more = _ask(levi, **ask)
        if more:  # too many for one question: ask for each ZIP area among those seen
            areas = {a["postal_code"][:2] for r in rows for a in r["addresses"] if a["state"] == state}
            for area in sorted(areas):
                rows += _area(levi, ask, area, short)
            levi.log(f"{word}: {len({r['number'] for r in rows})} registrations in {state}")
        for r in rows:
            main = next((t for t in r["taxonomies"] if t.get("primary")), {})
            if r["basic"].get("status", "A") == "A" and word.lower() in (main.get("desc") or "").lower():
                found[r["number"]] = r
    by: dict = {}
    for r in found.values():
        b = r["basic"]
        legal = b.get("parent_organization_legal_business_name") or b["organization_name"]
        g = by.setdefault(_key(legal), {"legal": legal, "names": Counter(), "places": {}, "npis": []})
        g["npis"].append(r["number"])
        for n in r.get("other_names") or []:
            if n.get("type") == "Doing Business As" and n.get("organization_name"):
                g["names"][_key(n["organization_name"])] += 1
        for a in r["addresses"]:
            if a["address_purpose"] == "LOCATION" and a["state"] == state:
                g["places"][(re.sub(r"\W+", " ", a["address_1"].upper()).strip(), a["postal_code"][:5])] = a["city"].title()
    out = []
    for key, g in by.items():
        if len(g["places"]) < least or not key:
            continue
        brand, times = g["names"].most_common(1)[0] if g["names"] else ("", 0)
        out.append({"name": _title(brand if brand and times * 2 > len(g["npis"]) else key), "legal": g["legal"], "locations": len(g["places"]),
                    "city": Counter(g["places"].values()).most_common(1)[0][0], "npi": sorted(g["npis"])[0]})
    out.sort(key=lambda g: (-g["locations"], g["name"]))
    return {"sector": sector, "state": state, "registrations": len(found), "groups": out, "incomplete": short}


def add(levi, sector: str, state: str, least: int = 2, top: int = 200, thesis: str | None = None) -> dict:
    r = groups(levi, sector, state, max(2, least))
    r["added"] = r["updated"] = 0
    t = levi.thesis(thesis) if thesis else levi.thesis(f"{r['sector']} groups in {r['state']}")
    levi.db.save_thesis(t)
    for g in r["groups"][:top]:
        old = levi.db.company(g["name"]) or levi.db.company(g["legal"])
        if old and old["state"] and old["state"] != r["state"]:
            levi.log(f"left out {g['name']}: a company of that name in {old['state']} is already tracked")
            continue
        note = {"sector": r["sector"], "legal_name": g["legal"], "locations": g["locations"], "state": r["state"],
                "url": f"https://npiregistry.cms.hhs.gov/provider-view/{g['npi']}"}
        c = {"name": old["name"] if old else g["name"], "profile": {"register": note}}
        if not old:
            c |= {"city": g["city"], "state": r["state"], "category": r["sector"].capitalize(), "model": SECTORS[r["sector"]][1], "thesis": t["name"]}
        cid = levi.db.upsert_company(c)
        levi.score_company(cid)
        r["updated" if old else "added"] += 1
    return r


def to_text(r: dict) -> str:
    L = [f"{r['registrations']:,} {r['sector']} registrations in {r['state']}, {len(r['groups'])} groups with several locations. "
         f"{r['added']} added, {r['updated']} already tracked.", ""]
    L += [f"{g['locations']:>4} registered locations  {g['name']}, {g['city']}" for g in r["groups"][:25]]
    if r["incomplete"]:
        L.append("The register would not list everything in ZIP areas " + ", ".join(r["incomplete"]) + ".")
    return "\n".join(L + ["", "The register keeps old addresses and does not say who owns a group. Check ownership before calling."])
