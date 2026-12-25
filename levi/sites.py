"""Find a company's own website without AI or a search engine: try the addresses its name suggests, and believe one only if
the page itself names the company and the place it is in. Levi reads at most a handful of pages for each company."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor

from .http import Cancelled, html_to_text
from .register import _key

STATE = dict(p.split(":") for p in (
    "AL:Alabama AK:Alaska AZ:Arizona AR:Arkansas CA:California CO:Colorado CT:Connecticut DE:Delaware FL:Florida GA:Georgia HI:Hawaii ID:Idaho "
    "IL:Illinois IN:Indiana IA:Iowa KS:Kansas KY:Kentucky LA:Louisiana ME:Maine MD:Maryland MA:Massachusetts MI:Michigan MN:Minnesota "
    "MS:Mississippi MO:Missouri MT:Montana NE:Nebraska NV:Nevada OH:Ohio OK:Oklahoma OR:Oregon PA:Pennsylvania TN:Tennessee TX:Texas UT:Utah "
    "VT:Vermont VA:Virginia WA:Washington WI:Wisconsin WY:Wyoming").split()) | {
    "NC": "North Carolina", "SC": "South Carolina", "ND": "North Dakota", "SD": "South Dakota", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "WV": "West Virginia", "RI": "Rhode Island", "DC": "Washington"}
PARKED = re.compile(r"domain (is |may be )?for sale|buy this domain|parked (free|domain)|this domain", re.I)


FILLER = {"service", "services", "company", "group", "enterprises", "solutions", "systems", "contractors", "contracting", "associates"}


def _words(name: str) -> list[str]:
    ws = [w for w in _key(name.split("(")[0]).lower().split() if w not in ("&", "and", "of", "the")]
    while len(ws) > 2 and ws[-1] in FILLER:
        ws.pop()
    return ws


def guesses(name: str, state: str | None = None) -> list[str]:
    words = [w if w == "&" else w.replace("&", "") for w in _key(name.split("(")[0]).lower().split()]
    plain = [w for w in words if w not in ("&", "and", "of", "the")]
    joined = "".join(plain)
    tries = [joined, "".join("and" if w == "&" else w for w in words), "-".join(plain) if len(plain) > 1 else ""]
    core = "".join(_words(name)).replace("&", "")
    tries += [core] + (["".join(plain[:-1])] if len(plain) > 2 and len("".join(plain[:-1])) >= 7 else [])
    trade = re.match(r"(.+?) heating (?:& |and )?(?:air|cooling|ac)\b", " ".join(words))
    if trade:  # few firms spell out "heating and air conditioning" in their address
        who = re.sub(r"[^a-z0-9]", "", trade[1])
        tries += [who + "heatingandair", who + "heatingair", who + "heatingandcooling", who + "hvac"]
    if state:
        tries.append(joined + state.lower())
    return [f"https://www.{t}.com/" for t in dict.fromkeys(tries) if 5 <= len(t) <= 40][:8]


def proof(text: str, name: str, city: str | None, state: str | None, zip5: str | None) -> str | None:
    """What on the page ties it to this company, or None."""
    low = " " + re.sub(r"[^a-z0-9&]+", " ", text.lower().replace("'", "").replace("’", "")) + " "
    words = _words(name)
    phrase = " ".join(words)
    if not words or f" {phrase} " not in low.replace(" & ", " ").replace(" and ", " ").replace(" of ", " ").replace(" the ", " "):
        return None
    if zip5 and f" {zip5} " in low:
        return f"names the company and its ZIP code {zip5}"
    if zip5 and state and re.search(rf" (?:{state.lower()}|{STATE.get(state, '-').lower()}) {zip5[:3]}\d\d ", low):
        return f"names the company and an address in its ZIP area {zip5[:3]}"
    town = re.sub(r"[^a-z0-9]+", " ", (city or "").lower()).strip()
    where = STATE.get(state or "", "").lower()
    if town and state and (f" {town} {state.lower()} " in low or f" {town} {where} " in low):
        return f"names the company and {city}, {state}"
    return None


def find(http, name: str, city: str | None, state: str | None, zip5: str | None = None) -> tuple[str, str] | None:
    for url in guesses(name, state):
        status, html = http.get(url, timeout=10)
        if status != 200 or PARKED.search(html[:5000]):
            continue
        for page in ("", "contact", "contact-us"):
            if page:
                status, html = http.get(url + page, timeout=10)
            why = proof(_visible(html), name, city, state, zip5) if status == 200 else None
            if why:
                return url, why
    return None


def _visible(html: str) -> str:
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    places = " ".join(re.findall(r'"(?:postalCode|addressLocality|addressRegion|name)"\s*:\s*"([^"]{2,80})"', html))  # how sites tell search engines
    return " ".join([title[1] if title else "", html_to_text(html, 400_000), places])


def run(levi, rows: list, log=None) -> dict:
    rows = [r for r in rows if not r["website"] and (r["city"] or r["state"])]
    out = {"asked": len(rows), "found": []}

    def one(r):
        zip5 = (json.loads(r["profile"] or "{}").get("directory") or {}).get("zip")
        return r, find(levi.http, r["name"], r["city"], r["state"], zip5)
    with ThreadPoolExecutor(8) as pool:  # different sites, so nobody is asked faster than once a second
        jobs = [pool.submit(one, r) for r in rows]
        try:
            for n, j in enumerate(jobs, 1):
                r, hit = j.result()
                if hit:
                    levi.db.upsert_company({"name": r["name"], "website": hit[0], "profile": {"site_proof": hit[1]}})
                    out["found"].append({"id": r["id"], "name": r["name"], "url": hit[0], "why": hit[1]})
                if n % 25 == 0:
                    levi.log(f"{n} of {len(rows)} looked up, {len(out['found'])} websites found")
        except Cancelled:
            pool.shutdown(cancel_futures=True)
            raise
    return out


def to_text(r: dict) -> str:
    L = [f"{len(r['found'])} websites found for {r['asked']} companies without one."]
    return "\n".join(L + [f"{f['name']}: {f['url']} ({f['why']})" for f in r["found"]])
