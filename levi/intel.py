"""Tells: turning collected facts into dated events a partner would act on. Zero tokens.

An event is something that *happened* - a first finance hire, a headline about a sale process, a burst of
reviews at one location. Events never change a score by themselves: a headline rule can misread, so Levi
shows the headline with its link and lets a person decide.
"""
from __future__ import annotations

import calendar
import re
import statistics
import time

DAY = 86400

# kind -> (label, what it means for the fund). Order is the order digests show them in.
KINDS = {
    "sale_process": ("Possible sale process", "check now: an auction may be starting"),
    "sold": ("May have been bought", "confirm, then pass"),
    "raised": ("Raised outside money", "ownership may have changed"),
    "finance_hire": ("Hiring a finance lead", "often comes before a transaction: call now"),
    "trouble": ("Possible trouble", "read before calling"),
    "acquirer": ("Buying other companies", "already running a roll-up"),
    "leadership": ("Leadership change", "a natural reason to reach out"),
    "expansion": ("Expanding", "a natural reason to reach out"),
    "hiring_jump": ("Hiring jump", "scaling up"),
    "new_location": ("New location on Google", "scaling up"),
    "review_spike": ("Unusual burst of reviews", "real demand or solicited reviews: read them"),
    "fdd_renewed": ("Franchise registration renewed", "a new filing with fresh numbers is out"),
    "fdd": ("Franchise filing read", "real franchisor numbers on file"),
}
AVOID = {"sale_process", "sold", "raised"}

_BUY = r"(?:acquires?|acquired|buys?|bought|purchases|to acquire|takes over|snaps up)"
_RULES = [  # {me} is the company; first match wins
    ("sold", r"{me}[^;:|]{{0,40}}\b(?:acquired by|sold to|bought by|purchased by|joins forces with|agrees to be acquired)\b"),
    ("sold", r"\b" + _BUY + r"\b[^;:|]{{0,40}}{me}"),
    ("sold", r"\b(?:majority|controlling|minority) (?:stake|investment|interest) in {me}"),
    ("sale_process", r"\b(?:explor\w+|consider\w+|weigh\w+|seek\w*)\b.{{0,25}}\b(?:sale|buyers?|strategic alternatives|strategic options)\b"),
    ("sale_process", r"\b(?:strategic alternatives|up for sale|puts? itself up for sale|hires? .{{0,30}}(?:bank(?:er)?s?|advis[eo]rs?) .{{0,20}}sale)\b"),
    ("raised", r"\b(?:series [a-e]|funding round|growth investment|raises? \$|raised \$|secures? \$|lands? \$|closes? \$)"),
    ("raised", r"\binvest(?:s|ment|ed)\b.{{0,30}}\b(?:in|from)\b.{{0,30}}(?:{me}|capital|partners|equity)"),
    ("trouble", r"\b(?:lawsuits?|sued|sues|recalls?|bankruptcy|chapter 11|class action|warning letter|data breach|layoffs?)\b"),
    ("acquirer", r"{me}.{{0,20}}\b" + _BUY + r"\b"),
    ("leadership", r"\b(?:names?|appoints?|hires?|promotes?|welcomes?|taps?)\b.{{0,60}}\b(?:ceo|cfo|coo|chief|president)\b"),
    ("expansion", r"\b(?:opens?|opening|opened|expands?|expansion|expanding|new locations?|coming to|breaks ground|"
                  r"franchise agreement|launches (?:in|at)|now (?:in|at|available))\b"),
]


def classify_headline(title: str, company: str) -> str | None:
    me = r"\b" + r"\W+".join(re.escape(w) for w in re.findall(r"\w+", company)) + r"\b"
    for kind, pat in _RULES:
        if re.search(pat.format(me=me), title, re.I):
            return kind
    return None


def window(h: list[tuple], days: int = 120, min_days: int = 7):
    """(baseline, latest) for a growth rate: the oldest reading inside the window, at least a week old."""
    if len(h) < 2:
        return None
    last = h[-1]
    past = [p for p in h[:-1] if min_days * DAY <= last[0] - p[0] <= days * DAY]
    return (past[0], last) if past else None


def review_velocity(sweeps: list[tuple[float, dict]]) -> float | None:
    """New reviews a month, counting only locations present in both sweeps. Google's search does not return
    the same twenty places every time, so brand totals jump when nothing happened."""
    w = window(sweeps)
    if not w:
        return None
    (t0, a), (t1, b) = w
    both = a.keys() & b.keys()
    if not both:
        return None
    return round(sum(max(0, b[p]["reviews"] - a[p]["reviews"]) for p in both) / ((t1 - t0) / DAY) * 30, 2)


def review_spikes(sweeps: list[tuple[float, dict]]) -> list[dict]:
    """Locations whose latest pace is more than 5x their own earlier pace (three sweeps needed)."""
    if len(sweeps) < 3:
        return []
    out = []
    for pid, last in sweeps[-1][1].items():
        pts = [(t, s[pid]["reviews"]) for t, s in sweeps if pid in s]
        rates = [(n1 - n0) / ((t1 - t0) / DAY) * 30 for (t0, n0), (t1, n1) in zip(pts, pts[1:]) if t1 - t0 >= 5 * DAY]
        if len(rates) < 2:
            continue
        usual = max(statistics.median(rates[:-1]), 1.0)
        if rates[-1] >= 30 and rates[-1] > 5 * usual:
            out.append({"address": last["address"], "now": round(rates[-1]), "usual": round(usual)})
    return out


def _when(yyyymmdd: str) -> float | None:
    try:
        return float(calendar.timegm(time.strptime(yyyymmdd, "%Y%m%d")))
    except (ValueError, TypeError):
        return None


def detect(db, cid: int, raw: dict) -> None:
    """Record what this sweep shows that earlier ones did not."""
    name = db.company(cid)["name"]
    month = time.strftime("%Y-%m")

    for a in (raw.get("news") or {}).get("articles", []):
        kind = classify_headline(a["title"], name)
        if kind:
            db.add_event(cid, kind, a["title"], a.get("url"), ts=_when(a.get("date")))

    fin = (raw.get("jobs") or {}).get("finance_roles") or []
    if fin:
        db.add_event(cid, "finance_hire", f"Open role: {fin[0]}", key=fin[0].lower())

    roles = window(db.history(cid, "open_roles", "free"))
    if roles:
        (_, was), (_, now) = roles
        if now - was >= 5 and now >= 1.5 * was:
            db.add_event(cid, "hiring_jump", f"Open roles went from {was:.0f} to {now:.0f}", key=month)

    sweeps = db.place_sweeps(cid)
    # only trust a "new" location when the search was not cut off, otherwise it may just have been out of view
    if len(sweeps) >= 2 and not raw.get("places", {}).get("truncated") and all(len(s) < 20 for _, s in sweeps):
        before = set().union(*(s.keys() for _, s in sweeps[:-1]))
        for pid, p in sweeps[-1][1].items():
            if pid not in before:
                db.add_event(cid, "new_location", f"First seen at {p['address']}", key=pid)
    for s in review_spikes(sweeps):
        db.add_event(cid, "review_spike", f"{s['address']}: about {s['now']} reviews a month, usually {s['usual']}",
                     key=f"{s['address']}{month}")
