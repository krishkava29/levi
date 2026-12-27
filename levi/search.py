"""Find, filter and sort tracked companies. One definition for the board, saved views, alerts and exports."""
from __future__ import annotations

import json
import time

from . import directory, reader, results, taste
from .intel import AVOID, KINDS

NUMBERS = ("min_alpha", "min_score", "min_evidence", "min_revenue", "max_revenue")
LISTS = ("status", "state", "thesis", "tag", "ownership")
FLAGS = ("hide_crm", "hide_sold", "has_memo", "owned")
SORTS = ("alpha", "score", "coverage", "revenue", "name", "added", "fit")
OWNERSHIP = {"founder": "Founder or family", "backed": "Investor or corporate owned", "unknown": "Not known"}


def clean(f: dict) -> dict:
    """Keep only filters Levi knows, in the right type. Raises ValueError with words a person can act on."""
    out: dict = {}
    if str(f.get("q") or "").strip():
        out["q"] = str(f["q"]).strip()[:200]
    for k in NUMBERS:
        if f.get(k) not in (None, ""):
            try:
                out[k] = float(f[k])
            except (TypeError, ValueError):
                raise ValueError(f"{k.replace('_', ' ')} must be a number") from None
            if out[k] != out[k] or abs(out[k]) > 1e15:
                raise ValueError(f"{k.replace('_', ' ')} must be a number")
    for k in LISTS:
        v = f.get(k)
        v = v.split("|") if isinstance(v, str) else v if isinstance(v, list) else []
        v = [str(x)[:120] for x in v if str(x).strip()][:50]
        if v:
            out[k] = v
    for k in FLAGS:
        if str(f.get(k) or "").lower() in ("1", "true"):
            out[k] = True
    if f.get("assignee") not in (None, ""):
        out["assignee"] = "none" if f["assignee"] == "none" else int(f["assignee"])
    if f.get("sort") in SORTS:
        out["sort"] = f["sort"]
    if f.get("dir") in ("asc", "desc"):
        out["dir"] = f["dir"]
    return out


def rows(levi) -> list[dict]:
    """Every scored company with what the board shows. Do not change the rows: others are reading them."""
    return levi.db.remember("board", lambda: _rows(levi))


def _rows(levi) -> list[dict]:
    """A handful of queries however many companies there are."""
    db, crm = levi.db, levi.db.known_matcher()
    sig: dict = {}
    for name in ("_financials", "_owner", "_memo", "_site", "founder_owned"):  # MAX(ts) makes SQLite take raw and value from that same row
        for r in db.conn.execute("SELECT company_id, value, raw, MAX(ts) FROM snapshots WHERE signal=? GROUP BY company_id", (name,)):
            sig.setdefault(r["company_id"], {})[name] = r["value"] if name == "founder_owned" else reader.load(r["raw"]) if name == "_site" else json.loads(r["raw"])
    tags: dict = {}
    for r in db.conn.execute("SELECT company_id, tag FROM tags ORDER BY tag"):
        tags.setdefault(r["company_id"], []).append(r["tag"])
    warn: dict = {}
    for e in db.events(since=time.time() - 180 * 86400):
        if e["kind"] in AVOID:
            warn.setdefault(e["company_id"], KINDS[e["kind"]][0])
    who = {u["id"]: u["name"] for u in db.all("SELECT id, name FROM users")}
    out, said = [], results.latest(db)
    for r in db.leaderboard(limit=1_000_000):
        s = sig.get(r["id"], {})
        fin, sale, founder = s.get("_financials") or {}, (s.get("_owner") or {}).get("verdict"), s.get("founder_owned")
        proof = ((s.get("_owner") or {}).get("evidence") or [{}])[0]
        profile = json.loads(r["profile"] or "{}")
        plan, look = profile.get("plan"), reader.look(profile, s.get("_site")) or (None, None)
        out.append({
            "id": r["id"], "name": r["name"], "website": r["website"], "city": r["city"], "state": r["state"], "category": r["category"],
            "thesis": r["thesis"], "status": r["status"], "alpha": r["alpha"], "score": r["score"], "coverage": r["coverage"],
            "rev_low": fin.get("low"), "rev_mid": fin.get("mid"), "rev_high": fin.get("high"), "rev_confidence": fin.get("confidence"),
            "ownership": "founder" if founder == 1 else "backed" if founder == 0 else "unknown", "ownership_text": r["ownership"],
            "sold": sale == "sold", "maybe_sold": sale == "possible", "sale_url": proof.get("url") or None, "sale_buyer": proof.get("buyer"),
            "warning": "Already sold" if sale == "sold" else "Possibly sold" if sale == "possible" else warn.get(r["id"]) or ("Look first" if look[0] else None),
            "look": look[0], "look_url": look[1], "plan": plan if plan and plan.get("now") else None,
            "in_crm": crm(r["name"], r["website"]), "tags": tags.get(r["id"], []), "has_memo": bool(s.get("_memo")),
            "assignee": r["assignee"], "assignee_name": who.get(r["assignee"]), "added": r["first_seen"],
            "reasons": json.loads(r["card"]).get("reasons", [])[:3], "site": s.get("_site"), "owned": bool(r["owned"]), "no_contact": bool(r["no_contact"]),
            "result": said.get(r["id"]), "trade": _trade(r), "fit": None, "fit_why": []})
    model = db.remember("taste", lambda: taste.learn(db, out))
    if model["active"]:
        for r in out:
            points, r["fit_why"] = taste.fit(model, r)
            r["fit"] = round(max(0, min(100, r["alpha"] + points)), 1)
    return out


def _trade(r: dict) -> str | None:
    """The industry in the directory's words when it came from there, else what someone wrote down."""
    code = ((json.loads(r["profile"] or "{}").get("directory") or {}).get("naics") or "")[:4]
    return (directory.industry(code) or {}).get("title") if code else " ".join((r["category"] or "").lower().split())[:60] or None


def matches(r: dict, f: dict) -> bool:
    if f.get("q"):
        text = " ".join(str(r[k] or "") for k in ("name", "website", "category", "city", "state")).lower() + " " + " ".join(r["tags"]).lower()
        if not all(w in text for w in f["q"].lower().split()):
            return False
    lo, hi = f.get("min_revenue"), f.get("max_revenue")
    if (lo is not None or hi is not None) and r["rev_mid"] is None:
        return False
    if f.get("assignee") is not None and (r["assignee"] or "none") != f["assignee"]:
        return False
    return not (
        ("status" in f and r["status"] not in f["status"]) or ("state" in f and r["state"] not in f["state"])
        or ("thesis" in f and r["thesis"] not in f["thesis"]) or ("ownership" in f and r["ownership"] not in f["ownership"])
        or ("tag" in f and not set(f["tag"]) & set(r["tags"]))
        or r["alpha"] < f.get("min_alpha", -1) or r["score"] < f.get("min_score", -1) or r["coverage"] * 100 < f.get("min_evidence", -1)
        or (lo is not None and r["rev_mid"] < lo) or (hi is not None and r["rev_mid"] > hi)
        or (f.get("hide_crm") and r["in_crm"]) or (f.get("hide_sold") and r["sold"]) or (f.get("has_memo") and not r["has_memo"]))


def find(levi, f: dict, everything: list[dict] | None = None) -> list[dict]:
    """Companies you passed on stay out unless you ask for them by status; companies you own stay out unless you ask for those."""
    key = {"revenue": "rev_mid"}.get(f.get("sort"), f.get("sort") or "alpha")
    down = f.get("dir", "asc" if key == "name" else "desc") == "desc"
    hit = [r for r in (rows(levi) if everything is None else everything) if r["owned"] == bool(f.get("owned")) and (r["status"] != "passed" or "status" in f or f.get("owned")) and matches(r, f)]
    known = sorted((r for r in hit if r[key] is not None), key=lambda r: r[key].lower() if key == "name" else r[key], reverse=down)
    return known + [r for r in hit if r[key] is None]  # unknown is last whichever way you sort


def facets(everything: list[dict]) -> dict:
    def count(values):
        n: dict = {}
        for v in values:
            if v:
                n[v] = n.get(v, 0) + 1
        return [{"value": k, "n": n[k]} for k in sorted(n, key=str.lower)]
    return {"thesis": count(r["thesis"] for r in everything), "state": count(r["state"] for r in everything),
            "status": count(r["status"] for r in everything), "tag": count(t for r in everything for t in r["tags"]),
            "ownership": [{"value": k, "label": v, "n": sum(r["ownership"] == k for r in everything)} for k, v in OWNERSHIP.items()]}
