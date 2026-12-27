"""One step from 'HVAC in Texas, $5M to $20M' to a list of who to call: the directory, then websites, then past sales.
Free, no AI. Headcounts are from 2020-21 and revenue is an estimate, so the list says so every time."""
from __future__ import annotations

import re

from . import directory, reader
from . import owner as OW

MOST = 500
# The census puts these trades under one code. A name often says which one it is; a name that says neither is kept.
TRADES = {"hvac": r"\bair\b|a/?c\b|heat|cool|hvac|climate|comfort|refriger|mechanical|temp|furnace|energy|thermal",
          "plumbing": r"plumb|drain|sewer|septic|rooter|pip(?:e|ing)|mechanical"}
OTHER = r"plumb|drain|sewer|septic|rooter|\bfire\b|sprinkler|irrigation|\bpools?\b|solar|\bpip(?:es?|ing|elines?)\b|insulation|electric"


def wanted(text: str) -> str | None:
    low = text.lower()
    air, water = re.search(r"hvac|heating|cooling|\bair\b", low), "plumb" in low
    return "hvac" if air and not water else "plumbing" if water and not air else None


def fits(name: str, only: str | None) -> bool:
    if not only:
        return True
    other = OTHER if only == "hvac" else r"\bair\b|heat|cool|hvac|refriger|\bfire\b|sprinkler|irrigation|\bpools?\b|solar"
    return bool(re.search(TRADES[only], name, re.I)) or not re.search(other, name, re.I)


def choose(levi, p: dict) -> dict:
    """The companies a hunt would take, before anything is saved."""
    if not directory.about(levi.s.home):
        raise ValueError("the company directory is not loaded yet. Load it once with `levi directory --load`, or on the Directory page (free, about 450 MB)")
    said = str(p.get("industry") or "").strip()
    if re.fullmatch(r"[\d|, ]+", said):
        codes = [c.strip() for c in re.split(r"[|,]", said) if c.strip()]
    else:
        codes = [i["code"] for i in directory.industries(said)[:1]]
    if not codes:
        raise ValueError("no industry of that name. Try another word, or a NAICS code")
    only = p.get("only") or wanted(said)
    if only and only not in TRADES:
        raise ValueError("only can be hvac or plumbing")
    if not any(c.startswith("23822") for c in codes):
        only = None
    f = directory.clean({"naics": "|".join(codes), "state": p.get("state"), "city": p.get("city"), "min_revenue": p.get("min_revenue"),
                         "max_revenue": p.get("max_revenue"), "min_jobs": p.get("min_people"), "max_jobs": p.get("max_people"),
                         "franchise": None if p.get("franchisees") else "none"}) | {"middle": True}
    if not f.get("state"):
        raise ValueError("which US state? Two letters, such as TX")
    r = directory.search(levi.s.home, f, per_page=5000)
    known = OW.buyers(levi.s.home)
    rows = [x for x in r["rows"] if fits(x["name"], only) and not OW.is_buyer(x["name"], None, known)]
    top = min(MOST, max(1, int(p.get("top") or 200)))
    title = (directory.industry(codes[0]) or {}).get("title") or codes[0]
    return {"rows": rows[:top], "match": r["total"], "other_trade": sum(not fits(x["name"], only) for x in r["rows"]), "more": max(0, len(rows) - top), "industry": title, "franchisees": bool(p.get("franchisees")),
            "thesis": p.get("thesis") or f"{only or (title if said[:1].isdigit() else said)} {' '.join(f['state'])}".lower()}


def run(levi, p: dict) -> dict:
    got = choose(levi, p)
    if not got["rows"]:
        return got | {"ids": [], "added": 0, "calls": [], "owner": None, "read": None}
    levi.log(f"{got['match']} companies match; taking {len(got['rows'])}")
    a = directory.add(levi, [r["id"] for r in got["rows"]], got["thesis"])
    ids = list(dict.fromkeys(a["added"] + a["tracked"]))
    rows = [r for r in map(levi.db.company, ids) if r["status"] != "passed" and not r["owned"] and not r["no_contact"]]
    levi.log(f"finding and reading {len(rows)} websites")
    read = reader.run(levi, rows)
    levi.log("looking for past sales")
    owner = OW.run(levi, rows, ai=False)
    mine = set(ids)
    return got | {"thesis": a["thesis"], "ids": ids, "added": len(a["added"]), "read": read, "owner": owner,
                  "calls": [r for r in reader.call_list(levi) if r["id"] in mine]}


def to_text(r: dict, show: int = 25) -> str:
    if not r["ids"]:
        return f"No company matches in {r['industry']}. Try a wider size, or no size at all."
    by = {k: [c for c in r["owner"]["companies"] if c["verdict"] == k] for k in ("sold", "possible")}
    L = [f"{r['industry']}: {r['match']:,} companies have a middle estimate in your range."
         + (f" {r['other_trade']} left out because their name shows another trade." if r["other_trade"] else "")
         + ("" if r["franchisees"] else " Franchisees are left out.")
         + (f" {r['more']} more were left for later: raise --top." if r["more"] else ""),
         f"{len(r['ids'])} are now under the thesis {r['thesis']} ({r['added']} new). {len(r['read']['read'])} websites read, {len(r['calls'])} companies to call."]
    if by["sold"]:
        L += ["", "Already sold, so left out:"] + [f"- {c['name']}: {c['evidence'][0]['buyer']} {c['evidence'][0]['url']}" for c in by["sold"]]
    if by["possible"]:
        L += ["", "Possibly sold, so listed last. Look before you call:"] + [f"- {c['name']}: {c['evidence'][0]['buyer']} {c['evidence'][0]['url']}" for c in by["possible"]]
    if r["calls"]:
        L += ["", f"Who to call first{f' (the first {show})' if len(r['calls']) > show else ''}:", reader.calls_text(r["calls"][:show])]
    gone = {c["id"] for c in r["owner"]["companies"] if c["verdict"] != "none"}
    shut = [q for q in r["read"]["quiet"] if "asks programs" in q["why"] and q["id"] not in gone]
    if shut:
        L += ["", f"{len(shut)} more have a website that programs are asked not to read. Open these yourself:"] + [f"- {q['name']}: {q['url']}" for q in shut[:show]]
    if r["read"].get("gone"):
        L += ["", f"{len(r['read']['gone'])} had a web address that is now for sale or switched off, so they may have closed:"] + [f"- {q['name']}: {q['url']}" for q in r["read"]["gone"][:show]]
    L += ["", "Headcount and payroll are from 2020-21 and revenue is an estimate. Some have since closed or been sold: 'no sale found' does not mean "
          f"independent. {len(r['ids']) - len(r['read']['read'])} have no website Levi could find or read; they stay among your targets, and those with a phone number in a staff plan filing are on the list."]
    return "\n".join(L)
