"""Read a company's own website for the facts that decide who to call first. No AI: fixed patterns, a handful of pages per site,
and every fact keeps the words it came from and the page they are on. What a site says about its owner is a claim, so none of
this changes a score. It orders the call list, with the points shown."""
from __future__ import annotations

import csv
import io
import json
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from html import unescape

from . import collectors as C
from . import plans, sites
from .db import SHARED_HOSTS, core_name, domain_of
from .http import Cancelled

NUMBERS = re.compile(r"(?<![\d-])(?:1[ .-])?\(?[2-9]\d\d\)?[ .-]{1,2}\d{3}[ .-]\d{4}(?![\d-])")
FREE = {"800", "833", "844", "855", "866", "877", "888"}
NUMBER = {w: n for n, w in enumerate("two three four five six seven eight nine ten eleven twelve".split(), 2)}
COUNT = r"(\d{1,3}|" + "|".join(NUMBER) + r")"
CAPS = r"((?:[A-Z][\w&'’.-]*|of|and|the|&)(?: (?:[A-Z][\w&'’.-]*|of|and|&)){0,5})"
FAMILY = re.compile(r"(?<!from a )(?<!from a small )(?<!from a local )\b(?:family and )?(?:family|locally|owner|privately|independently|employee)(?:[- ](?:owned|run|operated)\b)(?:\s*(?:and|&|/|,)\s*(?:locally |family[- ])?(?:owned|operated|run)\b)?(?! (?:businesses|companies|restaurants|stores|farms|shops))", re.I)
GENERATION = re.compile(r"(?<!he is a )(?<!she is a )\b(second|third|fourth|fifth|sixth|2nd|3rd|4th|5th|6th)[- ]generation\b", re.I)
FOUNDED = re.compile(r"\b(?:founded|established|est\.?|incorporated|(?<!Jr\. )(?<!Sr\. )started(?! (?:roofing|plumbing|working|welding|out|his|her|their|as|with|at|in the)\b)|opened(?: its| our)? doors|in business|began|formed)(?: \w+){0,6}? (?:in |since |back in )?((?:18|19|20)\d\d)\b(?!['’]?s\b)", re.I)
SINCE = re.compile(r"\bsince ((?:18|19|20)\d\d)\b(?!['’]?s\b)", re.I)
YEARS = re.compile(r"\b(\d{2,3})\+? years (?:in business|of service|serving|in the (?:business|industry))\b", re.I)
NOT_AGE = re.compile(r"\b(?:members?|licensed|accredited|certified|dealers?|partners?|customers?|clients?|reviews?|rated|copyright|cdc|act of)\b", re.I)
GROUP = re.compile(r"\b(?:is |are |now |a |the |proud(?:ly)? )*(?:(?i:division|subsidiary) of (?:the )?" + CAPS + r"|(?i:part|member) of (?:the )?" + CAPS + r" (?i:family of (?:companies|brands)|family|portfolio|group of companies)\b"
                   r"|(?i:acquired by|backed by|portfolio company of|joined forces with|partnered with|in partnership with) " + CAPS + r")")
OWNER_LINE = re.compile(r"(?:^|[|•·–—-]\s*)[Aa]n? ((?:[A-Z][\w&'’.-]* ){1,5}(?:Group|Partners|Holdings|Brands|Capital|Industries)) [Cc]ompany\b")
GOVERNMENT = re.compile(r"\bDivision of (?:Insurance|Labor|Water|Consumer|Professional|Corporations|Occupational|Real Estate|Securities|Workers)\b", re.I)
MONEY = re.compile(r"\b(?:Capital|Partners|Equity|Holdings|Investments?|Growth)\b")
PLACES = re.compile(rf"\b{COUNT} (?:convenient |full[- ]service |area |retail |branch |office |service |local |different )*(?:locations|offices|branches|clinics|stores|showrooms|facilities)\b(?! (?:served|serviced|nationwide|worldwide|we serve))", re.I)
TEAM = re.compile(r"\b(?:team|staff|crew|workforce) of (?:over |more than |nearly |about |approximately )?(\d{2,4})\b|(?<![\d–-])(?:over |more than )?(\d{2,4})\+? (?:full[- ]time )?(?:employees|team members|technicians|staff members)\b", re.I)
HIRING = re.compile(r"\b(?:now hiring|we(?:'|’)?re hiring|we are hiring|currently hiring|open positions|current openings|job openings|always looking for (?!(?:new |more |better )?(?:ways|opportunities|deals)\b)|join our (?:growing )?team|apply (?:now|today|online))\b", re.I)
PLANS = re.compile(r"\b(?:(?:preventive |preventative |planned )?maintenance (?:plan|agreement|contract|program|membership)s?|service (?:agreement|contract|plan)s?|membership (?:plan|program)s?)\b", re.I)
PERKS = re.compile(r"\b(?:YMCA|gym|dental|health|medical|401|insurance)\b", re.I)  # what staff get, not what customers buy
AWARD = re.compile(r"\b(?:Inc\.? ?5000|Fast 500|Best Places to Work)\b")
# The state's licence notice has an address and a phone number of its own, and they are not the company's
OFFICE = re.compile(r"regulated by|department of licens|licens\w* (?:and|&) regulation|state (?:licen[sc]e )?board|board of plumbing|tdlr|tsbpe|cslb|\bcomplaints?\b", re.I)
BOX = re.compile(r"\bp\.? ?o\.? box", re.I)
AREAS = re.compile(r"service areas?|areas we serve|we (?:also )?serve|surrounding (?:areas|communities)", re.I)
THEN = re.compile(r"\b(?:(?:by|in|since) (?:19|20)\d\d|decade['’]?s? end)\b(?!.*\b(?:has grown|have grown|now|today|currently)\b)", re.I)  # a headcount from long ago
OTHERS = re.compile(r"\b(?:we|i) have (?:taken|used|been (?:going|taking|using|a (?:client|customer)|clients|customers))\b|\b(?:lectured|taught|practiced with|himself|herself|testimonials?|rating|voted|given back|donated)\b|\b(?:NATE|Lennox|Trane|Carrier|Goodman|Rheem|Daikin|YMCA)\b|\b(?:married|resident|graduated|lived)\b|been working|\b(?:institute|association|technician excellence|award)\b|began working|started working|\b(?:his|her|their) (?:\w+ )?career\b", re.I)
FIRST = re.compile(r"(?<![&.])(?<!& )\bI(?:['’](?:ve|m))?\b(?! ?[&.])")  # a review or a personal story
ADDRESS = re.compile(r"\b([A-Z]{2})[ ,]+(\d{5})(?:-\d{4})?\b")
PAGES = ((r"\b(about|our story|history|who we are|company)\b", 2), (r"\b(locations?|contact|offices)\b", 2), (r"\b(careers?|jobs|employment|join (?:our|the) team|hiring)\b", 1))

# kind -> (points on the call list, or a function of the value; what the person reads)
POINTS = {"family": lambda v: 3 if re.search("family|owner", v) else 1, "generation": 1, "since": lambda v: 2 if time.gmtime().tm_year - v >= 25 else 1 if time.gmtime().tm_year - v >= 10 else 0,
          "locations": 2, "team": lambda v: 1 if v >= 20 else 0, "hiring": 1, "plans": 1, "award": 1, "group": -6}


def _parts(html: str) -> list[str]:
    """The page's text in pieces no longer than what stands together on screen, so that a quote is a real one."""
    html = re.sub(r"(?is)<(script|style|noscript|svg|head|form|select)\b.*?</\1>", " ", html)
    html = re.sub(r"(?is)</?(?:p|div|li|ul|td|tr|h[1-6]|section|footer|header|nav|br|article|blockquote|figure|a|button)\b[^>]*>", "\n", html)
    text = unescape(re.sub(r"(?s)<[^>]+>", " ", html))
    return [p for p in (" ".join(x.split()) for line in text.split("\n") for x in re.split(r"(?<=[a-z\d)][.!?])\s+(?=[A-Z])", line)) if len(p) > 3]


def _own(name: str) -> set:
    """Its own name, however the apostrophe is written: Stans, Stan's."""
    return core_name(re.sub(r"['’]", "", name))


def _quote(part: str, m: re.Match) -> str:
    if len(part) <= 160:
        return part
    a, b = max(0, m.start() - 60), min(len(part), m.end() + 60)
    a = 0 if a == 0 else part.find(" ", a) + 1
    b = len(part) if b == len(part) else part.rfind(" ", 0, b)
    return ("…" if a else "") + part[a:b] + ("…" if b < len(part) else "")


def facts(pages: list[tuple[str, str]], company: str = "") -> list[dict]:
    """[(address, html)] -> one fact of each kind, the clearest one, with its words and page."""
    year, found, years = time.gmtime().tm_year, {}, []

    def keep(kind, text, value, part, m, url, rank=0):
        old = found.get(kind)
        if not old or rank > old["rank"]:
            found[kind] = {"kind": kind, "text": text, "value": value, "quote": _quote(part, m), "url": url, "rank": rank}
    zips: dict = {}
    for url, html in pages:
        parts, seen = _parts(html), Counter()
        for i, p in enumerate(parts):
            seen[p] += 1
            if seen[p] > 1:
                continue  # menus and footers repeat
            if (m := FAMILY.search(p)) and not (FIRST.search(p) and re.search(r"\b(?:this|they|them)\b", p)):  # a review
                employee = m[0].lower().startswith("employee")
                keep("family", "Employee-owned" if employee else "Says it is " + re.sub(r"\s+", " ", m[0].lower()).replace("owned and operated", "owned"), m[0].lower(), p, m, url, "family" in m[0].lower())
            if (m := GENERATION.search(p)) and not FIRST.search(p):
                keep("generation", m[1].capitalize() + " generation", m[1].lower(), p, m, url)
            for pat, rank in ((FOUNDED, 2), (SINCE, 1)):
                for m in pat.finditer(p):
                    if 1850 <= int(m[1]) < year and not (FIRST.search(p) and not re.search(r"\b(?:company|business)\b", p, re.I)) and not NOT_AGE.search(p[max(0, m.start() - 30):m.end()]) and " years" not in m[0] and not OTHERS.search(p[max(0, m.start() - 110):m.end() + 90]):
                        years.append((rank, int(m[1]), p, m, url))
            if (m := YEARS.search(p)) and 10 <= int(m[1]) <= 170:
                years.append((0, year - int(m[1]), p, m, url))
            if m := GROUP.search(p):
                name = next(g for g in m.groups() if g).strip(" .,")
                own = re.sub(r"[^a-z0-9]", "", name.lower()) in re.sub(r"[^a-z0-9]", "", domain_of(url) or "")  # its trading name
                if not own and (m[1] or m[2] or MONEY.search(name) or "acquired by" in m[0].lower()) and len(name) > 3 and not FIRST.search(p) and not GOVERNMENT.search(p) and not re.search(r"\b(?:List|Network|Association|Alliance|Program|Chamber|Dealers?)\b", name) and not (company and _own(company) & _own(name)) and not re.search(r"\b(?:not|never|isn.t)\b", p[:m.start()][-30:], re.I) and "dealers" not in p[m.end():m.end() + 15]:
                    keep("group", "May belong to " + name, name, p, m, url)
            if m := OWNER_LINE.search(p):
                if not (company and _own(company) & _own(m[1])) and re.sub(r"[^a-z0-9]", "", m[1].lower()) not in re.sub(r"[^a-z0-9]", "", domain_of(url) or ""):
                    keep("group", "May belong to " + m[1], m[1], p, m, url, 1)
            if (m := PLACES.search(p)) and not FIRST.search(p) and not AREAS.search(" ".join(parts[max(0, i - 2):i + 1])):
                n = NUMBER.get(m[1].lower()) or int(m[1]) if not m[1].isdigit() else int(m[1])
                if 2 <= n <= 300:
                    keep("locations", f"{n} locations", n, p, m, url, 1)
            if (m := TEAM.search(p)) and 10 <= int(m[1] or m[2]) <= 5000 and int(m[1] or m[2]) not in range(1950, year + 1) and not THEN.search(p[max(0, m.start() - 110):m.start()]):
                keep("team", f"About {m[1] or m[2]} people", int(m[1] or m[2]), p, m, url)
            if m := HIRING.search(p):
                keep("hiring", "Hiring", True, p, m, url, bool(re.search(PAGES[2][0], url.replace("-", " "), re.I)))
            if (m := PLANS.search(p)) and not PERKS.search(p):
                keep("plans", "Sells service plans", True, p, m, url)
            if m := AWARD.search(p):
                keep("award", m[0], m[0], p, m, url)
            for m in ADDRESS.finditer(p):
                if m[1] in sites.STATE and not OFFICE.search(" ".join(parts[max(0, i - 2):i + 1])) and not BOX.search(" ".join(parts[max(0, i - 1):i + 1])):
                    zips.setdefault(m[2], (p, m, url))
    if years:
        best = max(r for r, *_ in years)
        n = Counter(y for r, y, *_ in years if r == best)
        want = sorted(n, key=lambda y: (-n[y], y))[0]
        _, y, p, m, url = next(x for x in years if x[0] == best and x[1] == want)
        keep("since", f"In business since {y}" if best else f"In business since about {y}", y, p, m, url)
    if len(zips) >= 2 and "locations" not in found:
        p, m, url = next(iter(zips.values()))
        keep("locations", f"Lists {len(zips)} addresses", len(zips), p, m, url)
    return [{k: v for k, v in f.items() if k != "rank"} for f in (found[k] for k in POINTS if k in found)]


def phone(html: str) -> str | None:
    """The number the business itself puts on its front page, most repeated first. Never the regulator's."""
    def digits(raw):
        d = re.sub(r"\D", "", unescape(raw).split(";")[0]).removeprefix("1")
        return d if len(d) == 10 and d[0] not in "01" else None
    parts = _parts(html)
    beside = {j for i, p in enumerate(parts) if OFFICE.search(p) for j in range(i, i + 4)}
    seen = [(i in beside, digits(n)) for i, p in enumerate(parts) for n in NUMBERS.findall(p)]
    office = {d for near, d in seen if near} - {d for near, d in seen if not near}  # its own number stands elsewhere too
    for found in (re.findall(r"""href=["']tel:([^"']{7,25})["']""", html, re.I), [n for p in parts for n in NUMBERS.findall(p)]):
        good = Counter(d for n in found if (d := digits(n)) and d not in office)
        if good:
            d = max(good, key=lambda x: (good[x], x[:3] not in FREE))
            return f"({d[:3]}) {d[3:6]}-{d[6:]}"
    return None


# what the websites of a trade say, where that is more than the words of the industry's official name
ALSO = (("air-conditioning", r"hvac|heating|cooling|refrigerat|air.?condition|ventilat|ductwork|boiler|chiller|plumb|mechanical (?:contract|system|service)|piping|pipe|drain|sewer|sprinkler"),
        ("machine shop", r"machin|cnc|milling|turning|grinding|tool|fabricat|stamping|weld|mill\b|lathe"), ("veterinar", r"veterinar|\bvets?\b|animal|\bpets?\b"),
        ("dentist", r"dent(?:al|ist|ure)|teeth|smile|orthodon|oral"), ("roofing", r"roof"), ("automotive", r"\bauto|\bcars?\b|vehicle|collision|\btires?\b|brake"),
        ("electrical", r"electric|lighting|wiring"), ("landscap", r"landscap|lawn|garden|irrigation|tree"))
PLAIN = set("contractors services service offices office other general shops stores and except all with including products related repair maintenance manufacturing merchant wholesalers "
            "establishments activities support facilities specialty trade work building equipment miscellaneous commercial industrial machinery".split())


def on_trade(text: str, industry: str | None) -> bool | None:
    """Does the website ever mention the trade the company is registered in? None when there is too little to tell."""
    low = (industry or "").lower()
    like = next((rx for k, rx in ALSO if k in low), None) or "|".join(rf"\b{w[:5]}" for w in re.findall(r"[a-z]{4,}", low) if w not in PLAIN)
    return bool(re.search(like, text, re.I)) if like and len(text) >= 400 else None


def look(profile: dict, site: dict | None) -> tuple[str, str] | None:
    """What a person should look at before calling, and where: a staff plan that stopped, or a website about something else."""
    plan = profile.get("plan")
    if said := plans.note(plan):
        return said, plan["url"]
    if site and site.get("off_trade"):
        return f"Its website never mentions the trade it is registered in ({site['off_trade']}). It may do other work, or this may be another company's website", site["home"]
    return None


def read(http, website: str, name: str = "", industry: str | None = None) -> dict:
    """The front page and up to five pages it links to."""
    d = domain_of(website)
    if not d or d in SHARED_HOSTS:
        return {"facts": [], "pages": [], "problem": "it has no website of its own"}
    hosts = [f"https://www.{d}/", f"https://{d}/"]
    for base in hosts if "//www." in website else hosts[::-1]:  # some answer under one of the two only
        status, home = http.get(base, timeout=15)
        if status in (200, 401, 403, 429, 999):
            break
    if status != 200 or len(home) < 500:
        return {"facts": [], "pages": [], "problem": "its website asks programs not to read it" if status in (401, 403, 999) else "its website did not answer"}
    got = [(base, home)]
    for like, most in PAGES:
        for url in sites.pages(home, base, like, most):
            if url.rstrip("/") not in {u.rstrip("/") for u, _ in got} and not re.search(r"/(blog|news|product|tag|category)/", url):
                status, html = http.get(url, timeout=15)
                if status == 200:
                    got.append((url, html))
    out = {"facts": facts(got, name), "pages": [u for u, _ in got], "phone": next((n for _, h in got if (n := phone(h))), None)}
    if on_trade(" ".join(sites._visible(h) for _, h in got), industry) is False:
        out["off_trade"], out["home"] = industry, base
    ats = next((a for a in (C.find_ats(h) for _, h in got) if a), None)
    if ats:
        roles = C.jobs(http, ats)[0].get("open_roles")
        if roles:
            out["facts"] = [f for f in out["facts"] if f["kind"] != "hiring"] + [
                {"kind": "hiring", "text": f"{roles} open jobs", "value": roles, "quote": f"{roles} jobs on its {ats[0].title()} board", "url": got[-1][0]}]
    return out


def points(site: dict) -> int:
    return sum(p(f["value"]) if callable(p := POINTS[f["kind"]]) else p for f in site.get("facts") or [])


def run(levi, rows: list, search: bool = False) -> dict:
    """Finds missing websites first, then reads every company that has one."""
    found = sites.run(levi, rows, search)
    rows = [levi.db.company(r["id"]) for r in rows]
    todo, out = [r for r in rows if r["website"]], {"asked": len(rows), "websites": len(found["found"]), "read": [], "quiet": [], "gone": found["gone"]}

    def one(r):
        registered = (json.loads(r["profile"] or "{}").get("directory") or {}) and r["category"]  # only the official industry, not a thesis in your words
        return r, read(levi.http, r["website"], r["name"], registered or None)
    with ThreadPoolExecutor(16) as pool:
        jobs = [pool.submit(one, r) for r in todo]
        try:
            for n, j in enumerate(jobs, 1):
                r, site = j.result()
                if site.get("problem"):
                    out["quiet"].append({"id": r["id"], "name": r["name"], "url": r["website"], "why": site["problem"]})
                    if (levi.db.latest_signals(r["id"]).get("_site") or {}).get("facts"):
                        continue  # what it said last time still stands
                levi.db.snap(r["id"], "_site", None, raw=site | {"ts": time.time()}, source="website")
                if not site.get("problem"):
                    out["read"].append({"id": r["id"], "name": r["name"], "points": points(site), "facts": [f["text"] for f in site["facts"]]})
                if n % 25 == 0:
                    levi.log(f"{n} of {len(todo)} websites read")
        except Cancelled:
            pool.shutdown(cancel_futures=True)
            raise
    out["read"].sort(key=lambda r: -r["points"])
    return out


def _filed(r: dict) -> dict:
    """The phone number from the company's staff plan filing, and for a company whose website Levi could not read, that filing as its one fact."""
    p, s = r["plan"], r["site"]
    if s:
        return s | {"phone": p.get("phone"), "phone_from": "filing"}
    return {"facts": [{"kind": "plan", "text": plans.words(p), "value": p["now"], "quote": None, "url": p["url"]}], "phone": p["phone"], "phone_from": "filing", "points": 0,
            "ts": None, "unread": True}


def call_list(levi, thesis: str | None = None, everything: list[dict] | None = None) -> list[dict]:
    """Who to call first: those whose website was read, then those with only a phone number in a staff plan filing, without those passed on, sold, owned, off limits, already in the CRM or already called with a result.
    Those to look at first, and then those that may have been sold, come last, so that a person looks before calling."""
    from . import owner, search
    rows = search.rows(levi) if everything is None else everything
    known_buyers = owner.buyers(levi.s.home)
    closed = lambda r: r["sold"] or r["owned"] or r["no_contact"] or r["in_crm"] or r["status"] not in ("new", "watching") or (r["result"] or {}).get("final")  # noqa: E731
    open_ = lambda r: not closed(r) and (not thesis or r["thesis"] == thesis)  # noqa: E731
    hit = [r for r in rows if r["site"] and r["website"] and open_(r)]
    def site(r):
        d = domain_of(r["website"])
        return d if d not in SHARED_HOSTS else None
    shut = {site(r) for r in rows if closed(r)} - {None}
    hit = [r for r in hit if site(r) not in shut]  # the same company under a second name
    digits = lambda t: re.sub(r"\D", "", t or "")[-10:]  # noqa: E731
    tel = lambda r: digits((r["site"] or {}).get("phone")) or digits((r["plan"] or {}).get("phone"))  # noqa: E731
    known = {tel(r) for r in hit} | {tel(r) for r in rows if closed(r)}
    for r in rows:
        if not r["site"] and open_(r) and r["plan"] and r["plan"].get("phone") and tel(r) not in known and not (site(r) and site(r) in shut):
            known.add(tel(r))
            hit.append(r)
    hit = [r for r in hit if not owner.is_buyer(r["name"], r["website"], known_buyers)]
    hit = [r if r["site"] and (r["site"]["phone"] or not (r["plan"] or {}).get("phone")) else r | {"site": _filed(r)} for r in hit]
    hit = sorted(hit, key=lambda r: (r["maybe_sold"], bool(r["look"]), bool(r["site"].get("unread")), -r["site"]["points"], -(r["fit"] if r["fit"] is not None else r["alpha"]), r["name"]))
    one: dict = {}
    for r in hit:
        one.setdefault(site(r) or r["id"], []).append(r)
    return [g[0] | {"also": [x["name"] for x in g[1:]]} for g in one.values()]


def to_text(r: dict) -> str:
    L = [f"{len(r['read'])} of {r['asked']} companies' websites read" + (f", {r['websites']} of them found just now" if r["websites"] else "") + "."]
    L += [f"{x['points']:>3}  {x['name']}: {', '.join(x['facts']) or 'nothing useful on its site'}" for x in r["read"]]
    if r["quiet"]:
        why = Counter(q["why"] for q in r["quiet"])
        L.append("Not read: " + "; ".join(f"{n} because {w}" for w, n in why.items()) + ".")
    return "\n".join(L)


def calls_text(rows: list[dict]) -> str:
    L = []
    for n, r in enumerate(rows, 1):
        L.append(f"{n}. {r['name']} ({', '.join(x for x in (r['city'], r['state']) if x) or 'place unknown'}) {r['site']['phone'] or ''}  {r['site']['points']} points, alpha {r['alpha']}")
        if r["maybe_sold"]:
            L.append(f"     POSSIBLY SOLD to {r['sale_buyer']}: look before you call. {r['sale_url'] or ''}")
        if r["look"]:
            L.append(f"     Look first: {r['look']}. {r['look_url']}")
        if r["result"]:
            L.append(f"     Called {time.strftime('%Y-%m-%d', time.gmtime(r['result']['ts']))}: {r['result']['label'].lower()}. {r['result']['note'] or ''}".rstrip())
        if r["also"]:
            L.append(f"     Same website: {', '.join(r['also'])}")
        if r["site"].get("unread"):
            L.append("     No website read: phone from its staff plan filing. Check who owns it before you call.")
        L += [f"     {f['text']}" + (f": \"{f['quote']}\"" if f["quote"] else "") + f" {f['url']}" for f in r["site"]["facts"]]
    return "\n".join(L) if L else "No website has been read yet. Run `levi read --thesis <name>` first."


def calls_csv(rows: list[dict]) -> str:
    from .report import _cell
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["place", "company", "city", "state", "phone", "website", "check first", "points", "alpha", "status", "revenue estimate, low", "revenue estimate, high",
                "estimate confidence", "what its website or filing says", "pages", "phone from", "result", "result note"])
    for n, r in enumerate(rows, 1):
        facts, s = r["site"]["facts"], r["site"]
        check = f"Possibly sold to {r['sale_buyer']}: {r['sale_url'] or ''}" if r["maybe_sold"] else r["look"] or r["warning"] or ("No website read: check who owns it" if s.get("unread") else "")
        w.writerow([_cell(x) for x in (n, r["name"], r["city"], r["state"], s["phone"], r["website"], check, s["points"], r["alpha"], r["status"], r["rev_low"], r["rev_high"],
                    r["rev_confidence"], "; ".join(f["text"] for f in facts), " ".join(dict.fromkeys(f["url"] for f in facts)), "staff plan filing" if s.get("phone_from") else "website" if s["phone"] else "", "", "")])
    return buf.getvalue()


def load(raw: str | None) -> dict | None:
    s = json.loads(raw) if raw else None
    return {"facts": s["facts"], "phone": s.get("phone"), "points": points(s), "ts": s.get("ts")} | ({"off_trade": s["off_trade"], "home": s["home"]} if s.get("off_trade") else {}) if s and not s.get("problem") else None
