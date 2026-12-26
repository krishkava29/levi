"""Has this company already been sold? Brands keep saying "family-owned" for years after a buyer took over, so Levi asks
the buyers instead.

  1. brand lists and press releases of known buyers (buyers.toml)    0 tokens, each page read at most monthly
  2. the company's own homepage: does it link to a buyer?             0 tokens
  3. one AI web search per company, believed only when the cited page really says it (optional)

Three answers: sold (with the page that shows it), possible (a person should look), none found. "None found" is never
"independent": a quiet sale leaves no trace, and a buyer missing from the list is not checked.
"""
from __future__ import annotations

import json
import re
import time
import tomllib
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlparse

from . import prompts as P
from . import reader, sites
from .db import LEGAL, SHARED_HOSTS, domain_of, slugify
from .fill import NEGATED, _plain, _public
from .http import html_to_text
from .llm import BudgetExceeded, LLMError
from .sites import COMMON, STATE

LIST_DAYS = 30
RETRY_DAYS = 60   # an AI search that found nothing is not paid for again before this
TRADE = set("heating cooling air conditioning ac hvac plumbing electric electrical drain drains sewer roofing home services "
            "service mechanical comfort restaurant coffee dental veterinary fitness".split())
GENERIC = TRADE | set("dentistry animal pet vet clinic hospital medical care specialty emergency".split())
REGION = set("new england york jersey mexico hampshire north south east west northern southern eastern western central mid rocky mountain mountains gulf "
             "pacific atlantic coast alabama alaska arizona arkansas california carolina colorado connecticut dakota delaware florida georgia hawaii idaho "
             "illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts michigan minnesota mississippi missouri montana nebraska nevada "
             "ohio oklahoma oregon pennsylvania rhode island tennessee texas utah vermont virginia washington wisconsin wyoming".split())
DEAL = (r"\b(?:acqui(?:red?s?|ring|sitions?)|purchased?|bought|sold to|joins?|joined|joining|partner(?:s|ed|ing|ship)?|welcomes?|"
        r"family of (?:brands|companies)|portfolio company|subsidiary|majority (?:stake|investment)|private equity)\b")
SALE = (r"\b(?:acquired|acquires|acquisition|purchased by|bought by|sold to|subsidiary of|portfolio company|majority (?:stake|investment)|"
        r"joins? forces with|joined|partner(?:s|ed|ship) with|part of (?:the )?[\w ]{0,40}(?:family|group|portfolio))\b")
SAYS_NO = re.compile(r"(?:not|never been|isn.t|aren.t|haven.t been)\b[^.!?]{0,40}\b(?:private[\s-]equity|sold to|acquired|bought)", re.I)


# ---------------------------------------------------------------- names
def words(text: str) -> list[str]:
    plain = re.sub(r"['’‘`]", "", unescape(text))
    plain = unicodedata.normalize("NFKD", plain).encode("ascii", "ignore").decode()
    return [w for w in slugify(plain).split("-") if w and w != "and"]


def phrase(name: str) -> str | None:
    """The words that must appear side by side for a text to name this company. One distinctive word is not enough
    when a trade word follows it: 'Sun Plumbing', not 'Sun'. None when nothing in the name is distinctive."""
    ws = [w for w in words(name) if w not in LEGAL]
    first = next((i for i, w in enumerate(ws) if w in TRADE), len(ws))
    keep = ws[:first] if first >= 2 else ws[:2]
    if set(keep) <= GENERIC | COMMON | REGION | {"network", "group", "systems", "solutions"}:  # 'National Heating' is many companies: only the whole name will do
        keep = ws if len(ws) > 2 else []
    if not keep or all(w in GENERIC for w in keep) or sum(map(len, keep)) < 5:
        return None
    return f" {' '.join(keep)} "


def named_in(ph: str | None, text: str) -> bool:
    return bool(ph) and ph in f" {' '.join(words(text))} "


# ---------------------------------------------------------------- 1. what buyers publish
def buyers(home: Path | None = None, log=lambda m: None) -> list[dict]:
    out = {}
    for p in (Path(__file__).with_name("buyers.toml"), home / "buyers.toml" if home else None):
        if not p or not p.exists():
            continue
        try:
            entries = tomllib.loads(p.read_text()).get("buyer", [])
        except ValueError as e:
            log(f"  ! {p} was ignored, it is not valid TOML: {e}")
            continue
        for b in entries:
            if b.get("name") and (b.get("brands") or b.get("press") or b.get("signs") or b.get("domain")):
                out[slugify(b["name"])] = b  # the user's entry replaces ours
    for b in out.values():
        b.setdefault("domain", domain_of((b.get("brands") or [""])[0]))
    return list(out.values())


FIRM = set("group partners holdings brands companies".split())


def is_buyer(name: str, website: str | None, known: list[dict]) -> bool:
    """The company is one of the known buyers itself: by its website, or 'Friendly Home Services Group' for the buyer Friendly Group."""
    d = domain_of(website)
    own = lambda n: {w for w in words(n) if w not in LEGAL | FIRM | {"home", "service", "services"}}  # noqa: E731
    mine, firm = own(name), bool(FIRM & set(words(name)))
    return any(d and d not in SHARED_HOSTS and d == b["domain"] or mine and mine == own(b["name"]) and (firm or words(name) == words(b["name"])) for b in known)


def parse(html: str, base: str) -> tuple[dict, list]:
    """({outside domain: page}, [(label, link or None)]) from a brand list or a press listing."""
    html = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", html)
    host, links, labels = domain_of(base), {}, []
    text = lambda t: " ".join(unescape(re.sub(r"<[^>]+>", " ", t)).split())  # noqa: E731
    alts = lambda t: re.findall(r"""\balt=(?:"([^"]+)"|'([^']+)')""", t)  # noqa: E731
    for href, inner in re.findall(r"""(?is)<a\b[^>]*?\bhref=["']([^"']+)["'][^>]*>(.*?)</a>""", html):
        try:
            url = urljoin(base, unescape(href)).split("#")[0]
            d = domain_of(url)
        except ValueError:
            continue
        if urlparse(url).scheme not in ("http", "https") or not d:
            continue
        if d != host and not d.endswith("." + host) and d not in SHARED_HOSTS:
            links.setdefault(d, url)
        slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
        for label in [text(inner), slug if d == host else "", *(a or b for a, b in alts(inner))]:
            if 3 <= len(label) <= 300:
                labels.append((label, url))
    for inner in re.findall(r"(?is)<h[1-6]\b[^>]*>(.*?)</h[1-6]>", html):
        labels.append((text(inner), None))
    labels += [(a or b, None) for a, b in alts(html)]
    return links, labels


MOST_ARTICLES = 30


def told_inside(http, buyer: dict, labels: list, page: str, quick: bool = False) -> list[tuple]:
    """'Acquires two machine shops': the headline keeps the names back, so read the announcement. Only its sentences about a deal count.
    quick: only those read before, and the others are counted in buyer["unread"]."""
    own, out = set(words(buyer["name"])) - {"group", "services", "service", "home", "partners"}, []
    urls = [u for t, u in labels if u and domain_of(u) == domain_of(page) and u != page and re.search(SALE + r"|\bacqui|\bwelcomes\b|\bpartners\b", t, re.I) and own & set(words(t))]
    for url in list(dict.fromkeys(urls))[:MOST_ARTICLES]:
        if quick and not http.cached(url, LIST_DAYS * 6):
            buyer["unread"] = buyer.get("unread", 0) + 1
            continue
        status, html = http.get(url, cache_days=LIST_DAYS * 6, timeout=20)
        for said in re.split(r"(?<=[.!?])\s+(?=[A-Z\"“])|\n+", html_to_text(html, 60_000)) if status == 200 else ():
            if 20 <= len(said) <= 600 and re.search(SALE, said, re.I):
                out.append((" ".join(said.split()), url))
    return out


def read_lists(levi, quick: bool = False) -> list[dict]:
    """Every buyer with what its pages say. 'silent' names the pages that did not answer or listed nothing."""
    out = buyers(levi.s.home, levi.log)

    def one(b):
        b["links"], b["labels"], b["silent"] = {}, [], []
        for url in (*(b.get("brands") or []), *(b.get("press") or [])):
            status, page = levi.http.get(url, cache_days=LIST_DAYS, timeout=20)
            links, labels = parse(page, url) if status == 200 else ({}, [])
            skip = set(b.get("ignore") or [])  # suppliers and tools
            links, labels = {d: u for d, u in links.items() if d not in skip}, [(t, u) for t, u in labels if not u or domain_of(u) not in skip]
            if not labels:
                b["silent"].append(url)
            if url in (b.get("press") or []):
                labels += told_inside(levi.http, b, labels, url, quick)
            if url in (b.get("brands") or []):  # press listings link to anyone; only a brand list says "ours"
                b["links"] |= {d: url for d in links if d not in b["links"]}
            b["labels"] += [(label, link, url) for label, link in labels]
        return b
    with ThreadPoolExecutor(max_workers=8) as ex:
        return list(ex.map(one, out))


def _evidence(kind: str, buyer: dict, url: str, says: str, sure: bool) -> dict:
    return {"kind": kind, "buyer": buyer["name"], "backing": buyer.get("backing"), "url": url, "says": says[:300] + (f" ({buyer['note']})" if buyer.get("note") else ""), "sure": sure}


def match(row, buyer: dict) -> tuple | None:
    """(evidence, page to open for proof or None). Costs nothing: the lists are already in memory."""
    d, ph = domain_of(row["website"]), phrase(row["name"])
    if d and (d == buyer["domain"] or d in SHARED_HOSTS):
        d = None
    if named_in(ph, buyer["name"]):
        return None  # the buyer itself
    if d and d in buyer["links"]:
        return _evidence("brand list", buyer, buyer["links"][d], f"{buyer['name']} links to {d} on its own list of brands", True), None
    hits = [(label, link, page) for label, link, page in buyer["labels"] if named_in(ph, label) and not other_name(ph, label)]
    if not hits:
        site = None if d else spelled(row["name"], ph, buyer["links"])
        return (_evidence("name only", buyer, buyer["links"][site], f"{buyer['name']} lists {site}, which spells this name", False), f"https://{site}/") if site else None
    label, link, page = next((h for h in hits if h[1]), hits[0])
    first = re.search(rf"\b{re.escape(ph.split()[0])}", label, re.I) if len(label) > 160 else None
    if first:  # a long sentence from an announcement: the part around the name
        start = label.rfind(" ", 0, max(0, first.start() - 70)) + 1
        label = "… " * bool(start) + label[start:first.end() + 90].rsplit(" ", 1)[0] + " …"
    return _evidence("name only", buyer, link or page, f"{buyer['name']} mentions the name: \"{label}\"", False), link


LEAD = set("the a visit about meet welcome to learn more view explore see our with at logo website brand brands partner partners company".split())


def other_name(ph: str, label: str) -> bool:
    """'Certified Climate Control' is not Climate Control, and 'Fort Myers, Cape Coral and Naples' is a list of towns."""
    ws, own = words(label), ph.split()
    at = next(i for i in range(len(ws)) if ws[i:i + len(own)] == own)
    if at and len(ws) <= 6 and not re.search(SALE, label, re.I) and not set(ws[:at]) <= LEAD:
        return True
    name = r"[\s'’-]+".join(map(re.escape, own))
    said = re.search(name, label, re.I)
    if said and said[0].islower() and not label.islower():
        return True  # 'A national leader in home services' does not name a company called Leader
    return bool(re.search(rf"(?:,|·|\band)\s+{name}\s*(?:,|\band\b|$)", label, re.I)) and not set(ws) & TRADE and not re.search(SALE, label, re.I)


def spelled(name: str, ph: str | None, links) -> str | None:
    """infinitycontractors.com on a brand list, for a company whose own website Levi does not know."""
    ws = [w for w in words(name) if w not in LEGAL]
    full, least = "".join(ws), (ph or "").split()
    for d in links if len(least) > 1 else ():
        label = d.split(".")[0].replace("-", "")
        rest = next((ws[i:] for i in range(len(ws) + 1) if "".join(ws[:i]) == label), [])
        if len(label) >= 9 and full.startswith(label) and not set(rest) & (TRADE | {"glass", "body"}) and label.startswith("".join(least[:2])):
            return d
    return None


def around(name: str, text: str, span: int = 400) -> str:
    """The text close to where the company is named. The rest of a press page is often about other deals."""
    ws = (phrase(name) or "").split()
    if not ws:
        return ""
    like = r"(?:\W+|\W+and\W+)".join("['’‘`]?".join(map(re.escape, w)) for w in ws)
    return " … ".join(text[max(0, m.start() - span // 2):m.end() + span] for m in list(re.finditer(rf"\b{like}\b", text, re.I))[:20])


def same_town(row, near: str, home: str = "") -> str | None:
    """Its town is named next to it, or the town given there ('of League City, Texas') is one its own homepage names."""
    if row["city"] and re.search(rf"\b{re.escape(row['city'])}\b", near, re.I):
        return row["city"]
    st = row["state"] or ""
    if st in STATE and home:
        text = html_to_text(home, 400_000)
        for m in re.finditer(rf"\b(?:of|in|serving|from) ((?:[A-Z][a-z]+ ){{0,2}}[A-Z][a-z]+),? (?:{st}|{STATE[st]})\b", near):
            if re.search(rf"\b{re.escape(m[1])}\b", text):
                return m[1]
    return None


def elsewhere(row, text: str) -> bool:
    """The page names other states and never this company's own: it is about a namesake."""
    st = row["state"] or ""
    if st not in STATE:
        return False
    def says(code):
        return re.search(rf"\b{STATE[code]}\b", text, re.I) or re.search(rf", {code}\b", text)
    return not says(st) and any(says(c) for c in STATE if c != st)


def confirm(http, row, buyer: dict, ev: dict, link: str | None, home: str = "") -> dict | None:
    """A shared name is not proof. The linked page must also carry the company's website, or its town and a deal.
    None when the page is about a company of that name in another state."""
    if not link:
        return ev
    status, page = http.get(link, cache_days=LIST_DAYS * 6)
    if status != 200:
        return ev
    d, text = domain_of(row["website"]), html_to_text(page, 400_000)
    by_site = bool(d) and d not in SHARED_HOSTS and re.search(rf"(?<![\w.-])(?:www\.)?{re.escape(d)}(?![\w-])", page, re.I)
    near = around(row["name"], text)
    by_town = same_town(row, near, home)
    theirs = domain_of(link)
    if d and not by_site and d not in SHARED_HOSTS and theirs not in (d, buyer["domain"]) and theirs in buyer["links"] and not (row["city"] and re.search(rf"\b{re.escape(row['city'])}\b", text, re.I)):
        return None  # the buyer's company has another website, and that one never names this town
    if named_in(phrase(row["name"]), text) and named_in(f" {' '.join(words(buyer['name']))} ", text) and re.search(DEAL, text, re.I) and (by_site or by_town):
        return ev | {"kind": "announcement", "sure": True, "says": ev["says"].replace("mentions the name", "announced or lists it")
                     + (f"; the page gives its website {d}" if by_site else f"; the page places it in {by_town}")}
    return None if elsewhere(row, near) else ev


# ---------------------------------------------------------------- 2. the company's own homepage
def homepage(http, d: str) -> str:
    for base in (f"https://{d}/", f"https://www.{d}/"):  # some answer under one of the two only
        status, page = http.get(base)
        if status == 200 and page:
            return page
        if status in (401, 403, 429, 999):
            break
    return ""


PARENT = re.compile(r"(?:our parent company,?|(?:collectively|is|are) owned (?:and operated )?by|proud to be (?:a )?part of|"
                    r"\b[Pp]art of (?=(?:the )?(?:[A-Z][\w&.'’-]* ){1,6}(?:family|network|group|portfolio) of (?:companies|brands|businesses)))(?: )?(?:the )?((?:[A-Z][\w&.'’-]*,? ?){1,6})")
RUNS = re.compile(r"((?:[A-Z][\w&.'’-]*|of|and|&)(?:,? (?:[A-Z][\w&.'’-]*|of|and|&)){0,7}),? \((?:[^()]{0,60}[ ,“\"])?[“\"']?(?:we|us|our)\b(?= ?(?:[,)“”\"'’]|and\b|or\b))[^()]{0,80}\)")
HEADING = re.compile(r"^.*\b(?:Policy|Conditions|Terms|Introduction|Notice|Overview|Statement|Use)\b(?: and\b)?|^(?:and|of) ")
NOT_AN_OWNER = re.compile(r"hubspot|google|facebook|meta|cloudflare|strategic america|website|chamber|association|communit|dealer|league|\blist\b|^(?:(?:our|the|you|and|this|a) )*(?:our|you|company|corporation|corp|states|user|client|customer)$|^\W*$", re.I)


def small_print(http, row, d: str, page: str, lists: list[dict]) -> list[dict]:
    """Whoever runs a website has to say so in its privacy policy, and jobs are posted under the real employer. Known groups count as
    proof; an unknown name that is not the company's own is for a person to look at."""
    home = f"https://{d}/"
    more = sites.pages(page, home, r"\b(privacy|terms|legal)\b", 2) + sites.pages(page, home, r"\b(careers?|jobs|employment)\b", 1)
    unknown = []
    head = re.sub(r"[^a-z0-9]", "", page[:re.search(r"<body\b|$", page[:200_000], re.I).start()][:3000].lower()) if "<body" in page.lower() else ""  # its title: the name it trades under
    for url in dict.fromkeys([home, *more]):
        html = page if url == home else http.get(url)[1]
        if not html:
            continue
        text, (links, _) = " ".join(html_to_text(html, 400_000).split()), parse(html, url)
        flat = lambda t: t.replace('"', "“").replace("”", "“").lower()  # noqa: E731
        for b in lists:
            if named_in(f" {' '.join(words(b['name']))} ", row["name"]):
                continue  # the buyer itself
            sign = next((s for s in b.get("signs") or [] if (s in html if re.fullmatch(r"[\w-]+(?:\.[\w-]+)+", s) else flat(s) in flat(text))), None)
            if sign:
                at = flat(text).find(flat(sign))
                said = f"says: \"{text[max(0, at - 60):at + len(sign) + 60].strip()}\"" if at >= 0 else f"uses {sign}"
                return [_evidence("own website", b, url, f"its own website {said}", True)]
            if url != home and b["domain"] and b["domain"] != d and any(x == b["domain"] or x.endswith("." + b["domain"]) for x in links):
                return [_evidence("own website", b, url, f"its own website sends people to {b['name']} ({b['domain']})", True)]
        if url in more or PARENT.search(text):
            for m in [*PARENT.finditer(text), *(RUNS.finditer(text) if url in more else ())]:
                name = HEADING.sub("", m[1]).strip(" ,.")
                mine = re.sub(r"[^a-z0-9]", "", (row["name"] + d).lower())
                ws = [w for w in words(name) if w not in LEGAL and w not in TRADE | COMMON and len(w) > 2 and w not in ("and", "of", "corp", "company", "corporation", "united", "states")]
                if ws and not NOT_AN_OWNER.search(name) and not re.search(r"dealers|communit|\barea\b|\bteam\b", text[m.end():m.end() + 20]) and not any(w in mine for w in ws) and "".join(words(name)) not in head:
                    unknown.append(_evidence("own words", {"name": name}, url, f"its own website says: \"{text[max(0, m.start() - 60):m.end() + 20].strip()}\"", False))
    return unknown[:1]


def moved(http, row, lists: list[dict]) -> list[dict]:
    """The company's web address now opens another company's website."""
    d, was = domain_of(row["website"]), json.loads(row["profile"] or "{}").get("old_site") or {}
    if d and d not in SHARED_HOSTS:
        page, to = homepage(http, d), http.landed(f"https://{d}/") or http.landed(f"https://www.{d}/")
        if not to or named_in(phrase(row["name"]), html_to_text(page, 400_000)):
            return []
        was = {"from": d, "to": to}
    if not was.get("to") or domain_of(was["to"]) in SHARED_HOSTS:
        return []
    new = domain_of(was["to"])
    known = next((b for b in lists if new == b["domain"] or new in b["links"]), None)
    if known and named_in(f" {' '.join(words(known['name']))} ", row["name"]):
        return []
    label, mine = re.sub(r"[^a-z0-9]", "", new.rsplit(".", 1)[0]), "".join(w for w in words(row["name"]) if w not in LEGAL)
    if not known and len(mine) > 2 and mine not in TRADE | COMMON and (label.startswith(mine) or label.endswith(mine)):
        return []  # its own second address: ppx.ltd opens texasplumbersbyppx.com
    return [_evidence("own website", known or {"name": new}, was["to"], f"its web address {was['from']} now opens {new}" + (f" (\"{was['title']}\")" if was.get("title") else ""), bool(known))]


def own_site(http, row, lists: list[dict]) -> tuple[list[dict], str | None]:
    """(evidence, its own claim to be independent). The claim is shown, never believed."""
    d = domain_of(row["website"])
    if not d or d in SHARED_HOSTS:
        return [], None
    page = homepage(http, d)
    if not page:
        return [], None
    links, _ = parse(page, f"https://{d}/")
    found = [_evidence("own website", b, f"https://{d}/", f"its own homepage links to {b['name']} ({b['domain']})", True)
             for b in lists if b["domain"] and b["domain"] != d and any(x == b["domain"] or x.endswith("." + b["domain"]) for x in links)]
    text = html_to_text(page, 400_000)
    claim = SAYS_NO.search(text)
    host = next((b for b in lists if b["domain"] == d and not named_in(f" {' '.join(words(b['name']))} ", row["name"])), None)
    if host:
        found = [_evidence("own website", host, row["website"], f"its website is a page of {host['name']} ({d})", True)]
    small = [] if found else small_print(http, row, d, page, lists)
    found = found or [e for e in small if e["sure"]]
    if not found and (f := next((f for f in reader.facts([(f"https://{d}/", page)], row["name"]) if f["kind"] == "group"), None)):
        known = next((b for b in lists if named_in(f" {' '.join(words(b['name']))} ", f["value"])), {"name": f["value"]})
        found = [_evidence("own words", known, f["url"], f"its own homepage says: \"{f['quote']}\"", "backing" in known or "domain" in known)]
    found = found or small
    return found, " ".join(text[max(0, claim.start() - 60):claim.end() + 60].split()) if claim else None


# ---------------------------------------------------------------- 3. one AI search, checked
SCHEMA = {"type": "object", "properties": {"sales": {"type": "array", "items": {"type": "object", "properties": {
    "buyer": {"type": "string"}, "url": {"type": "string"}, "quote": {"type": "string"}, "date": P.N("string")}}}}}


def ai_search(levi, row) -> list[dict]:
    where = ", ".join(x for x in (row["city"], row["state"]) if x)
    out = levi.llm.ask(
        f"Has {row['name']} ({row['website'] or 'website unknown'}; {row['category'] or 'business'}; {where or 'location unknown'}) been "
        "sold to, or taken a majority or minority investment from, a private equity firm, a company owned by one, or a larger "
        "company? Search the web: press releases, buyers' brand and portfolio pages, local business news. Beware of other "
        "companies with a similar name, and of deals where this company was the buyer.\n"
        "For each deal give the buyer, the page URL, a quote copied word for word from that page (5 to 40 words) that names both the "
        "company and the buyer, and the date (YYYY-MM). A program will open the page and look for the quote. "
        "Its own 'family-owned' claim proves nothing either way. An empty list is a good answer.",
        SCHEMA, purpose="owner", tier="deep", web=True, system=P.SYSTEM, cache_days=0)
    found = []
    sales = out.get("sales") if isinstance(out, dict) else None
    for s in sales if isinstance(sales, list) else []:
        if not isinstance(s, dict) or not str(s.get("buyer") or "").strip():
            continue
        found.append(_found(levi.http, row, s))
    return found


def _found(http, row, s: dict) -> dict:
    why, url = check_quote(http, row, s), str(s.get("url") or "")
    return _evidence("page found by search", {"name": str(s["buyer"])[:120]}, url if _public(url) else "",
                     f"\"{' '.join(str(s.get('quote') or '').split())}\"", not why) | {"date": s.get("date"), "why": why}


def check_quote(http, row, s: dict) -> str:
    """'' when the cited page shows the sale, else why it does not count."""
    quote, url = str(s.get("quote") or ""), str(s.get("url") or "")
    ph, by = phrase(row["name"]), [w for w in words(str(s["buyer"])) if w not in LEGAL]
    if not _public(url):
        return "no public web address"
    if not 4 <= len(_plain(quote).split()) or len(quote) > 600:
        return "no usable quote"
    if not named_in(ph, quote):
        return "the quote does not name the company"
    if not by or not named_in(f" {' '.join(by[:2])} ", quote):
        return "the quote does not name the buyer"
    if not re.search(SALE, quote, re.I) or NEGATED.search(quote):
        return "the quote does not state a sale"
    if re.search(rf"^{ph.strip()}\b.{{0,60}}\b(?:acquires|acquired|buys|purchases)\b", " ".join(words(quote))) and \
            not re.search(r"\b(?:was|been|is|be|were) (?:recently )?acquired", quote, re.I):
        return "the company may be the buyer here"
    status, page = http.get(url)
    if status != 200 or not page:
        return "robots.txt asks bots not to read the page" if status == 999 else "the page could not be opened"
    text = html_to_text(page, 2_000_000)
    if f" {_plain(quote)} " not in f" {_plain(text)} ":
        return "the quote is not on the page"
    d = domain_of(row["website"])
    if d and (d in page.lower() or domain_of(url) == d):
        return ""
    near = around(row["name"], text)
    if elsewhere(row, near):
        return "the page is about a company of that name in another state"
    if row["city"] and re.search(rf"\b{re.escape(row['city'])}\b", text, re.I):
        return ""
    if d and d not in SHARED_HOSTS and same_town(row, near, homepage(http, d)):
        return ""
    return "the page does not show it is this company rather than one with the same name"


def submit(levi, cid: int, sales: list[dict], by: str) -> dict:
    """What an assistant or a person found on the web. Each page must show the sale word for word, as for Levi's own search;
    otherwise it is only something to look at. An empty list records that someone looked."""
    row, old = levi.db.company(cid), levi.db.latest_signals(cid).get("_owner") or {}
    kept = [e for e in old.get("evidence") or []]
    for s in sales:
        ev = _found(levi.http, row, s) | {"by": by}
        kept = [e for e in kept if _key(e) != _key(ev)] + [ev]
    checked = {"buyers": 0, "of": 0} | (old.get("checked") or {}) | {"searched": time.time(), "searched_by": by}
    return {"name": row["name"]} | _store(levi, cid, kept, old.get("claim"), checked)


# ---------------------------------------------------------------- verdicts
LABEL = {"sold": "Already sold", "possible": "Possibly sold: a person should look", "none": "No sale found"}


def _store(levi, cid: int, found: list[dict], claim: str | None, checked: dict) -> dict:
    row, sig = levi.db.company(cid), levi.db.latest_signals(cid)
    old = sig.get("_owner") or {}
    dismissed = old.get("dismissed") or []
    found = [e for e in found if _key(e) not in dismissed]
    found.sort(key=lambda e: not e["sure"])
    now = {"verdict": "sold" if found and found[0]["sure"] else "possible" if found else "none", "evidence": found[:6],
           "claim": claim, "checked": checked, "dismissed": dismissed, "ts": time.time(),
           "before": old.get("before") if old.get("verdict") == "sold" else {"ownership": row["ownership"], "founder_owned": sig.get("founder_owned")}}
    levi.db.snap(cid, "_owner", None, raw=now, source="owner")
    if now["verdict"] == "sold":
        e = found[0]
        assert_sold(levi, cid, e)
        levi.db.add_event(cid, "sold", e["says"], e["url"], key=f"owner {slugify(e['buyer'])}")
    elif old.get("verdict") == "sold":
        _restore(levi, cid, old)
    levi.score_company(cid)
    return now


def _key(e: dict) -> str:
    return f"{slugify(e['buyer'])}|{e['url']}"


def assert_sold(levi, cid: int, e: dict) -> None:
    levi.db.upsert_company({"name": levi.db.company(cid)["name"], "ownership": "pe_backed" if e.get("backing") else "strategic_owned"})
    levi.db.snap(cid, "founder_owned", False, source="owner")


def _restore(levi, cid: int, old: dict) -> None:
    was = old.get("before") or {}
    levi.db.set_ownership(cid, was.get("ownership"))
    f = was.get("founder_owned")
    levi.db.snap(cid, "founder_owned", None if f is None else bool(f), source="owner")
    for e in old.get("evidence") or []:
        levi.db.drop_event(cid, "sold", f"owner {slugify(e['buyer'])}")


def dismiss(levi, cid: int, reason: str) -> None:
    """A person looked and it is not this company. Levi remembers, and does not raise the same page again."""
    old = levi.db.latest_signals(cid).get("_owner") or {}
    if old.get("verdict") not in ("sold", "possible"):
        raise ValueError("nothing to dismiss: no sale was flagged for this company")
    if old["verdict"] == "sold":
        _restore(levi, cid, old)
    new = old | {"verdict": "none", "evidence": [], "ts": time.time(),
                 "dismissed": sorted(set(old.get("dismissed") or []) | {_key(e) for e in old["evidence"]})}
    levi.db.snap(cid, "_owner", None, raw=new, source="owner")
    levi.db.add_touch(cid, "note", f"Not sold: {reason}")
    levi.score_company(cid)


def run(levi, rows: list, ai: bool = True, again: bool = False, deep: bool = True, quick: bool = False) -> dict:
    """rows need an id. deep=False only compares with the buyers' lists, which is cheap enough for every company.
    quick: somebody waits for the answer, so announcements not read before are left out, and the result says how many."""
    lists = read_lists(levi, quick)
    silent = [u for b in lists for u in b["silent"]]
    checked = {"buyers": len([b for b in lists if b.get("signs") or len(b["silent"]) < len(b.get("brands") or []) + len(b.get("press") or [])]),
               "of": len(lists)}
    comps = [levi.db.company(r["id"]) for r in rows]

    def free(row):
        found, home = [], None
        for b in lists:
            hit = match(row, b)
            if hit and not hit[0]["sure"]:
                d = domain_of(row["website"])
                home = home if home is not None else homepage(levi.http, d) if d and d not in SHARED_HOSTS else ""
                hit = (confirm(levi.http, row, b, *hit, home),)
            if hit and hit[0]:
                found.append(hit[0])
        own, claim = own_site(levi.http, row, lists) if deep else ([], None)
        return found + own + moved(levi.http, row, lists), claim
    with ThreadPoolExecutor(max_workers=8) as ex:
        free_results = list(ex.map(free, comps))
    out, stopped, failures, calls = [], None, 0, levi.llm.calls
    for row, (found, claim) in zip(comps, free_results):
        sig = levi.db.latest_signals(row["id"])
        old = sig.get("_owner") or {}
        asked = (old.get("checked") or {}).get("asked_ai")
        # a page an earlier AI search found still counts, though this run did not look for it again
        kept = [e for e in old.get("evidence") or [] if e["kind"] == "page found by search"]
        if not deep:
            claim = old.get("claim")
            kept += [e for e in old.get("evidence") or [] if e["kind"] in ("own website", "own words")]
        if ai and not stopped and not any(e["sure"] for e in found) and (again or not asked or time.time() - asked > RETRY_DAYS * 86400):
            levi.log(f"  searching for a sale: {row['name']}")
            try:
                kept, asked, failures = [e for e in kept if e.get("by")] + ai_search(levi, row), time.time(), 0
            except BudgetExceeded as e:
                stopped = str(e)
            except LLMError as e:
                levi.log(f"    ! {e}")
                failures += 1
                if failures == 3:
                    stopped = f"stopped after three failed calls in a row: {e}"
        got = _store(levi, row["id"], found + kept, claim, checked | {k: old["checked"][k] for k in ("searched", "searched_by") if (old.get("checked") or {}).get(k)} | {"asked_ai": asked, "own_site": deep or (old.get("checked") or {}).get("own_site", False)})
        out.append({"id": row["id"], "name": row["name"], "was": old.get("verdict")} | got)
    return {"companies": out, "silent": silent, "unread": sum(b.get("unread", 0) for b in lists), "calls": levi.llm.calls - calls, "stopped": stopped, **checked}


# ---------------------------------------------------------------- reading
def lines(o: dict) -> list[str]:
    L = []
    for e in o["evidence"]:
        L.append(f"- {e['buyer']}" + (f" (owned by {e['backing']})" if e.get("backing") else "") + (f", {e['date']}" if e.get("date") else "") +
                 f": {e['says']}" + (f". Not proven: {e['why']}" if e.get("why") else "" if e["sure"] or e["kind"] == "own words" else ". Same name only: check it is this company")
                 + (f" {e['url']}" if e["url"] else ""))
    if o.get("claim"):
        L.append(f"- Its own website says: \"{o['claim']}\". That is a claim, not proof.")
    if o["verdict"] == "none":
        c = o["checked"]
        L.append((f"- Looked at {c['buyers']} buyers' own pages" if c["buyers"] else "- Levi has not checked the buyers' pages yet") + (", its homepage" if c.get("own_site") else "")
                 + (" and one AI web search" if c.get("asked_ai") else "")
                 + (f", and {c['searched_by']} searched the web on {time.strftime('%Y-%m-%d', time.localtime(c['searched']))}" if c.get("searched") else "") + ". This does not prove it is independent: ask the owner.")
    return L


def to_md(r: dict) -> str:
    by = {k: [c for c in r["companies"] if c["verdict"] == k] for k in LABEL}
    L = [f"Checked {len(r['companies'])} companies: {len(by['sold'])} already sold, {len(by['possible'])} to look at, "
         f"{len(by['none'])} with no sale found. LLM calls: {r['calls']}."]
    if r["stopped"]:
        L.append(f"Stopped early: {r['stopped']}")
    for k in ("sold", "possible"):
        for c in by[k]:
            L += ["", f"## {c['name']}: {LABEL[k].lower()}"] + lines(c)
    if by["none"]:
        L += ["", "## No sale found", "", ", ".join(c["name"] for c in by["none"]), "",
              f"That is not proof of independence. Levi knows {r['of']} buyers, mostly in home services, veterinary and dental care, and read {r['buyers']} of them. "
              "Add others in buyers.toml in your Levi folder."]
        claims = [c for c in by["none"] if c.get("claim")]
        L += [f"- {c['name']} says on its own site: \"{c['claim']}\"" for c in claims]
    if r.get("unread"):
        L += ["", f"Announcements by buyers not read yet: {r['unread']}, so a sale may be missing. `levi owner` reads them once, in about a minute."]
    if r["silent"]:
        L += ["", "Pages that did not answer or listed nothing: " + ", ".join(r["silent"])]
    return "\n".join(L)
