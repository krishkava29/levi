"""Fill the evidence gaps that matter: look up the missing facts that would move a score most, and believe none of
them until Levi has seen the words on the page itself.

   free collectors                      0 tokens, skipped when run in the last week
 + AI share-of-voice probe (per thesis) a few calls, scores every company in the thesis
 -> one research call per company       only its most valuable missing facts
 -> check each answer                   0 tokens: open the cited page, find the quote, find the number in the quote
 -> score                               checked facts only; the rest is kept for a person to read
"""
from __future__ import annotations

import ipaddress
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlparse

from . import prompts as P
from .analysis import explain
from .db import core_name, domain_of, slugify
from .http import html_to_text
from .llm import BudgetExceeded, LLMError

RETRY_DAYS = 60  # a question that found nothing is not paid for again before this
MAX_AGE_YEARS = 2


@dataclass(frozen=True)
class Ask:
    field: str                 # the name _apply_facts knows
    question: str
    signals: tuple             # what it would fill
    kind: str = "number"       # number | percent | yes | owner
    lo: float = 0
    hi: float = 1e12
    words: str = ""            # the quote must also match this
    not_words: str = ""
    dated: bool = False        # goes stale, so it needs a date


OWNER = {
    "founder_owned": r"founder[\s-]+(?:\w+[\s-]+)?(?:own|led and own)|own\w*\s+by\s+(?:\S+\s+){0,6}founder|bootstrap|self[\s-]?funded",
    "family_owned": r"famil\w+[\s-]+(?:\w+[\s-]+)?(?:own|run|business)|own\w*\s+by\s+(?:\S+\s+){0,6}(?:famil|husband|wife|brother|sister)",
    "vc_backed": r"venture|series\s+[a-f]\b|seed round|\bvc\b",
    "pe_backed": r"private equity|portfolio company|growth equity|majority (?:stake|investment)|recapitali[sz]",
    "strategic_owned": r"acquired|subsidiary|a division of|owned by",
    "public": r"nyse|nasdaq|publicly traded",
}
NEGATED = re.compile(r"\b(?:not|no longer|never|formerly|previously|once|isn't|wasn't|used to be)\b", re.I)
# money that belongs to someone else: what franchisees sell, or what a product earns for its customers
NOT_ITS_OWN = r"system[\s-]?wide|system sales|across\s+(?:\S+\s+){0,3}(?:locations|studios|stores|units|practices|franchis|customers|clients)|" \
              r"(?:for|by) (?:our|its|their) (?:customers|clients|franchisees|practices)|per (?:location|unit|store|studio)|average unit"
OVER_YEARS = r"\b(?:three|two|four|five|3|2|4|5)[\s-]*year|\bcagr\b|since 20\d\d|over the (?:past|last) (?:two|three|four|five|\d+) years"

ASKS = [
    Ask("ownership", "Who owns it? founder_owned, family_owned, vc_backed, pe_backed, strategic_owned or public. "
        "'Founded by' alone does not show who owns it today.", ("founder_owned",), "owner"),
    Ask("revenue_reported_usd", "Annual company revenue in USD, stated by the company or its founder. Not an estimate, "
        "not franchise system sales.", ("revenue_fit", "revenue_confidence", "margin_profile"),
        lo=1e4, hi=5e10, words=r"revenue|sales|turnover", not_words=NOT_ITS_OWN + r"|estimat|retail sales", dated=True),
    Ask("growth_rate_estimate", "Revenue growth over ONE year, in percent (42 for 42%). Never convert a multi-year figure.",
        ("revenue_growth",), "percent", lo=-90, hi=2000, words=r"grow|grew|increas|up\b|rose|declin|fell|down\b|decreas",
        not_words=OVER_YEARS + "|" + NOT_ITS_OWN, dated=True),
    Ask("review_rating", "Average customer rating out of 5 on its largest review platform.", ("review_rating",), lo=1, hi=5,
        not_words=r"out of (?:10|100)\b|/\s?10\b"),
    Ask("review_count", "Number of reviews behind that same rating.", ("review_count",), lo=1, hi=1e8, words=r"review|rating"),
    Ask("social_followers_total", "Followers on its single largest social account.", ("social_followers",), lo=1, hi=1e9,
        words=r"follower|subscriber|fans"),
    Ask("new_locations_or_doors_12m", "New locations opened, or new retail doors won, in the last 12 months. Openings that "
        "happened, not plans.", ("new_locations_12m",), lo=1, hi=1e5,
        words=r"open|new|added|launch|expand|doors|stores", not_words=r"plan(?:s|ned|ning)? to|will open|by 20[3-9]\d|expects? to", dated=True),
    Ask("has_growth_award", "Is it on Inc. 5000, Deloitte Fast 500, Franchise 500 or a similar growth ranking?", ("awards",), "yes",
        words=r"inc\.?\s*5000|fast 500|franchise 500|fastest[\s-]growing|future 50|\branked\b", dated=True),
    Ask("recurring_model", "Does it sell subscriptions, memberships or service contracts?", ("recurring_model",), "yes",
        words=r"subscri|member|recurring|per month|/\s?mo\b|monthly|annual plan|service (?:plan|contract|agreement)|autoship"),
    Ask("capital_raised_usd", "Total outside capital raised in USD.", ("capital_raised",), lo=1e3, hi=1e11,
        words=r"rais|fund|invest|round|capital"),
]
BY_FIELD = {a.field: a for a in ASKS}
TIED = {"review_rating": "review_count"}  # a rating means nothing without its count: small samples shrink to average


# ---------------------------------------------------------------- choosing what to ask
def questions(levi, cid: int, limit: int = 6, retry_days: float = RETRY_DAYS) -> list[tuple[Ask, float]]:
    """The missing facts that would move this company's alpha furthest: [(ask, swing)]."""
    swing = {n["signal"]: n["swing"] for n in explain(levi, cid, 99)["next"]}
    tried = {k: v for k, v in (levi.db.latest_signals(cid).get("_asked") or {}).items() if time.time() - v < retry_days * 86400}
    model = levi.db.company(cid)["model"]
    out = []
    for a in ASKS:
        if a.field == "new_locations_or_doors_12m" and model in ("vertical_saas", "tech_services"):
            continue  # software has no doors to open
        worth = max((swing.get(s, 0) for s in a.signals), default=0)
        if worth > 0 and a.field not in tried:
            out.append((a, worth))
    out.sort(key=lambda x: -x[1])
    keep = out[:limit]
    have = {a.field for a, _ in keep}
    if "review_rating" in have and "review_count" not in have:  # asked together even when the count is already known
        keep.append((BY_FIELD["review_count"], 0.0))
    return keep


def research_prompt(row, asks: list[Ask]) -> str:
    where = ", ".join(x for x in (row["city"], row["state"]) if x)
    return (f"Company: {row['name']} ({row['website'] or 'website unknown'}; {row['category'] or 'category unknown'}; "
            f"{where or 'location unknown'}). Today is {date.today():%B %Y}.\n"
            "Use web search to answer only these questions about this exact company:\n"
            + "\n".join(f"- {a.field}: {a.question}" for a in asks) +
            "\nFor each answer give the page URL and a quote copied word for word from that page (5 to 40 words) that states the "
            "fact, including the number, plus the date the fact is true for (YYYY or YYYY-MM). A program will open the page and "
            "search for the quote, so prefer pages anyone can open without logging in. For yes/no questions answer 'yes'. "
            "Leave out anything you cannot quote. An empty list is a good answer.")


def schema(asks: list[Ask]) -> dict:
    return {"type": "object", "properties": {"facts": {"type": "array", "items": {"type": "object", "properties": {
        "field": {"type": "string", "enum": [a.field for a in asks]}, "value": {"type": "string"},
        "url": {"type": "string"}, "quote": {"type": "string"}, "as_of": P.N("string")}}}}}


# ---------------------------------------------------------------- checking the answers
SMALL_NUMBERS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mm": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9}
NUMBER = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s*(thousand|million|billion|mm|bn|k|m|b)?(?![a-z\d])", re.I)


def numbers(text: str) -> list[float]:
    out = []
    for n, scale in NUMBER.findall(text):
        n = n.replace(",", "")
        out.append(float(n) * SCALE.get(scale.lower(), 1))
    return out + [float(v) for w, v in SMALL_NUMBERS.items() if re.search(rf"\b{w}\b", text, re.I)]


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w.%$]+", " ", unicodedata.normalize("NFKC", text).casefold()).replace(". ", " ").split()).strip(".")


def _public(url: str) -> bool:
    """A web address on the open internet. The address came from a model, so it must not point back at this network."""
    try:
        u = urlparse(url)
        host, port = u.hostname or "", u.port
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or u.username or port not in (None, 80, 443) or "." not in host:
        return False
    if host.endswith((".local", ".internal", ".localhost", ".lan", ".home", ".corp")):
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        return not re.fullmatch(r"[\d.]+|.*\.\d+|0x.*", host)


def _value(a: Ask, raw) -> float | str | bool | None:
    raw = str(raw).strip()
    if a.kind == "owner":
        return raw if raw in OWNER else None
    if a.kind == "yes":
        return True if raw.lower() in ("yes", "true") else None  # not finding an award does not prove there is none
    found = numbers(raw)
    if not found:
        return None
    v = -found[0] if raw.lstrip("$ ").startswith(("-", "−")) else found[0]
    return v if a.lo <= v <= a.hi else None


def check(http, row, a: Ask, fact: dict) -> tuple[object, str]:
    """(value, "") when the cited page backs the fact, else (value or None, why it does not count)."""
    v = _value(a, fact.get("value"))
    quote, url = str(fact.get("quote") or ""), str(fact.get("url") or "")
    if v is None:
        return None, "the answer is not a usable value"
    if not _public(url):
        return v, "no public web address"
    if len(_plain(quote).split()) < 3 or len(quote) > 600:
        return v, "no usable quote"
    if a.kind in ("number", "percent") and not any(abs(n - abs(v)) <= 0.005 * abs(v) for n in numbers(quote)):
        return v, "the quote does not contain the number"
    if a.kind == "percent" and not re.search(r"%|percent", quote, re.I):
        return v, "the quote does not give a percentage"
    if a.kind == "percent" and v > 0 and re.search(r"declin|fell|decreas|\bdown\b|dropp", quote, re.I):
        return v, "the quote describes a decline"
    words = OWNER[v] if a.kind == "owner" else a.words
    if words and not re.search(words, quote, re.I):
        return v, "the quote does not state this fact"
    if a.not_words and re.search(a.not_words, quote, re.I):
        return v, "the quote is about something else, such as a plan, an estimate, several years or other businesses' sales"
    if a.kind in ("owner", "yes") and NEGATED.search(quote):
        return v, "the quote may say the opposite"
    year = re.match(r"(20\d\d)", str(fact.get("as_of") or ""))
    if a.dated and not year:
        return v, "no date"
    if a.dated and not date.today().year - MAX_AGE_YEARS <= int(year[1]) <= date.today().year:
        return v, f"out of date ({year[1]})"

    status, html = http.get(url)
    if status != 200 or not html:
        return v, "robots.txt asks bots not to read the page" if status == 999 else "the page could not be opened"
    page = _plain(html_to_text(html, 2_000_000))
    if f" {_plain(quote)} " not in f" {page} ":
        return v, "the quote is not on the page"
    if a.dated and year[1] not in page:
        return v, f"the page does not mention {year[1]}"
    if domain_of(url) != domain_of(row["website"]):
        have = set(slugify(page).split("-"))
        if not core_name(row["name"]) <= have:
            return v, "the page does not name the company"
    return v, ""


# ---------------------------------------------------------------- the filler
def fill_company(levi, cid: int, limit: int = 6, retry_days: float = RETRY_DAYS) -> dict:
    """One research call, checked. Raises LLMError or BudgetExceeded when the call itself fails."""
    row = levi.db.company(cid)
    asks = [a for a, _ in questions(levi, cid, limit, retry_days)]
    out = {"asked": [a.field for a in asks], "added": [], "held": []}
    if not asks:
        return out
    # the answer is stored below with the time it was asked, so the response cache would only repeat old misses
    ans = levi.llm.ask(research_prompt(row, asks), schema(asks), purpose="fill", tier="deep", web=True, system=P.SYSTEM, cache_days=0)
    facts = ans.get("facts") if isinstance(ans, dict) else None
    _record(levi, cid, asks, facts if isinstance(facts, list) else [], out, levi.http)
    levi.db.snap(cid, "_asked", None, raw=(levi.db.latest_signals(cid).get("_asked") or {}) | {f: time.time() for f in out["asked"]}, source="checked")
    return out


def _record(levi, cid: int, asks: list[Ask], facts: list, out: dict, http, by: str | None = None) -> None:
    """Check each answer, score what the cited page confirms and keep the rest apart for a person to read."""
    row = levi.db.company(cid)
    good: dict[str, dict] = {}
    for f in facts:
        a = BY_FIELD.get(f.get("field")) if isinstance(f, dict) else None
        if a not in asks or a.field in good:
            continue
        v, why = check(http, row, a, f)
        item = {"field": a.field, "value": v, "url": str(f.get("url") or "")[:500], "quote": str(f.get("quote") or "")[:600],
                "as_of": f.get("as_of"), "why": why, "ts": time.time()} | ({"by": by} if by else {})
        if why:
            out["held"].append(item)
        else:
            good[a.field] = item
    known = levi.db.latest_signals(cid)
    for field, needs in TIED.items():
        if field in good and needs not in good:
            out["held"].append(good.pop(field) | {"why": "a rating needs its number of reviews, which was not confirmed"})
    if "review_count" in good and "review_rating" not in good and "review_count" in known:
        del good["review_count"]  # only wanted for the rating; do not swap a known count for another platform's
    out["held"] = [h for h in out["held"] if h["field"] not in good]
    out["added"] = list(good.values())

    sheet = {k: i["value"] / 100 if BY_FIELD[k].kind == "percent" else i["value"] for k, i in good.items()}
    if "revenue_reported_usd" in good:
        sheet["revenue_source_url"] = good["revenue_reported_usd"]["url"]
    if "ownership" in good:
        levi.db.upsert_company({"name": row["name"], "ownership": sheet["ownership"]})
    if sheet:
        levi._apply_facts(cid, sheet, source="checked")
    old = known.get("_checked") or {}
    held = {k: v for k, v in (old.get("held") or {}).items() if k not in good} | {h["field"]: h for h in out["held"] if h["field"] not in (old.get("added") or {})}
    levi.db.snap(cid, "_checked", None, raw={"added": (old.get("added") or {}) | good, "held": held}, source="checked")
    levi.score_company(cid)


# ---------------------------------------------------------------- research done by someone else's assistant
class _Read:
    """Pages already fetched, all at once, so ten answers take as long as the slowest site."""
    def __init__(self, http, urls: list[str]):
        urls = list(dict.fromkeys(urls))
        with ThreadPoolExecutor(8) as pool:
            self.pages = dict(zip(urls, pool.map(lambda u: http.get(u, timeout=12), urls)))

    def get(self, url: str, **kw):
        return self.pages.get(url, (0, ""))


def brief(levi, cid: int, limit: int = 8) -> str:
    """What to look up about one company, for an assistant with its own web search."""
    row, asks = levi.db.company(cid), [a for a, _ in questions(levi, cid, limit, 0)]
    where = ", ".join(x for x in (row["city"], row["state"]) if x)
    L = [f"{row['name']} (id {cid}). {row['category'] or 'Category unknown'}. {where or 'Location unknown'}. Website: {row['website'] or 'unknown'}. "
         f"Today is {date.today():%B %Y}."]
    if not row["website"]:
        L += ["", "First find its own website and send it with levi_suggest_website. Levi opens it and checks that it names the company and its place."]
    if not asks:
        return "\n".join(L + ["", "Nothing else is missing that would move its score."])
    return "\n".join(L + ["", "Missing facts, the most useful first:"] + [f"- {a.field}: {a.question}" for a in asks] + [
        "", "Search the web for this exact company, then send what you find with levi_submit_facts. Each fact needs the page's address, a quote copied "
        "word for word from that page (5 to 40 words) that states the fact, number included, and as_of, the date it is true for (YYYY or YYYY-MM). "
        "Answer yes/no questions with yes, or leave them out. Levi opens each page and looks for the quote, so choose pages anyone can open. "
        "Leave out what you cannot quote: nothing is better than a guess."])


def submit(levi, cid: int, facts: list[dict], by: str) -> dict:
    """Facts an assistant found. They get the same checks as Levi's own research, and never replace what came from elsewhere."""
    old = (levi.db.latest_signals(cid).get("_checked") or {}).get("added") or {}
    asks = [a for a, _ in questions(levi, cid, 99, 0)]
    asks += [a for a in ASKS if a.field in old and a not in asks]
    free = {a.field for a in asks}
    out = {"asked": [], "added": [], "held": [], "known": sorted({f["field"] for f in facts} - free)}
    facts = [f for f in facts if f["field"] in free]
    http = _Read(levi.http, [f["url"] for f in facts if _public(f["url"])])
    _record(levi, cid, asks, facts, out, http, by)
    return out


def submitted_md(r: dict) -> str:
    L = [f"Confirmed and scored: {len(r['added'])}. Not scored: {len(r['held'])}."] + facts_md(r["added"], r["held"])
    if r["known"]:
        L.append("Left as it was, because Levi has it from another source or does not need it: " + ", ".join(r["known"]) + ".")
    if r["held"]:
        L.append("You may try once more with an exact quote or a better page. Never change a quote to fit.")
    return "\n".join(L)


# ---------------------------------------------------------------- the whole run
def _collected_recently(levi, cid: int, days: float = 7) -> bool:
    last = levi.db.last_seen(cid, "_raw_free")
    return last is not None and time.time() - last < days * 86400


def plan(levi, rows: list[dict], limit: int = 6, retry_days: float = RETRY_DAYS) -> list[dict]:
    """What a run would ask, most valuable company first. Spends nothing."""
    out = []
    for r in rows:
        qs = questions(levi, r["id"], limit, retry_days)
        if qs:
            out.append({"id": r["id"], "name": r["name"], "alpha": r["alpha"], "coverage": r["coverage"],
                        "worth": round(sum(w for _, w in qs), 1), "asks": [a.field for a, _ in qs]})
    return sorted(out, key=lambda x: -x["worth"])


def probe_theses(levi, rows: list[dict]) -> list[tuple[dict, int]]:
    """Theses whose companies have never been checked for AI recommendations, with the calls each needs."""
    todo = {r["thesis"] for r in rows if r["thesis"] and "ai_share_of_voice" not in levi.db.latest_signals(r["id"])}
    return [(t, len(P.ai_probe_prompts(t))) for t in (levi.thesis(n) for n in sorted(todo))]


def fill(levi, rows: list[dict], limit: int = 6, probe: bool = True, collect: bool = True, retry_days: float = RETRY_DAYS) -> dict:
    """rows: leaderboard rows. Works down from the most valuable gaps until done or out of budget."""
    before = {r["id"]: (r["alpha"], r["coverage"]) for r in rows}
    stopped = None
    if collect:
        for r in rows:
            if not _collected_recently(levi, r["id"]):
                levi.log(f"  free signals: {r['name']}")
                levi.collect_free(r["id"])
                levi.score_company(r["id"])
    if probe:
        for thesis, calls in probe_theses(levi, rows):
            if levi.s.max_llm_calls - levi.llm.calls <= calls:  # keep at least one call for research
                levi.log(f"  skipped the AI recommendation check for {thesis['name']}: it needs {calls} calls")
                continue
            levi.log(f"  AI recommendation check: {thesis['name']} ({calls} calls)")
            levi.ai_probe(thesis)
            for c in levi.db.companies(thesis["name"]):  # every company was measured, so every score is refreshed
                levi.score_company(c["id"])
    results, failures = {}, 0
    fresh = [levi.db.leaderboard(cid=r["id"])[0] for r in rows]
    for p in plan(levi, fresh, limit, retry_days):
        levi.log(f"  research: {p['name']} ({', '.join(p['asks'])})")
        try:
            results[p["id"]] = fill_company(levi, p["id"], limit, retry_days)
            failures = 0
        except BudgetExceeded as e:
            stopped = str(e)
            break
        except LLMError as e:
            levi.log(f"    ! {e}")
            failures += 1
            if failures == 3:  # a broken backend fails every time: stop instead of spending the rest of the budget
                stopped = f"stopped after three failed calls in a row: {e}"
                break
    out = []
    for r in rows:
        now = levi.db.leaderboard(cid=r["id"])[0]
        a0, c0 = before[r["id"]]
        out.append({"id": r["id"], "name": r["name"], "alpha_before": a0, "alpha": now["alpha"], "coverage_before": c0,
                    "coverage": now["coverage"], **results.get(r["id"], {"asked": [], "added": [], "held": []})})
    return {"companies": out, "calls": levi.llm.calls, "stopped": stopped}


def shown(field: str, v) -> str:
    """'review count: 2,310'"""
    label = {"ownership": "owner", "revenue_reported_usd": "reported revenue", "growth_rate_estimate": "one-year growth",
             "social_followers_total": "followers", "new_locations_or_doors_12m": "new locations", "has_growth_award": "growth award",
             "recurring_model": "recurring revenue", "capital_raised_usd": "capital raised"}.get(field, field.replace("_", " "))
    if v is None:
        return f"{label}: unclear"
    if v is True:
        return f"{label}: yes"
    if isinstance(v, str):
        return f"{label}: {v.replace('_', ' ')}"
    money = "$" if field.endswith("_usd") else ""
    return f"{label}: {money}{f'{v:,.2f}'.rstrip('0').rstrip('.')}{'%' if BY_FIELD[field].kind == 'percent' else ''}"


def to_md(r: dict) -> str:
    n_add = sum(len(c["added"]) for c in r["companies"])
    n_held = sum(len(c["held"]) for c in r["companies"])
    cov = [(c["coverage_before"], c["coverage"]) for c in r["companies"]]
    L = [f"Confirmed and scored: {n_add}. Held back: {n_held}. LLM calls: {r['calls']}."]
    if cov:
        L.append(f"Average evidence coverage: {sum(a for a, _ in cov) / len(cov):.0%} to {sum(b for _, b in cov) / len(cov):.0%}.")
    if r["stopped"]:
        L.append(f"Stopped early: {r['stopped']}")
    for c in sorted(r["companies"], key=lambda c: -c["alpha"]):
        if not c["asked"] and c["alpha"] == c["alpha_before"]:
            continue
        L += ["", f"## {c['name']}: alpha {c['alpha_before']} to {c['alpha']}, coverage {c['coverage_before']:.0%} to {c['coverage']:.0%}"]
        L += facts_md(c["added"], c["held"])
        if c["asked"] and not c["added"] and not c["held"]:
            L.append("- nothing found")
    return "\n".join(L)


def facts_md(added: list[dict], held: list[dict]) -> list[str]:
    def line(i):
        return f"{shown(i['field'], i['value'])}" + (f" ({i['as_of']})" if i.get("as_of") else "")
    return [f"- {line(i)}. \"{_one(i['quote'])}\" {i['url']}" for i in added] + \
           [f"- not scored, {i['why']}: {line(i)} {i['url'] if _public(i['url']) else ''}".rstrip() for i in held]


def _one(text: str) -> str:
    return " ".join(text.split())
