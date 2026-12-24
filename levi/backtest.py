"""Backtest: would Levi have flagged companies before private equity bought them?

The method, in five steps:

1. A *deal set* lists companies that were bought (outcome = acquired) and similar
   companies that were not (outcome = control), each with the date of the deal it
   belongs to.
2. For every company Levi picks an *as-of date*: the deal date minus a look-back
   (18 months by default). Nothing dated after that day may be used.
3. Point-in-time collectors rebuild what the public internet showed on the as-of
   date: archived copies of the website and job board (Wayback Machine), Hacker
   News stories before the date, whether a Wikipedia page existed, Google Trends
   for the year before, and Google reviews posted before the date.
4. Levi scores every company blind, with the normal scoring code.
5. The report measures whether bought companies scored higher than controls.

Leakage rules (the backtest is worthless if the future leaks in):
- every collected value carries the date of its evidence, and any value whose
  evidence is dated after the as-of date is dropped;
- signals that come from an AI model are excluded by default, because a model
  trained after the deal may already know the company was sold;
- hand-entered values (``sig_<signal_id>`` columns) are allowed, and the person
  entering them is responsible for using only pre-as-of evidence.

Costs no AI tokens. Google Trends and reviews need SERPAPI_API_KEY.
"""
from __future__ import annotations

import csv
import json
import math
import random
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .collectors import ATS_PATTERNS, FINANCE_ROLE, parse_homepage
from .db import domain_of
from .http import Http
from .scoring import bayesian_rating, score
from .signals import BY_ID

DEAL_FIELDS = ["name", "website", "city", "region", "category", "outcome", "event_date",
               "pair_id", "acquirer", "source_url", "notes"]
OUTCOMES = {"acquired", "control"}
WAYBACK = "https://web.archive.org"
GIVE_UP_AFTER = 3  # failed answers in a row before the run leaves the archive alone


class ArchiveDown(Exception):
    """The Wayback Machine did not answer. That is not the same as having no copy of the site."""


# ---------------------------------------------------------------- dates
def parse_date(s: str) -> date:
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y/%m/%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unreadable date: {s!r} (use YYYY-MM-DD)")


def months_before(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + (d.month - 1) - months, 12)
    m += 1
    last = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return date(y, m, min(d.day, last))


def stamp(d: date) -> str:
    return d.strftime("%Y%m%d")


def epoch(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())


# ---------------------------------------------------------------- deal set
@dataclass
class Deal:
    name: str
    outcome: str
    event_date: date
    website: str = ""
    city: str = ""
    region: str = ""
    category: str = ""
    pair_id: str = ""
    acquirer: str = ""
    source_url: str = ""
    notes: str = ""
    manual: dict = field(default_factory=dict)  # sig_<id> columns entered by hand

    def as_of(self, lookback_months: int) -> date:
        return months_before(self.event_date, lookback_months)


def load_deals(path: str | Path) -> list[Deal]:
    """CSV or JSON. Lines starting with '#' are comments. Extra columns named sig_<signal_id>
    carry values a person looked up by hand (dated before the as-of date)."""
    path = Path(path)
    if path.suffix.lower() == ".json":
        rows = json.loads(path.read_text())
    else:
        lines = [ln for ln in path.read_text().splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        rows = list(csv.DictReader(lines))
    deals, errors = [], []
    for i, r in enumerate(rows, 1):
        r = {(k or "").strip(): (v.strip() if isinstance(v, str) else v) for k, v in r.items()}
        try:
            outcome = (r.get("outcome") or "").lower()
            if outcome not in OUTCOMES:
                raise ValueError(f"outcome must be 'acquired' or 'control', got {r.get('outcome')!r}")
            if not r.get("name"):
                raise ValueError("missing name")
            manual = {}
            for k, v in r.items():
                if k.startswith("sig_") and v not in (None, ""):
                    sid = k[4:]
                    if sid not in BY_ID:
                        raise ValueError(f"unknown signal column {k}")
                    manual[sid] = _coerce(v)
            deals.append(Deal(
                name=r["name"], outcome=outcome, event_date=parse_date(r.get("event_date", "")),
                **{f: r.get(f) or "" for f in DEAL_FIELDS if f not in ("name", "outcome", "event_date")},
                manual=manual))
        except ValueError as e:
            errors.append(f"row {i}: {e}")
    if errors:
        raise ValueError("deal set has problems:\n  " + "\n  ".join(errors))
    return deals


def _coerce(v):
    if isinstance(v, (int, float, bool)):
        return v
    t = str(v).strip().lower()
    if t in ("true", "yes", "y"):
        return True
    if t in ("false", "no", "n"):
        return False
    try:
        return float(t)
    except ValueError:
        return v


def write_template(path: str | Path) -> None:
    sig_cols = ["sig_review_count", "sig_review_rating", "sig_founder_owned"]
    head = (
        "# Levi backtest deal set. One row per company. Lines starting with # are ignored.\n"
        "# outcome: acquired = bought by PE (event_date = the deal's announcement date)\n"
        "#          control  = similar company NOT bought (event_date = the date of the deal it is matched to)\n"
        "# pair_id: optional; give an acquired company and its control the same id\n"
        "# source_url: where the deal is confirmed (press release, PE firm site)\n"
        "# sig_* columns are optional hand-entered values, using ONLY evidence dated before the as-of date\n"
    )
    with open(path, "w", newline="") as f:
        f.write(head)
        csv.writer(f).writerow(DEAL_FIELDS + sig_cols)


# ---------------------------------------------------------------- evidence
@dataclass
class Evidence:
    signal: str
    value: object
    evidence_date: date | None  # newest date the value depends on
    source: str
    detail: dict = field(default_factory=dict)


def _pages_needed(reviews: list, as_of: date, today: date | None = None) -> float:
    """From one newest-first page, estimate how many pages it would take to page back to as_of."""
    days = sorted(parse_date(r["iso_date"][:10]) for r in reviews if r.get("iso_date"))
    if len(days) < 2 or days[0] <= as_of or days[-1] == days[0]:
        return 0  # already reached, or too little spread to estimate: keep paging
    span = (days[-1] - days[0]).days
    rate = len(days) / span
    behind = ((today or date.today()) - as_of).days
    return rate * behind / max(len(reviews), 1)


class PointInTime:
    """Collectors that only look at evidence dated on or before ``as_of``."""

    def __init__(self, http: Http, serpapi_key: str | None = None, *, max_review_pages: int = 15,
                 offline: bool = False, max_serpapi_calls: int | None = None, skip_trends: bool = False):
        self.http = http
        self.key = serpapi_key
        self.max_review_pages = max_review_pages
        self.offline = offline
        self.max_serpapi_calls = max_serpapi_calls
        self.skip_trends = skip_trends
        self.serpapi_calls = 0
        self.archive_failures = 0  # in a row
        http.add_secret(serpapi_key)

    def _serp(self, params: dict):
        """One SerpAPI search, counted against the run's budget unless an earlier run already paid for it.
        None once the budget is spent."""
        url = f"https://serpapi.com/search.json?{urllib.parse.urlencode({**params, 'api_key': self.key})}"
        if getattr(self.http, "cached", lambda *a: False)(url, 365):
            return self.http.json(url, cache_days=365) or {}
        if self.max_serpapi_calls is not None and self.serpapi_calls >= self.max_serpapi_calls:
            return None
        self.serpapi_calls += 1
        return self.http.json(url, cache_days=365) or {}

    @property
    def archive_down(self) -> bool:
        return self.archive_failures >= GIVE_UP_AFTER

    def _archive_get(self, url: str) -> str | None:
        """The page, or None when the archive says it has none. Anything else is ArchiveDown."""
        if self.archive_down:
            raise ArchiveDown("not asked: the Wayback Machine stopped answering earlier in this run")
        status, text = self.http.get(url, cache_days=365, timeout=40)
        if status in (200, 404):
            self.archive_failures = 0
            return text if status == 200 else None
        if status in (403, 451):  # this site is excluded from the archive: an answer, not an outage
            self.archive_failures = 0
            return None
        self.archive_failures += 1
        raise ArchiveDown({0: "no connection", 429: "rate limited"}.get(status, f"HTTP {status}"))

    def _archive_json(self, url: str) -> list:
        text = self._archive_get(url)
        if not (text or "").strip():
            return []
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            self.archive_failures += 1
            raise ArchiveDown("unreadable answer") from None

    def collect(self, deal: Deal, as_of: date) -> tuple[list[Evidence], dict]:
        if self.offline:
            return [], {"offline": True}
        if self.archive_down:  # the company is left out anyway, so spend no searches on it now
            return [], {"incomplete": "Wayback Machine: stopped answering earlier in this run"}
        ev: list[Evidence] = []
        notes: dict = {}
        for fn in (self.website_history, self.homepage_then, self.hn_mentions, self.wikipedia_then,
                   self.trends_then, self.reviews_then):
            try:
                got, info = fn(deal, as_of)
            except ArchiveDown as e:
                got, info = [], {"unavailable": str(e)}
                notes["incomplete"] = f"Wayback Machine: {e}"
            except Exception as e:  # one broken source must not sink the run
                msg = f"{type(e).__name__}: {e}"
                got, info = [], {"error": msg.replace(self.key, "[redacted]") if self.key else msg}
            ev += got
            if info:
                notes[fn.__name__] = info
        return ev, notes

    # Wayback: how much the site grew in the year before the as-of date
    def website_history(self, deal: Deal, as_of: date):
        d = domain_of(deal.website)
        if not d:
            return [], {}
        j = self._archive_json(f"{WAYBACK}/cdx/search/cdx?url={d}&output=json&fl=timestamp"
                               f"&to={stamp(as_of)}&collapse=timestamp:6&limit=5000")
        if not j or len(j) < 2:
            return [], {"archived": False}
        months = sorted({row[0][:6] for row in j[1:] if row[0][:8] <= stamp(as_of)})
        yr1 = stamp(months_before(as_of, 12))[:6]
        yr2 = stamp(months_before(as_of, 24))[:6]
        recent = sum(1 for m in months if yr1 < m <= stamp(as_of)[:6])
        prior = sum(1 for m in months if yr2 < m <= yr1)
        info = {"first_archived": months[0] if months else None, "months_recent": recent, "months_prior": prior}
        if not prior:
            return [], info
        return [Evidence("site_expansion", round(recent / prior - 1, 3), as_of, "wayback-cdx", info)], info

    # Wayback: the homepage and job board as they stood on the as-of date
    def homepage_then(self, deal: Deal, as_of: date):
        d = domain_of(deal.website)
        if not d:
            return [], {}
        ts, html = self._archived(d + "/", as_of)
        if not html:
            return [], {"homepage": "no archived copy before as-of"}
        raw = parse_homepage(html)
        info = {"snapshot": ts, "socials": sorted(raw.get("socials", {})), "ats": raw.get("ats"),
                "location_links": raw.get("location_links"), "has_careers": raw.get("has_careers")}
        snap_day = datetime.strptime(ts[:8], "%Y%m%d").date()
        ev: list[Evidence] = []
        if raw.get("ats"):
            kind, token = raw["ats"]
            board = {"greenhouse": f"boards.greenhouse.io/{token}", "lever": f"jobs.lever.co/{token}",
                     "ashby": f"jobs.ashbyhq.com/{token}", "workable": f"apply.workable.com/{token}/"}.get(kind)
            bts, bhtml = self._archived(board, as_of) if board else (None, None)
            if bhtml:
                titles = job_titles(kind, token, bhtml)
                if titles:
                    bday = datetime.strptime(bts[:8], "%Y%m%d").date()
                    fin = [t for t in titles if FINANCE_ROLE.search(t)]
                    info["job_board_snapshot"] = bts
                    ev.append(Evidence("open_roles", len(titles), bday, "wayback-ats", {"roles": titles[:30]}))
                    ev.append(Evidence("finance_hire", bool(fin), bday, "wayback-ats", {"finance_roles": fin}))
        if raw.get("site_rating"):
            # the rating the company published about itself on that day; dated, but self-reported, and often
            # missing, so reviews_then() replaces it when Google's own count is available
            r, c = raw["site_rating"]
            try:
                r, c = float(r), int(float(str(c).replace(",", "")))
            except (TypeError, ValueError):
                r = c = 0
            if 1 <= r <= 5 and c > 0:
                info["site_rating"] = [r, c]
                ev.append(Evidence("review_count", c, snap_day, "wayback-site-rating", {"rating": r, "count": c}))
                ev.append(Evidence("review_rating", round(bayesian_rating(r, c), 3), snap_day, "wayback-site-rating", {}))
        info["snapshot_age_days"] = (as_of - snap_day).days
        # multi-site growth: locations listed on the site at as-of versus a year earlier
        now = self._location_count(d, as_of, html)
        then = self._location_count(d, months_before(as_of, 12))
        info["locations_then_now"] = [then, now]
        if now and then:
            ev.append(Evidence("new_locations_12m", max(0, now - then), as_of, "wayback-locations",
                               {"locations_year_before": then, "locations_at_as_of": now}))
        return ev, info

    def _location_count(self, d: str, when: date, homepage_html: str | None = None) -> int:
        """Distinct location pages linked from the homepage or the /locations page as of ``when``."""
        best = 0
        if homepage_html is None:
            _, homepage_html = self._archived(d + "/", when)
        for html in (homepage_html, self._archived(d + "/locations/", when)[1]):
            if html:
                best = max(best, parse_homepage(html).get("location_links") or 0)
        return best

    def _archived(self, url: str, as_of: date) -> tuple[str | None, str | None]:
        """The newest successful Wayback capture of ``url`` on or before ``as_of``."""
        q = urllib.parse.quote(url, safe="/:")
        j = self._archive_json(f"{WAYBACK}/cdx/search/cdx?url={q}&output=json&fl=timestamp,statuscode"
                               f"&filter=statuscode:200&to={stamp(as_of)}&limit=-3")
        rows = [r for r in (j or [])[1:] if r[0][:8] <= stamp(as_of)]
        if not rows:
            return None, None
        ts = rows[-1][0]
        html = self._archive_get(f"{WAYBACK}/web/{ts}id_/{url if '://' in url else 'https://' + url}")
        return (ts, html) if html else (None, None)

    # Hacker News stories naming the company in the 12 months before as-of
    def hn_mentions(self, deal: Deal, as_of: date):
        lo, hi = epoch(months_before(as_of, 12)), epoch(as_of)
        q = urllib.parse.urlencode({"query": f'"{deal.name}"', "tags": "story", "hitsPerPage": 0,
                                    "numericFilters": f"created_at_i>{lo},created_at_i<={hi}"})
        j = self.http.json(f"https://hn.algolia.com/api/v1/search?{q}", cache_days=365)
        if j is None:
            return [], {}
        n = int(j.get("nbHits", 0))
        return [Evidence("community_mentions", n, as_of, "hn-algolia", {"hn_stories_12m": n})], {"hn_stories_12m": n}

    # Did a Wikipedia article exist yet?
    def wikipedia_then(self, deal: Deal, as_of: date):
        q = urllib.parse.urlencode({"action": "query", "titles": deal.name, "prop": "revisions", "rvlimit": 1,
                                    "rvdir": "newer", "rvprop": "timestamp", "redirects": 1, "format": "json"})
        j = self.http.json(f"https://en.wikipedia.org/w/api.php?{q}", cache_days=365)
        if not j:
            return [], {}
        created = None
        for pid, page in j.get("query", {}).get("pages", {}).items():
            if int(pid) > 0 and page.get("revisions"):
                created = page["revisions"][0]["timestamp"][:10]
        existed = bool(created and parse_date(created) <= as_of)
        return [Evidence("wikipedia_page", existed, as_of, "wikipedia", {"created": created})], {"created": created}

    # Google Trends for the year ending on the as-of date (SerpAPI)
    def trends_then(self, deal: Deal, as_of: date):
        if not self.key:
            return [], {"skipped": "no SERPAPI_API_KEY"}
        if self.skip_trends:
            return [], {"skipped": "--skip-trends"}
        window = f"{months_before(as_of, 12).isoformat()} {as_of.isoformat()}"
        j = self._serp({"engine": "google_trends", "q": deal.name, "date": window, "geo": "US"})
        if j is None:
            return [], {"skipped": "SerpAPI budget spent"}
        try:
            series = [pt["values"][0]["extracted_value"] for pt in j["interest_over_time"]["timeline_data"]]
        except (TypeError, KeyError, IndexError):
            return [], {"trends": "no data"}
        if len(series) < 8:
            return [], {"trends": "too short"}
        k = max(1, len(series) // 4)
        first, last = sum(series[:k]) / k, sum(series[-k:]) / k
        if first <= 0:
            return [], {"trends": "flat zero"}
        v = round(last / first - 1, 3)
        return [Evidence("search_interest_trend", v, as_of, "serpapi-trends", {"window": window})], {"window": window}

    # Google reviews as they stood on the as-of date (SerpAPI Maps reviews, newest first)
    def reviews_then(self, deal: Deal, as_of: date):
        """Count back from today's total: page through reviews newest-first and subtract every
        review posted after the as-of date. Reviews posted in the 12 months before as-of give
        the velocity and the average rating. If the page cap runs out first, report nothing
        rather than a wrong number."""
        if not self.key:
            return [], {"skipped": "no SERPAPI_API_KEY"}
        j = self._serp({"engine": "google_maps", "type": "search",
                        "q": f"{deal.name} {deal.city} {deal.region}".strip()})
        if j is None:
            return [], {"skipped": "SerpAPI budget spent"}
        place = j.get("place_results") or (j.get("local_results") or [None])[0]
        if not place or not place.get("data_id"):
            return [], {"reviews": "place not found"}
        total = int(place.get("reviews") or 0)
        lo = months_before(as_of, 12)
        after, window, ratings, token, pages, reached = 0, 0, [], None, 0, False
        while pages < self.max_review_pages:
            params = {"engine": "google_maps_reviews", "data_id": place["data_id"], "sort_by": "newestFirst"}
            if token:
                params["next_page_token"] = token
            r = self._serp(params)
            if r is None:
                break  # budget spent: reached stays False, so the count is reported as unknown
            pages += 1
            for rev in r.get("reviews", []):
                d = (rev.get("iso_date") or "")[:10]
                if not d:
                    continue
                day = parse_date(d)
                if day > as_of:
                    after += 1
                elif day > lo:
                    window += 1
                    if rev.get("rating"):
                        ratings.append(float(rev["rating"]))
                else:
                    reached = True
                    break
            token = (r.get("serpapi_pagination") or {}).get("next_page_token")
            if reached or not token:
                reached = reached or not token
                break
            if pages == 1 and _pages_needed(r.get("reviews", []), as_of) > self.max_review_pages:
                break  # far too many reviews since as-of to page back: stop now and save the searches
        info = {"place": place.get("title"), "total_today": total, "after_as_of": after,
                "in_year_before": window, "pages": pages, "complete": reached}
        if not reached:
            return [], info  # could not page back far enough: unknown, not zero
        then = max(total - after, 0)
        ev = [Evidence("review_count", then, as_of, "serpapi-reviews", info),
              Evidence("review_velocity", window, as_of, "serpapi-reviews", info)]
        if ratings:
            ev.append(Evidence("review_rating", round(bayesian_rating(sum(ratings) / len(ratings), len(ratings)), 3),
                               as_of, "serpapi-reviews", info))
        return ev, info


def job_titles(kind: str, token: str, html: str) -> list[str]:
    """Job titles from an archived job-board page."""
    pats = {
        "greenhouse": r'<a[^>]+href="[^"]*/jobs/\d+[^"]*"[^>]*>(.*?)</a>',
        "lever": rf'<a[^>]+href="https?://jobs\.lever\.co/{re.escape(token)}/[0-9a-f\-]{{20,}}"[^>]*>(.*?)</a>',
        "ashby": r'<a[^>]+href="[^"]*/[0-9a-f\-]{20,}"[^>]*>(.*?)</a>',
        "workable": r'<a[^>]+href="[^"]*/j/[0-9A-F]+[^"]*"[^>]*>(.*?)</a>',
    }
    out = []
    for m in re.findall(pats.get(kind, r"$^"), html, re.I | re.S):
        t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m)).strip()
        if t and len(t) < 120:
            out.append(t)
    return list(dict.fromkeys(out))


# ---------------------------------------------------------------- scoring
SAFE_TIERS = {"free", "key"}  # AI-derived signals are excluded: the model may know the outcome
# Normally AI-read signals that the backtest measures directly from archived pages instead
ARCHIVE_SAFE = {"new_locations_12m"}


@dataclass
class Result:
    deal: Deal
    as_of: date
    values: dict
    score: float
    raw: float  # score with the thin-evidence penalty removed
    coverage: float
    dropped: list  # (signal, reason)
    notes: dict


def score_deal(deal: Deal, as_of: date, evidence: list[Evidence], pillar_weights: dict | None,
               allow_ai_signals: bool = False, notes: dict | None = None) -> Result:
    values, dropped = {}, []
    for e in evidence:
        if e.evidence_date and e.evidence_date > as_of:
            dropped.append((e.signal, f"evidence dated {e.evidence_date} is after as-of {as_of}"))
            continue
        values[e.signal] = e.value
    for sid, v in deal.manual.items():  # hand-entered values win over collected ones
        if BY_ID[sid].tier == "llm" and not allow_ai_signals and sid not in HAND_SAFE:
            dropped.append((sid, "AI-tier signal excluded (use --allow-ai-signals to include hand-checked values)"))
            continue
        values[sid] = v
    for sid in list(values):
        if BY_ID[sid].tier not in SAFE_TIERS and sid not in deal.manual and sid not in ARCHIVE_SAFE:
            dropped.append((sid, "AI-tier signal excluded"))
            values.pop(sid)
    card = score(values, pillar_weights)
    factor = 0.65 + 0.35 * min(1.0, card.coverage / 0.6)
    return Result(deal, as_of, values, card.score, round(card.score / factor, 1), card.coverage, dropped, notes or {})


# Ownership and funding facts are public records a person can check for a past date
# (press releases, Crunchbase history), so hand-entered values for them are allowed.
HAND_SAFE = {"founder_owned", "capital_raised"}


# ---------------------------------------------------------------- statistics
def auc(pos: list[float], neg: list[float]) -> float | None:
    """Probability a random acquired company outscores a random control (ties count half)."""
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def bootstrap_auc(pos: list[float], neg: list[float], n: int = 2000, seed: int = 7) -> tuple[float, float] | None:
    if len(pos) < 3 or len(neg) < 3:
        return None
    rng = random.Random(seed)
    vals = []
    for _ in range(n):
        p = [rng.choice(pos) for _ in pos]
        q = [rng.choice(neg) for _ in neg]
        vals.append(auc(p, q))
    vals.sort()
    return vals[int(0.025 * n)], vals[int(0.975 * n) - 1]


def summarise(results: list[Result]) -> dict:
    """Statistics over the companies whose evidence could be collected. 'Did not answer' must not score as 'has nothing'."""
    incomplete = [r for r in results if r.notes.get("incomplete")]
    results = [r for r in results if not r.notes.get("incomplete")]
    if not results:
        return {"n_acquired": 0, "n_control": 0, "incomplete": len(incomplete), "auc_score": None, "signals": [],
                "acquired_flagged": 0, "median_coverage": None,
                "warnings": [f"No company could be collected: the Wayback Machine did not answer for {len(incomplete)}. "
                             "Try again later, from a connection it does not block."]}
    acq = [r for r in results if r.deal.outcome == "acquired"]
    ctl = [r for r in results if r.deal.outcome == "control"]
    ranked = sorted(results, key=lambda r: r.score, reverse=True)
    k = max(1, math.ceil(len(ranked) / 4))
    top = ranked[:k]
    cutoff = top[-1].score if top else None
    base = len(acq) / len(results) if results else 0
    top_rate = sum(r.deal.outcome == "acquired" for r in top) / len(top) if top else 0
    # "flagged" = stood out from comparable companies: scored above 3 in 4 of the controls
    ctl_sorted = sorted(r.score for r in ctl)
    bar = ctl_sorted[min(len(ctl_sorted) - 1, math.ceil(0.75 * len(ctl_sorted)) - 1)] if ctl_sorted else None
    flagged = [r for r in acq if bar is not None and r.score > bar]

    out = {
        "n_acquired": len(acq), "n_control": len(ctl), "incomplete": len(incomplete),
        "auc_score": _r(auc([r.score for r in acq], [r.score for r in ctl])),
        "auc_score_ci95": _rr(bootstrap_auc([r.score for r in acq], [r.score for r in ctl])),
        "auc_raw": _r(auc([r.raw for r in acq], [r.raw for r in ctl])),
        "auc_coverage_only": _r(auc([r.coverage for r in acq], [r.coverage for r in ctl])),
        "top_quartile_cutoff": cutoff,
        "top_quartile_acquired_share": round(top_rate, 3),
        "base_rate": round(base, 3),
        "lift": round(top_rate / base, 2) if base else None,
        "acquired_flagged": len(flagged),
        "flag_bar": bar,
        "median_score_acquired": _median([r.score for r in acq]),
        "median_score_control": _median([r.score for r in ctl]),
        "median_coverage": _median([r.coverage for r in results]),
        "distinct_scores": len({r.score for r in results}),
    }
    pairs: dict[str, dict] = {}
    for r in results:
        if r.deal.pair_id:
            pairs.setdefault(r.deal.pair_id, {}).setdefault(r.deal.outcome, []).append(r.score)
    complete = [p for p in pairs.values() if p.get("acquired") and p.get("control")]
    if complete:
        wins = sum(auc(p["acquired"], p["control"]) for p in complete)
        out["pairs"] = len(complete)
        out["pair_win_rate"] = round(wins / len(complete), 3)

    per_signal = []
    for sid, sig in BY_ID.items():
        a = [sig.normalise(r.values[sid]) for r in acq if sid in r.values]
        c = [sig.normalise(r.values[sid]) for r in ctl if sid in r.values]
        a, c = [x for x in a if x is not None], [x for x in c if x is not None]
        if not a and not c:
            continue
        per_signal.append({"signal": sid, "name": sig.name, "pillar": sig.pillar,
                           "coverage_acquired": round(len(a) / max(len(acq), 1), 2),
                           "coverage_control": round(len(c) / max(len(ctl), 1), 2),
                           "mean_acquired": _r(sum(a) / len(a)) if a else None,
                           "mean_control": _r(sum(c) / len(c)) if c else None,
                           "auc": _r(auc(a, c))})
    per_signal.sort(key=lambda s: abs((s["auc"] or 0.5) - 0.5), reverse=True)
    out["signals"] = per_signal
    out["warnings"] = warnings(out)
    return out


def warnings(s: dict) -> list[str]:
    w = []
    if s.get("incomplete"):
        w.append(f"{s['incomplete']} companies are left out because the Wayback Machine did not answer for them. "
                 "Run the same command again later: finished companies come from the cache.")
    if min(s["n_acquired"], s["n_control"]) < 20:
        w.append(f"Small sample ({s['n_acquired']} acquired, {s['n_control']} controls): treat the result as "
                 "directional. Aim for 50 of each.")
    if (s["median_coverage"] or 0) < 0.15:
        w.append(f"Thin evidence: the median company has only {s['median_coverage']:.0%} of signal weight "
                 "observed. Add SERPAPI_API_KEY for reviews and trends, or hand-entered sig_ columns.")
    if s["auc_coverage_only"] and s["auc_score"] and s["auc_coverage_only"] >= s["auc_score"] - 0.02 \
            and s["auc_coverage_only"] > 0.6:
        w.append("Data availability alone separates the groups about as well as the score does "
                 f"(coverage AUC {s['auc_coverage_only']} vs score AUC {s['auc_score']}). Bought companies may "
                 "simply be easier to find online; check the coverage-neutral AUC before claiming a result.")
    ci = s.get("auc_score_ci95")
    if ci and ci[0] <= 0.5 <= ci[1]:
        w.append(f"The 95% interval for AUC ({ci[0]} to {ci[1]}) includes 0.5, so this sample cannot rule "
                 "out that the score is no better than chance.")
    return w


def _r(x):
    return None if x is None else round(x, 3)


def _rr(t):
    return None if t is None else [round(t[0], 3), round(t[1], 3)]


def _median(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    m = len(xs) // 2
    return round(xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2, 3)


# ---------------------------------------------------------------- report
def verdict(s: dict) -> str:
    a = s["auc_score"]
    if a is None and s.get("incomplete"):
        return "Not finished: " + s["warnings"][0]
    if a is None:
        return "Not enough data: the deal set needs both acquired companies and controls."
    if s.get("distinct_scores") == 1 or (s.get("median_coverage") or 0) < 0.04:
        return ("Inconclusive: too little evidence was collected to judge the score "
                f"(median coverage {s.get('median_coverage') or 0:.0%}). This is not a 'no edge' result.")
    if a >= 0.7:
        v = "Strong: bought companies clearly outscored the controls."
    elif a >= 0.6:
        v = "Promising: bought companies tended to outscore the controls."
    elif a > 0.55:
        v = "Weak: a slight edge over chance."
    else:
        v = "No edge: on this sample the score does not separate bought companies from controls."
    return v


def report_md(results: list[Result], s: dict, *, lookback: int, thesis: str | None, created: str) -> str:
    L = []
    L.append(f"# Levi backtest\n\nRun {created} · look-back {lookback} months · thesis: {thesis or 'default weights'}\n")
    L.append(f"**{verdict(s)}**\n")
    if not s["n_acquired"] + s["n_control"]:
        return "\n".join(L)
    if s["auc_score"] is not None:
        ci = s.get("auc_score_ci95")
        L.append(f"- **AUC {s['auc_score']}**" + (f" (95% interval {ci[0]} to {ci[1]})" if ci else "")
                 + ": the chance a randomly picked bought company scored higher than a randomly picked control. "
                   "0.5 is a coin flip, 1.0 is perfect.")
    L.append(f"- **{s['acquired_flagged']} of {s['n_acquired']}** bought companies stood out {lookback} months "
             f"before their deal: they scored above 3 in 4 of the controls (score above {s['flag_bar']}).")
    if s.get("lift"):
        L.append(f"- The top quarter was {s['top_quartile_acquired_share']:.0%} bought companies against a base "
                 f"rate of {s['base_rate']:.0%}: **{s['lift']}x lift**.")
    if s.get("pairs"):
        L.append(f"- In {s['pairs']} matched pairs, the bought company outscored its control "
                 f"{s['pair_win_rate']:.0%} of the time.")
    L.append(f"- Median score: bought {s['median_score_acquired']}, controls {s['median_score_control']}. "
             f"Median evidence coverage {s['median_coverage']}.")
    L.append(f"- Coverage-neutral AUC {s['auc_raw']}; data-availability-only AUC {s['auc_coverage_only']}.\n")
    if s["warnings"]:
        L.append("## Caveats\n")
        L += [f"- {w}" for w in s["warnings"]]
        L.append("")
    L.append("## Which signals separated the groups\n")
    L.append("| Signal | Group | AUC | Mean, bought | Mean, controls | Coverage, bought / controls |")
    L.append("| --- | --- | --- | --- | --- | --- |")
    for x in s["signals"]:
        L.append(f"| {x['name']} | {x['pillar']} | {x['auc'] if x['auc'] is not None else '-'} | "
                 f"{x['mean_acquired'] if x['mean_acquired'] is not None else '-'} | "
                 f"{x['mean_control'] if x['mean_control'] is not None else '-'} | "
                 f"{x['coverage_acquired']:.0%} / {x['coverage_control']:.0%} |")
    L.append("\nMeans are normalised 0 to 1. A signal AUC far from 0.5 in either direction is informative; "
             "below 0.5 means controls scored higher on it.\n")
    L.append("## Every company\n")
    L.append("| Company | Outcome | Deal date | As of | Score | Coverage | Signals used |")
    L.append("| --- | --- | --- | --- | --- | --- | --- |")
    left_out = [r for r in results if r.notes.get("incomplete")]
    for r in sorted((r for r in results if not r.notes.get("incomplete")), key=lambda r: r.score, reverse=True):
        name = f"[{r.deal.name}]({r.deal.source_url})" if r.deal.source_url else r.deal.name
        L.append(f"| {name} | {r.deal.outcome} | {r.deal.event_date} | {r.as_of} | {r.score} | "
                 f"{r.coverage:.0%} | {', '.join(sorted(r.values)) or '-'} |")
    if left_out:
        L.append("\nLeft out, not collected yet: " + ", ".join(r.deal.name for r in left_out) + ".")
    L.append("\n## Method\n")
    L.append("Each company is scored only on evidence dated on or before its as-of date (deal date minus the "
             "look-back). Sources: Wayback Machine copies of the website and job board, Hacker News stories, "
             "Wikipedia creation date, Google Trends and Google reviews counted back to the as-of date. Signals "
             "that would come from an AI model are excluded because a model may already know the outcome.")
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- run
def run(deals: list[Deal], collector: PointInTime, *, lookback: int = 18, pillar_weights: dict | None = None,
        allow_ai_signals: bool = False, log=print) -> list[Result]:
    out = []
    for i, d in enumerate(deals, 1):
        as_of = d.as_of(lookback)
        ev, notes = collector.collect(d, as_of)
        r = score_deal(d, as_of, ev, pillar_weights, allow_ai_signals, notes)
        if notes.get("incomplete"):
            log(f"[{i}/{len(deals)}] {d.outcome:8} {d.name}: left out for now ({notes['incomplete']})")
            out.append(r)
            continue
        log(f"[{i}/{len(deals)}] {d.outcome:8} {d.name}: score {r.score}, coverage {r.coverage:.0%}, "
            f"{len(r.values)} signals as of {as_of}")
        out.append(r)
    return out


def save(results: list[Result], s: dict, out_dir: str | Path, *, lookback: int, thesis: str | None) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    created = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    md = out_dir / "backtest_report.md"
    js = out_dir / "backtest_results.json"
    md.write_text(report_md(results, s, lookback=lookback, thesis=thesis, created=created))
    js.write_text(json.dumps({
        "created": created, "lookback_months": lookback, "thesis": thesis, "summary": s,
        "companies": [{"name": r.deal.name, "outcome": r.deal.outcome, "event_date": str(r.deal.event_date),
                       "as_of": str(r.as_of), "score": r.score, "raw": r.raw, "coverage": r.coverage,
                       "values": r.values, "dropped": r.dropped, "notes": r.notes,
                       "source_url": r.deal.source_url} for r in results],
    }, indent=2, default=str))
    return md, js
