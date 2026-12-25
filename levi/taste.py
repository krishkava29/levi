"""Learn what this firm likes from what it passed on and what it contacted. No AI: counts, with every rule in plain words.

It stays off until there are enough decisions AND it can tell them apart: each decision is predicted from all the others, and the
prediction must beat chance clearly. It moves a company up or down by at most 15 points beside its alpha, which never changes."""
from __future__ import annotations

import json
import math
import time

YES = ("contacted", "pipeline")
# reason -> (what the person reads, which feature it teaches; "all" = every feature, None = nothing about taste)
REASONS = {"too_small": ("Too small", "size"), "too_big": ("Too big", "size"), "trade": ("Wrong trade", "trade"), "place": ("Wrong place", "state"),
           "owned": ("Not independent", "ownership"), "reputation": ("Bad reputation", None), "not_for_sale": ("Not for sale", None),
           "timing": ("Bad timing", None), "other": ("Something else", "all")}
FEATURES = {"trade": "trade", "state": "state", "size": "size", "ownership": "ownership", "family": "family", "age": "age", "sites": "locations"}
LEAST, LEAST_EACH, MOST = 30, 8, 15.0
BANDS = ((2e6, "under $2M"), (5e6, "$2M to $5M"), (15e6, "$5M to $15M"), (50e6, "$15M to $50M"), (float("inf"), "over $50M"))
SAID = {"founder": "founder or family owned", "backed": "investor or corporate owned"}


def features(r: dict) -> dict:
    """What a decision can teach about. Unknown things teach nothing, so they are left out."""
    out = {}
    if r.get("trade"):
        out["trade"] = r["trade"]
    if r["state"]:
        out["state"] = "in " + r["state"]
    if r["rev_mid"]:
        out["size"] = "revenue " + next(t for top, t in BANDS if r["rev_mid"] < top)
    if r["ownership"] in SAID:
        out["ownership"] = SAID[r["ownership"]]
    if r["site"]:
        have = {f["kind"]: f["value"] for f in r["site"]["facts"]}
        out["family"] = "website says family or locally owned" if "family" in have else "website does not say family owned"
        out["sites"] = "several locations" if "locations" in have else "one location"
        if have.get("since"):
            out["age"] = "25 years old or more" if time.gmtime().tm_year - have["since"] >= 25 else "under 25 years old"
    return out


def lessons(db, rows: dict[int, dict]) -> list[tuple[bool, dict, int]]:
    """[(yes?, the features this decision teaches, company)]: the latest decision for each company that is still tracked."""
    latest = {d["company_id"]: d for d in db.all("SELECT * FROM decisions ORDER BY ts, id")}
    out = []
    for cid, d in latest.items():
        r = rows.get(cid)
        if not r or d["status"] not in YES + ("passed",):
            continue  # moved back to new or watching: undecided
        teach = [REASONS[x][1] for x in json.loads(d["reasons"] or "[]") if x in REASONS] or ["all"]
        f = features(r)
        if d["status"] == "passed" and "all" not in teach:
            f = {k: v for k, v in f.items() if k in teach}
        if f:
            out.append((d["status"] in YES, f, cid))
    return out


def _count(items) -> dict:
    n: dict = {}
    for yes, f, _ in items:
        for k, v in f.items():
            n.setdefault(k, {}).setdefault(v, [0, 0])[0 if yes else 1] += 1
    return n


def _weight(n: dict, k: str, v: str, less: tuple | None = None) -> float:
    """Log-odds of yes for this value, pulled towards zero while there are few examples. less = (yes?, features): leave that one out."""
    seen = n.get(k) or {}
    y, no = seen.get(v, (0, 0))
    Y, N = sum(a for a, _ in seen.values()), sum(b for _, b in seen.values())
    if less and less[1].get(k) == v:
        y, Y, no, N = (y - 1, Y - 1, no, N) if less[0] else (y, Y, no - 1, N - 1)
    elif less and k in less[1]:
        Y, N = (Y - 1, N) if less[0] else (Y, N - 1)
    if not Y or not N or y + no == 0:
        return 0.0
    p = Y / (Y + N)
    return math.log((y + 3 * p) / (no + 3 * (1 - p))) - math.log(p / (1 - p))


def _auc(pairs: list[tuple[bool, float]]) -> float | None:
    yes, no = [s for y, s in pairs if y], [s for y, s in pairs if not y]
    if not yes or not no:
        return None
    return sum((a > b) + .5 * (a == b) for a in yes for b in no) / (len(yes) * len(no))


def check(items) -> float | None:
    n = _count(items)
    return _auc([(yes, sum(_weight(n, k, v, (yes, f)) for k, v in f.items())) for yes, f, _ in items])


def bar(yes: int, no: int) -> float:
    """How well it must tell decisions apart. Higher with few decisions, where luck looks like a pattern: tried on random decisions,
    it switches on by mistake about 1 time in 25 (tools/check_taste.py)."""
    return round(max(.6, .5 + 2.2 * math.sqrt((yes + no + 1) / (12 * yes * no))), 2)


def learn(db, rows: list[dict]) -> dict:
    items = lessons(db, {r["id"]: r for r in rows})
    yes = sum(y for y, _, _ in items)
    out = {"on": db.pref("taste", True), "yes": yes, "no": len(items) - yes, "needed": LEAST, "needed_each": LEAST_EACH, "bar": None, "auc": None,
           "active": False, "why": "", "counts": {}}
    if len(items) < LEAST or min(yes, len(items) - yes) < LEAST_EACH:
        out["why"] = "not enough decisions yet"
        return out
    out["auc"], out["bar"] = round(check(items), 2), bar(yes, len(items) - yes)
    if out["auc"] < out["bar"]:
        out["why"] = "your decisions show no clear pattern in what Levi knows about these companies"
    elif not out["on"]:
        out["why"] = "turned off"
    else:
        out |= {"active": True, "counts": _count(items)}
    return out


def fit(model: dict, r: dict) -> tuple[float, list[str]] | None:
    """(points up or down, why) for one company."""
    if not model["active"]:
        return None
    parts = [(5 * _weight(model["counts"], k, v), v) for k, v in features(r).items()]
    pts = max(-MOST, min(MOST, sum(p for p, _ in parts)))
    told = sorted((x for x in parts if abs(x[0]) >= 1), key=lambda x: -abs(x[0]))[:3]
    return round(pts, 1), [f"{'+' if p > 0 else '−'}{abs(p):.0f} {v}" for p, v in told]


def rules(model: dict) -> list[dict]:
    out = [{"what": v, "about": FEATURES[k], "points": round(5 * _weight(model["counts"], k, v), 1), "yes": y, "no": no}
           for k, seen in model["counts"].items() for v, (y, no) in seen.items() if y + no >= 3]
    return sorted((r for r in out if abs(r["points"]) >= 1), key=lambda r: -abs(r["points"]))[:14]


def summary(levi) -> dict:
    """What was learned, and how the top of the list differs from plain alpha."""
    from . import search
    rows = search.rows(levi)
    model = levi.db.remember("taste", lambda: learn(levi.db, rows))
    out = {k: v for k, v in model.items() if k != "counts"} | {"rules": [], "moves": [], "reasons": {k: v[0] for k, v in REASONS.items()}}
    if model["active"]:
        out["rules"] = rules(model)
        todo = [r for r in rows if r["status"] in ("new", "watching") and not r["owned"]]
        was = {r["id"]: i for i, r in enumerate(sorted(todo, key=lambda r: -r["alpha"]), 1)}
        now = sorted(todo, key=lambda r: -r["fit"])[:15]
        out["moves"] = [{"id": r["id"], "name": r["name"], "was": was[r["id"]], "now": i, "alpha": r["alpha"], "fit": r["fit"], "why": r["fit_why"]}
                        for i, r in enumerate(now, 1)]
    return out


def to_text(s: dict) -> str:
    L = [f"{s['yes'] + s['no']} decisions to learn from: {s['yes']} contacted, {s['no']} passed on."]
    if not s["active"]:
        need = f" Levi starts at {s['needed']}, with at least {s['needed_each']} of each." if s["why"].startswith("not enough") else ""
        return L[0] + f" Not used: {s['why']}.{need}" + (f" (Told apart {s['auc']:.0%} of pairs; {s['bar']:.0%} is needed.)" if s["auc"] is not None else "")
    L.append(f"Predicting each decision from the others puts the right one first {s['auc']:.0%} of the time (50% is chance).")
    L += ["", "What moves a company:"] + [f"  {r['points']:+5.1f}  {r['what']} ({r['yes']} contacted, {r['no']} passed)" for r in s["rules"]]
    L += ["", "The top of your list now (place by alpha alone):"]
    L += [f"  {m['now']:>2} ({m['was']})  {m['name']}  {m['fit']} for you, alpha {m['alpha']}  {', '.join(m['why'])}" for m in s["moves"]]
    return "\n".join(L)
