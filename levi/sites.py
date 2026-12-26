"""Find a company's own website without AI or a search engine: look it up in open map data (places.py), try the addresses its name
suggests, and believe one only if the page itself names the company and the place it is in. A few pages at most for each company."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from urllib.parse import urlencode, urljoin, urlparse

from . import places
from .db import SHARED_HOSTS, domain_of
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
TRADE = set("heating cooling air ac hvac conditioning plumbing electric electrical drain roofing mechanical construction builders landscaping lawn pest "
            "machine manufacturing dental veterinary restaurant trucking transport logistics cleaning painting concrete insurance refrigeration".split())
# words that thousands of companies start with: on their own they identify nobody
COMMON = {w for s in STATE.values() for w in s.lower().split()} | set("north south east west northern southern eastern western central american america "
          "national united quality first best premier professional advanced superior reliable all pro metro city".split())
# pages about companies, not pages of companies
DIRECTORIES = re.compile(r"(^|\.)(bbb|yellowpages|mapquest|dnb|buzzfile|manta|zoominfo|indeed|glassdoor|bizapedia|opencorporates|chamberofcommerce|angi|"
                         r"homeadvisor|thumbtack|houzz|nextdoor|porch|crunchbase|bloomberg|google|bing|wikipedia|reddit|tripadvisor|opengovus|federalpay)\.")


def _words(name: str) -> list[str]:
    ws = [w for w in _key(name.split("(")[0]).lower().split() if w not in ("&", "and", "of", "the")]
    while len(ws) > 2 and ws[-1] in FILLER:
        ws.pop()
    return ws


def _core(words: list[str]) -> list[str]:
    """The words before the first trade word: 'stans' in 'stans heating air plumbing'. Empty when there are none."""
    n = next((i for i, w in enumerate(words) if w in TRADE or w in FILLER), len(words))
    return words[:n]


def guesses(name: str, state: str | None = None) -> list[str]:
    """Addresses worth trying, likeliest first."""
    words = [w if w == "&" else w.replace("&", "") for w in _key(name.split("(")[0]).lower().split()]
    plain = [w for w in words if w not in ("&", "and", "of", "the")]
    joined, core = "".join(plain), "".join(_words(name)).replace("&", "")
    who, st = "".join(_core(plain)), (state or "").lower()
    tries = [joined, "".join("and" if w == "&" else w for w in words), core]
    tries += ["".join(plain[:-1])] if len(plain) > 2 and len("".join(plain[:-1])) >= 7 else []
    if who and re.search(r"\b(heating|cooling|air|hvac)\b", " ".join(plain)):  # few firms spell out "heating and air conditioning" in their address
        tries += [who + x for x in ("hvac", "heatingandair", "heatingandcooling", "heatingair", "ac")]
    if who and len(who) < len(core):
        tries += [who, who + "inc"]
    tries += [core + "inc", core + st if st else "", "-".join(plain) if len(plain) > 1 else ""]
    if len(plain) > 3:  # American Building Maintenance Company: abmco
        letters = "".join(w[0] for w in plain)
        tries += [letters + "inc", letters + plain[-1]]
    made = [f"https://www.{t}.com/" for t in dict.fromkeys(tries) if 5 <= len(t) <= 40][:12]
    return made + [f"https://www.{t}.net/" for t in dict.fromkeys([joined, core]) if 5 <= len(t) <= 40][:1]


def _flat(text: str) -> str:
    low = " " + re.sub(r"[^a-z0-9]+", " ", text.lower().replace("'", "").replace("\u2019", "")) + " "
    return re.sub(r" (?:and|of|the)(?= )", "", low).replace(" brothers ", " bros ").replace(" air conditioning ", " ac ").replace(" a c ", " ac ")


def proof(text: str, name: str, city: str | None, state: str | None, zip5: str | None, own_name: bool = True) -> str | None:
    """What on the page ties it to this company, or None. own_name: the address itself is made of the company's name."""
    low, words = _flat(text), _words(name)
    full = _named(low, name)
    short = _core(words)
    if set(short) <= COMMON | set(_flat(city or "").split()):  # "Texas" beside a Texan ZIP code proves nothing
        short = []
    # with the exact ZIP code beside it, the first distinctive words are enough: "Stan's" for "Stan's Heating & Air"
    near = len("".join(short)) >= 5 and f" {' '.join(short)} " in low or len("".join(words)) >= 9 and "".join(words) in low.replace(" ", "")
    if zip5 and f" {zip5} " in low and (full or near and own_name):
        return f"names the company and its ZIP code {zip5}"
    if not full:
        return None
    if zip5 and state and re.search(rf" (?:{state.lower()}|{STATE.get(state, '-').lower()}) {zip5[:3]}\d\d ", low):
        return f"names the company and an address in its ZIP area {zip5[:3]}"
    town = " ".join(re.sub(r"[^a-z0-9]+", " ", (city or "").lower()).split())
    where = STATE.get(state or "", "").lower()
    if town and state and (f" {town} {state.lower()} " in low or f" {town} {where} " in low):
        return f"names the company and {city}, {state}"
    return None


def pages(html: str, base: str, like: str, most: int = 3) -> list[str]:
    """Pages of the same site that the page itself links to and whose address or text matches."""
    out: dict = {}
    for href, inner in re.findall(r"""(?is)<a\b[^>]*?\bhref=["']([^"'#]+)[^>]*>(.*?)</a>""", html):
        try:
            url = urljoin(base, unescape(href.strip()))
            same = domain_of(url) == domain_of(base) and urlparse(url).scheme in ("http", "https")
        except ValueError:
            continue
        said = " ".join(re.sub(r"<[^>]+>", " ", inner).split())[:60]
        if same and not re.search(r"\.(pdf|jpe?g|png|docx?|zip)$", url, re.I) and re.search(like, urlparse(url).path.replace("-", " ") + " " + said, re.I):
            out.setdefault(url.rstrip("/"), url)
    return sorted(out.values(), key=len)[:most]


def check(http, url: str, name: str, city: str | None, state: str | None, zip5: str | None, strict: bool = False) -> str | None:
    """strict: the page must carry the full name. Open the page, and if it does not say enough, its own contact, about and location pages."""
    status, html = http.get(url, timeout=10)
    if status != 200 or PARKED.search(html[:5000]):
        return None
    text, words = _visible(html), _core(_words(name)) or _words(name)
    own = not strict and "".join(words) in (domain_of(url) or "").replace("-", "")
    why = proof(text, name, city, state, zip5, own)
    if why or not words or "".join(words) not in _flat(text + " " + (domain_of(url) or "")).replace(" ", ""):
        return why  # proven, or a page that has nothing to do with this name
    more = pages(html, url, r"\b(contact|about|location|find us|office)") or [url + "contact", url + "contact-us"]
    for page in more:
        status, html = http.get(page, timeout=10)
        why = proof(text[:300] + " " + _visible(html), name, city, state, zip5, own) if status == 200 else None
        if why:
            return why
    return None


def from_map(http, listed: list, name: str, city: str | None, state: str | None, zip5: str | None) -> tuple[str, str] | None:
    """The same proof as for a guess. One thing more counts: the map has this very name at this ZIP code, and the site names the company."""
    for p in listed:
        at = urlparse(p.url)
        home = next((u for u in dict.fromkeys((f"https://{at.netloc}/", f"{at.scheme}://{at.netloc}/")) if http.get(u, timeout=10)[0] == 200), None)
        if not home:
            continue
        for url in dict.fromkeys((home, home + p.url.split(at.netloc, 1)[1].lstrip("/"))):
            why = check(http, url, name, city, state, zip5, strict=not p.same)
            if why:
                return home, why
        if p.same and zip5 and p.zip == zip5:
            html = http.get(home, timeout=10)[1]
            if not PARKED.search(html[:5000]) and _named(_flat(_visible(html)), name):
                return home, f"names the company, and Overture Maps lists this site at its ZIP code {zip5}"
    return None


def _named(low: str, name: str) -> bool:
    said = _flat(" ".join(_words(name)))
    return bool(said.strip()) and said in low


def find(http, name: str, city: str | None, state: str | None, zip5: str | None = None, key: str | None = None, listed=()) -> tuple[str, str] | None:
    """listed: places from the map. key: a SerpAPI key. With it, one paid Google search follows when nothing else was right. The same
    proof is asked of its results."""
    here = [p for p in listed if p.same and p.zip == zip5]  # a namesake elsewhere waits until the guesses have failed
    hit = from_map(http, here, name, city, state, zip5)
    if hit:
        return hit
    tried = guesses(name, state)
    for url in tried:
        why = check(http, url, name, city, state, zip5)
        if why:
            return url, why
    hit = from_map(http, [p for p in listed if p not in here], name, city, state, zip5)
    if hit:
        return hit
    if key:
        q = urlencode({"engine": "google", "q": f"{name.split('(')[0].strip()} {city or ''} {state or ''}", "num": 10, "api_key": key})
        found = (http.json(f"https://serpapi.com/search.json?{q}", cache_days=60) or {}).get("organic_results") or []
        for d in list(dict.fromkeys(domain_of(r.get("link")) for r in found))[:6]:
            if not d or d in SHARED_HOSTS or DIRECTORIES.search(d) or f"https://www.{d}/" in tried:
                continue
            why = check(http, f"https://{d}/", name, city, state, zip5)
            if why:
                return f"https://{d}/", why
    return None


def _visible(html: str) -> str:
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    places = " ".join(re.findall(r'"(?:postalCode|addressLocality|addressRegion|name)"\s*:\s*"([^"]{2,80})"', html))  # how sites tell search engines
    return " ".join([unescape(title[1]) if title else "", html_to_text(html, 400_000), places])


def run(levi, rows: list, search: bool = False) -> dict:
    """search=True also spends one SerpAPI search on each company that no guess found."""
    rows = [r for r in rows if not r["website"] and (r["city"] or r["state"])]
    mapped = places.prepare(levi, rows)

    def key(r):  # someone looked for without the map is worth looking for again with it
        return levi.db.key("no website found", r["name"], r["city"], r["state"], search, *["map"] * ((r["state"] or "").upper() in mapped))
    rows = [r for r in rows if not levi.db.cache_get(key(r), 30)]
    missed, before = [], levi.http.reached()
    out = {"asked": len(rows), "found": []}

    def one(r):
        zip5 = (json.loads(r["profile"] or "{}").get("directory") or {}).get("zip")
        st = (r["state"] or "").upper()
        listed = places.lookup(levi.s.home, r["name"], r["city"], st, zip5) if st in mapped else ()
        return r, find(levi.http, r["name"], r["city"], r["state"], zip5, levi.s.serpapi_key if search else None, listed)
    with ThreadPoolExecutor(16) as pool:  # different sites, so nobody is asked faster than once a second
        jobs = [pool.submit(one, r) for r in rows]
        try:
            for n, j in enumerate(jobs, 1):
                r, hit = j.result()
                if hit:
                    levi.db.upsert_company({"name": r["name"], "website": hit[0], "profile": {"site_proof": hit[1]}})
                    out["found"].append({"id": r["id"], "name": r["name"], "url": hit[0], "why": hit[1]})
                else:
                    missed.append(r)
                if n % 25 == 0:
                    levi.log(f"{n} of {len(rows)} looked up, {len(out['found'])} websites found")
        except Cancelled:
            pool.shutdown(cancel_futures=True)
            raise
    if out["found"] or levi.http.reached() > before:  # the network works, so a scheduled run need not ask for the others again this month
        for r in missed:
            levi.db.cache_put(key(r), True)
    return out


def to_text(r: dict) -> str:
    L = [f"{len(r['found'])} websites found for {r['asked']} companies without one."]
    return "\n".join(L + [f"{f['name']}: {f['url']} ({f['why']})" for f in r["found"]])


def suggest(levi, cid: int, url: str) -> str:
    """An address someone proposes, an assistant for example. Kept only with the same proof as any other."""
    from .fill import _public
    row, url = levi.db.company(cid), url.strip()
    url = url if "://" in url else "https://" + url
    if row["website"]:
        raise ValueError(f"{row['name']} already has a website: {row['website']}. A person can change it in Levi")
    if not _public(url) or domain_of(url) in SHARED_HOSTS or DIRECTORIES.search(domain_of(url)):
        raise ValueError("give the company's own website, not a directory or a social network")
    if not (row["city"] or row["state"]):
        raise ValueError(f"Levi does not know where {row['name']} is, so it cannot tell it from a namesake. Add its city and state first")
    zip5 = (json.loads(row["profile"] or "{}").get("directory") or {}).get("zip")
    home = "{0.scheme}://{0.netloc}/".format(urlparse(url))
    for page in dict.fromkeys((url, home)):
        why = check(levi.http, page, row["name"], row["city"], row["state"], zip5)
        if why:
            levi.db.upsert_company({"name": row["name"], "website": home, "profile": {"site_proof": why}})
            levi.score_company(cid)
            return f"Saved {home} for {row['name']}: the site {why}."
    status, _ = levi.http.get(home, timeout=10)
    said = "the site asks programs not to read it" if status == 999 else "the site could not be opened" if status != 200 else \
        f"no page Levi read names both {row['name']} and {row['city'] or row['state']}"
    raise ValueError(f"Not saved: {said}. If you are sure, the user can enter it by hand in Levi")
