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
PARKED = re.compile(r"domain (is |may be )?for sale|buy this domain|parked (free|domain)|this domain|location\.href=.{1,2}/lander|account (?:has been )?suspended|slot gacor|situs (?:slot|judi)|togel", re.I)


FILLER = {"service", "services", "company", "group", "enterprises", "solutions", "systems", "contractors", "contracting", "associates"}
TRADE = set("heating cooling air ac hvac conditioning plumbing electric electrical drain roofing mechanical construction builders landscaping lawn pest "
            "machine manufacturing dds dmd dvm dentistry orthodontics dental veterinary restaurant trucking transport logistics cleaning painting concrete insurance refrigeration".split())
# words that thousands of companies start with: on their own they identify nobody
COMMON = {w for s in STATE.values() for w in s.lower().split()} | set("north south east west northern southern eastern western central american america "
          "national united quality first best premier professional advanced superior reliable all pro metro city".split())
# pages about companies, not pages of companies
DIRECTORIES = re.compile(r"(^|\.)(bbb|yellowpages|mapquest|dnb|buzzfile|manta|zoominfo|indeed|glassdoor|bizapedia|opencorporates|chamberofcommerce|angi|"
                         r"homeadvisor|thumbtack|houzz|nextdoor|porch|crunchbase|bloomberg|google|bing|wikipedia|reddit|tripadvisor|opengovus|federalpay|hub|covetruspharmacy|vetsfirstchoice|securevetsource|ourvet)\.")


DEGREE = r"(?:dds|dmd|dvm|vmd|od|dc|dpm|md|cpa)"
SPELLED = re.compile(r"\b(?:d\W{0,2}d\W{0,2}s|d\W{0,2}m\W{0,2}d|d\W{0,2}v\W{0,2}m|v\W{0,2}m\W{0,2}d|p\W{0,2}l\W{0,2}l\W{0,2}c|p\W{0,2}l\W{0,2}c|p\W{0,2}c)\b", re.I)


def tidy(name: str) -> str:
    """D.D.S., D D S and DDS are one word, and so are P.C. and PC."""
    return SPELLED.sub(lambda m: re.sub(r"\W", "", m[0]), name)


def people(name: str) -> list[tuple[str, str]]:
    """(first, last) of the professionals a practice is registered under: 'Daniel M Etheridge DDS' trades as something else entirely."""
    low = " ".join(re.sub(r"[^a-z&,]+", " ", tidy(name).lower().replace("'", "")).split())
    if not re.search(rf"\b{DEGREE}\b", low):
        return []
    out = []
    for part in re.split(r"&|,|\band\b", low):
        ws = [w for w in part.split() if not re.fullmatch(rf"{DEGREE}|drs?|ms|msd|phd|pc|pllc|plc|llc|ltd|inc|pa|gp|jr|sr|ii|iii|iv|associates?|assoc", w)]
        if 2 <= len(ws) <= 4 and len(ws[0]) > 1 and len(ws[-1]) > 2 and not {*ws} & (TRADE | COMMON | FILLER | {"of", "center", "dentistry", "care", "family"}):
            out.append((ws[0], ws[-1]))
    return out


def _practice(low: str, name: str) -> bool:
    """The page names one of them as a professional: 'Dr. Daniel Etheridge' or 'Daniel M. Etheridge, DDS'."""
    said = SPELLED.sub(lambda m: re.sub(r"\W", "", m[0]), low)
    return any(re.search(rf" drs? {a} (?:\w{{1,12}} )?{b} | {a} (?:\w{{1,12}} )?{b} (?:jr |sr |ii |iii |iv )?{DEGREE} ", said) for a, b in people(name))


def _words(name: str) -> list[str]:
    ws = [w for w in _key(tidy(name.split("(")[0])).lower().split() if w not in ("&", "and", "of", "the", "lc")]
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
    for _, last in people(name)[:1]:
        kind = "vet" if re.search(r"\b[DV] ?V?M\b.*", tidy(name), re.I) and "dmd" not in tidy(name).lower() else "dental"
        tries = ["dr" + last, last + kind] + ([last + "dds"] if kind == "dental" else []) + tries
    if len(plain) > 3:  # American Building Maintenance Company: abmco
        letters = "".join(w[0] for w in plain)
        tries += [letters + "inc", letters + plain[-1]]
    made = [f"https://www.{t}.com/" for t in dict.fromkeys(tries) if 5 <= len(t) <= 40][:12]
    return made + [f"https://www.{t}.net/" for t in dict.fromkeys([joined, core]) if 5 <= len(t) <= 40][:1]


def _flat(text: str) -> str:
    low = " " + re.sub(r"[^a-z0-9]+", " ", text.lower().replace("'", "").replace("\u2019", "")) + " "
    return re.sub(r" (?:and|of|the)(?= )", "", low).replace(" brothers ", " bros ").replace(" air conditioning ", " ac ").replace(" a c ", " ac ")


def proof(text: str, name: str, city: str | None, state: str | None, zip5: str | None, own_name: bool = True, phone: str | None = None) -> str | None:
    """What on the page ties it to this company, or None. own_name: the address itself is made of the company's name."""
    low, words = _flat(text), _words(name)
    full = _named(low, name) or _practice(low, name)
    short = _core(words)
    if set(short) <= COMMON | set(_flat(city or "").split()):  # "Texas" beside a Texan ZIP code proves nothing
        short = []
    # with the exact ZIP code beside it, the first distinctive words are enough: "Stan's" for "Stan's Heating & Air"
    near = len("".join(short)) >= 5 and f" {' '.join(short)} " in low or len("".join(words)) >= 9 and "".join(words) in low.replace(" ", "")
    if zip5 and f" {zip5} " in low and (full or near and own_name):
        return f"names the company and its ZIP code {zip5}"
    if phone and (full or own_name) and re.search(r"(?<!\d)" + r"\D{0,3}".join(re.findall(r"\d+", phone)) + r"(?!\d)", text):
        return f"shows the phone number the company gives in its staff plan filing, {phone}"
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


def check(http, url: str, name: str, city: str | None, state: str | None, zip5: str | None, strict: bool = False, phone: str | None = None) -> str | None:
    """strict: the page must carry the full name. Open the page, and if it does not say enough, its own contact, about and location pages."""
    status, html = http.get(url, timeout=10)
    if status != 200 or PARKED.search(html[:5000]):
        return None
    text, words = _visible(html), _core(_words(name)) or _words(name)
    who = people(name)
    if who:
        words = [next((b for _, b in who if b in _flat(text + " " + (domain_of(url) or "")).replace(" ", "")), who[0][1])]
    own = not strict and "".join(words) in (domain_of(url) or "").replace("-", "")
    why = proof(text, name, city, state, zip5, own, phone)
    if why or not words or "".join(words) not in _flat(text + " " + (domain_of(url) or "")).replace(" ", ""):
        return why  # proven, or a page that has nothing to do with this name
    more = pages(html, url, r"\b(contact|about|location|find us|office" + (r"|meet|team|doctors?|dentists?|staff" if who else "") + ")") or [url + "contact", url + "contact-us"]
    for page in more:
        status, html = http.get(page, timeout=10)
        why = proof(text[:300] + " " + _visible(html), name, city, state, zip5, own, phone) if status == 200 else None
        if why:
            return why
    return None


def _same_trade(low: str, name: str, category: str | None) -> bool:
    """The page is about the company's kind of business. A site can pass to someone else in the same building."""
    said = {w[:4] for w in re.findall(r"[a-z]{4,}", (category or "").lower())} - {w[:4] for w in "offices other general service services contractors shops stores and except all with including products related conditioning".split()}  # "conditioning" would match "terms and conditions"
    return any(f" {w} " in low for w in set(_flat(name).split()) & TRADE) or any(f" {w}" in low for w in said)


REFUSED = (401, 403, 429, 999)


def _home(http, url: str) -> tuple[str, int]:
    """(the address that answers, status). Some sites answer only with www, or only without a certificate."""
    host, first = urlparse(url).netloc.lower(), 0
    other = host[4:] if host.startswith("www.") else "www." + host
    for u in (f"https://{host}/", f"https://{other}/", f"http://{host}/"):
        status = http.get(u, timeout=10)[0]
        if status == 200 or status in REFUSED:
            return u, status
        first = first or status
    return f"https://{host}/", first


def turned_away(http, listed: list, zip5: str | None) -> tuple[str, str] | None:
    """The map has this very name at this ZIP code, but the site does not let programs read it. A person still can."""
    for p in listed:
        if p.same and zip5 and p.zip == zip5:
            home, status = _home(http, p.url)
            if status in REFUSED:
                return home, f"is listed by Overture Maps under this name at its ZIP code {zip5}; the site turns programs away, so Levi has not read it"
    return None


def from_map(http, listed: list, name: str, city: str | None, state: str | None, zip5: str | None, category: str | None = None, phone: str | None = None) -> tuple[str, str] | None:
    """The same proof as for a guess. One thing more counts: the map has this very name at this ZIP code, and the site names the company."""
    for p in listed:
        at = urlparse(p.url)
        home, status = _home(http, p.url)
        if status != 200:
            continue
        html, core = http.get(home, timeout=10)[1], "".join(_core(_words(name)))
        # "Digitrace Machine Works" is on the map as "Digitrace Limited": the address carries the name, and the page is about the same trade
        near = p.zip == zip5 and len(core) >= 6 and core in at.netloc.replace("-", "") and _same_trade(_flat(_visible(html)), name, category)
        if (to := http.landed(home)) and (domain_of(to) in SHARED_HOSTS or DIRECTORIES.search(domain_of(to))):
            continue
        for url in dict.fromkeys((home, home + p.url.split(at.netloc, 1)[1].lstrip("/"))):
            why = check(http, url, name, city, state, zip5, strict=not (p.same or near), phone=phone)
            if why:
                return home, why
        if (p.same or near) and zip5:
            if PARKED.search(html[:5000]):
                continue
            contact = pages(html, home, r"\b(contact|location|find us|office)", 2)
            if p.same and _same_trade(_flat(_visible(html)), name, category) and any(f" {zip5} " in _flat(_visible(h)) for h in (html, *(http.get(u, timeout=10)[1] for u in contact))):
                return home, f"shows the ZIP code {zip5}, and Overture Maps lists it under this name"
            if p.zip == zip5 and (_named(low := _flat(_visible(html)), name) or any(f" {b} " in low for _, b in people(name))):
                return home, f"names the company, and Overture Maps lists this site at its ZIP code {zip5}"
    return None


def afterlife(http, listed: list, name: str, state: str | None, zip5: str | None, category: str | None) -> dict | None:
    """What became of the address the map gives for this company: it opens another company's website, which is how many sales show, or it is
    up for sale or switched off, and the company may have closed."""
    for p in listed:
        if not zip5 or p.zip != zip5:
            continue
        home, status = _home(http, p.url)
        if status != 200:
            continue
        html, to = http.get(home, timeout=10)[1], http.landed(home)
        if PARKED.search(html[:5000]):
            if p.same:
                return {"gone": home}
        elif to and domain_of(to) not in SHARED_HOSTS and not DIRECTORIES.search(domain_of(to)):
            low, title = _flat(_visible(html)), re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
            own = [w.rstrip("s") for w in _words(name) if len(w) >= 5 and w not in TRADE | COMMON | FILLER]
            if any(w in (domain_of(to) + _flat(title[1] if title else "")).lower() for w in own) and _same_trade(low, name, category):  # it changed its own name a little: Millers Plumbing, MillerWorks
                return {"own": f"https://{urlparse(to).netloc}/", "why": f"is where {domain_of(home)} leads, which Overture Maps lists for this company at its ZIP code {zip5}"}
            if not _named(low, name) and (_same_trade(low, name, category) or p.same and state and re.search(rf" (?:{state.lower()}|{STATE.get(state, '-').lower()}) ", low)):
                return {"from": domain_of(home), "to": to, "title": " ".join(unescape(title[1]).split())[:120] if title else ""}
    return None


def _named(low: str, name: str) -> bool:
    said = _flat(" ".join(_words(name)))
    return bool(said.strip()) and said in low


def find(http, name: str, city: str | None, state: str | None, zip5: str | None = None, key: str | None = None, listed=(), category: str | None = None, phone: str | None = None) -> tuple[str, str] | None:
    """listed: places from the map. key: a SerpAPI key. With it, one paid Google search follows when nothing else was right. The same
    proof is asked of its results."""
    here = [p for p in listed if p.same and p.zip == zip5]  # a namesake elsewhere waits until the guesses have failed
    hit = from_map(http, here, name, city, state, zip5, category, phone)
    if hit:
        return hit
    tried = guesses(name, state)
    for url in tried:
        why = check(http, url, name, city, state, zip5, phone=phone)
        if why:
            return url, why
    hit = from_map(http, [p for p in listed if p not in here], name, city, state, zip5, category, phone)
    if hit:
        return hit
    if key:
        q = urlencode({"engine": "google", "q": f"{name.split('(')[0].strip()} {city or ''} {state or ''}", "num": 10, "api_key": key})
        found = (http.json(f"https://serpapi.com/search.json?{q}", cache_days=60) or {}).get("organic_results") or []
        for d in list(dict.fromkeys(domain_of(r.get("link")) for r in found))[:6]:
            if not d or d in SHARED_HOSTS or DIRECTORIES.search(d) or f"https://www.{d}/" in tried:
                continue
            why = check(http, f"https://{d}/", name, city, state, zip5, phone=phone)
            if why:
                return f"https://{d}/", why
    return turned_away(http, listed, zip5)


def _visible(html: str) -> str:
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    places = " ".join(re.findall(r'"(?:postalCode|addressLocality|addressRegion|name)"\s*:\s*"([^"]{2,80})"', html))  # how sites tell search engines
    return " ".join([unescape(title[1]) if title else "", html_to_text(html, 400_000), places])


def run(levi, rows: list, search: bool = False) -> dict:
    """search=True also spends one SerpAPI search on each company that no guess found."""
    rows = [r for r in rows if not r["website"] and (r["city"] or r["state"])]
    mapped = places.prepare(levi, rows)

    def phone(r):
        return (json.loads(r["profile"] or "{}").get("plan") or {}).get("phone")

    def key(r):  # someone looked for without the map is worth looking for again with it
        return levi.db.key("no website found", 3, r["name"], r["city"], r["state"], search, *["map"] * ((r["state"] or "").upper() in mapped), *["phone"] * bool(phone(r)))
    rows = [r for r in rows if not levi.db.cache_get(key(r), 30)]
    missed, before = [], levi.http.reached()
    out = {"asked": len(rows), "found": [], "gone": []}

    def one(r):
        zip5 = (json.loads(r["profile"] or "{}").get("directory") or {}).get("zip")
        st = (r["state"] or "").upper()
        listed = places.lookup(levi.s.home, r["name"], r["city"], st, zip5) if st in mapped else ()
        hit = find(levi.http, r["name"], r["city"], r["state"], zip5, levi.s.serpapi_key if search else None, listed, r["category"], phone(r))
        after = None if hit else afterlife(levi.http, listed, r["name"], st, zip5, r["category"])
        return (r, (after["own"], after["why"]), None) if after and "own" in after else (r, hit, after)
    with ThreadPoolExecutor(16) as pool:  # different sites, so nobody is asked faster than once a second
        jobs = [pool.submit(one, r) for r in rows]
        try:
            for n, j in enumerate(jobs, 1):
                r, hit, after = j.result()
                if hit:
                    levi.db.upsert_company({"name": r["name"], "website": hit[0], "profile": {"site_proof": hit[1]}})
                    out["found"].append({"id": r["id"], "name": r["name"], "url": hit[0], "why": hit[1]})
                else:
                    missed.append(r)
                    if after:
                        levi.db.upsert_company({"name": r["name"], "profile": {"old_site": after}})
                        out["gone"] += [{"id": r["id"], "name": r["name"], "url": after["gone"]}] if "gone" in after else []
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
