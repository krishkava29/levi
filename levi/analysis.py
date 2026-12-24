"""Zero-token analysis over what Levi already holds: why a score is what it is, what to find out next,
which companies look alike, and which would bolt on to a platform."""
from __future__ import annotations

import heapq
import json
import math
import re
from collections import Counter

from .scoring import DEFAULT_PILLAR_WEIGHTS, score
from .signals import BY_ID, PILLARS


def signal_values(levi, cid: int) -> dict:
    """The exact inputs the scorer uses, including the ones derived from the revenue estimate."""
    return levi.score_inputs(cid)


# ---------------------------------------------------------------- explain
def explain(levi, cid: int, top: int = 6) -> dict:
    """Two questions a partner asks: why this score, and what would change my mind?

    'Impact' is the alpha the company would lose or gain if that signal were unknown. 'Next' ranks missing
    signals by how far the answer could move alpha, so research time goes where it matters."""
    row = levi.db.company(cid)
    pw = levi._thesis_for(row).get("pillar_weights")
    vals = signal_values(levi, cid)
    base = score(vals, pw)
    impact = []
    for sid, n, _ in base.contributions:
        without = score({k: v for k, v in vals.items() if k != sid}, pw).alpha
        impact.append({"signal": sid, "name": BY_ID[sid].name, "pillar": BY_ID[sid].pillar, "value": vals[sid],
                       "strength": n, "impact": round(base.alpha - without, 1)})
    nxt = []
    for sid in base.missing:
        s = BY_ID[sid]
        good, bad = (True, False) if s.norm == "bool" else (s.hi, s.lo) if s.higher_is_better else (s.lo, s.hi)
        hi, lo = score(vals | {sid: good}, pw).alpha, score(vals | {sid: bad}, pw).alpha
        nxt.append({"signal": sid, "name": s.name, "swing": round(hi - lo, 1), "if_good": hi, "if_bad": lo,
                    "how": s.how, "tier": s.tier})
    impact.sort(key=lambda x: -x["impact"])
    nxt.sort(key=lambda x: -x["swing"])
    return {"name": row["name"], "score": base.score, "alpha": base.alpha, "coverage": base.coverage,
            "helping": [i for i in impact if i["impact"] > 0][:top],
            "hurting": [i for i in reversed(impact) if i["impact"] < 0][:top], "next": nxt[:top]}


def explain_md(e: dict) -> str:
    L = [f"# {e['name']}: alpha {e['alpha']}, score {e['score']} (evidence coverage {e['coverage']:.0%})", ""]
    for key, title in (("helping", "Helping"), ("hurting", "Hurting")):
        if e[key]:
            L += [f"## {title}", ""] + [f"- {i['impact']:+.1f}  {i['name']} ({_v(i['value'])})" for i in e[key]] + [""]
    L += ["## What to find out next", ""]
    L += [f"- {n['name']}: alpha {n['if_bad']} to {n['if_good']} depending on the answer. {n['how']}" for n in e["next"]]
    return "\n".join(L)


def _v(v) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    return f"{v:,.2f}".rstrip("0").rstrip(".") if isinstance(v, (int, float)) else str(v)


# ---------------------------------------------------------------- compare
def compare(levi, cids: list[int]) -> dict:
    ds = [levi.dossier(c) for c in cids]
    rows: list[tuple] = [("Levi Alpha", [(d["score"] or {}).get("levi_alpha") for d in ds]),
                         ("Levi Score", [(d["score"] or {}).get("levi_score") for d in ds]),
                         ("Evidence coverage", [(d["score"] or {}).get("coverage") for d in ds])]
    rows += [(PILLARS[p].split(" - ")[0], [((d["score"] or {}).get("pillars") or {}).get(p) for d in ds]) for p in PILLARS]
    rows += [("Revenue estimate, low", [(d["financials"] or {}).get("low") for d in ds]),
             ("Revenue estimate, high", [(d["financials"] or {}).get("high") for d in ds]),
             ("Revenue confidence", [(d["financials"] or {}).get("confidence") for d in ds]),
             ("Ownership", [d["company"]["ownership"] for d in ds]), ("Status", [d["company"]["status"] for d in ds])]
    return {"names": [d["company"]["name"] for d in ds], "rows": rows}


def compare_md(c: dict) -> str:
    from .financials import fmt_usd

    def f(label, v):
        if v is None:
            return "n/a"
        if label.startswith("Revenue estimate"):
            return fmt_usd(v)
        return f"{v:.0%}" if label in ("Evidence coverage", "Revenue confidence") else str(v)
    L = ["| | " + " | ".join(c["names"]) + " |", "|---" * (len(c["names"]) + 1) + "|"]
    return "\n".join(L + [f"| {k} | " + " | ".join(f(k, v) for v in vs) + " |" for k, vs in c["rows"]])


# ---------------------------------------------------------------- similarity
STOP = set("a an and are as at be by for from has have in into is it its of on or our that the their they this to was we "
           "were will with you your us all more can new company companies business brand best get now one not no inc llc "
           "shop home contact about cart menu sign login skip content".split())
# deal vocabulary describes our interest in a company, not what the company does
STOP |= set("platform franchise franchisor franchisee franchising growth equity minority majority recap buyout roll-up "
            "rollup add-on buy-and-build buy-out unit units category founder founder-owned bootstrapped independent vertical "
            "saas sponsor investor capital revenue market brand-led national regional leader leading fast fastest-growing "
            "fast-growing list inc. default service feature founder-led upside expansion acquisition proven multi-site "
            "multi-unit concept chain location ranked year million owner family still high strong early first".split())
# business models that name a trade; 'franchisor' or 'dtc_consumer' say nothing about what is sold
TRADES = {"med_spa", "dental", "veterinary", "fitness", "car_wash", "beauty"}


def _words(row: dict) -> Counter:
    prof = json.loads(row["profile"] or "{}")
    enr = prof.get("enrichment") or {}
    text = " ".join(str(x) for x in [
        (row["category"] or "") + " ", (row["category"] or "") + " ", (row["category"] or "") + " ",  # what it does counts most
        (row["model"] or "").replace("_", " "), prof.get("discovery_why"), prof.get("pe_angle"), prof.get("buzz"),
        " ".join(enr.get("talking_points") or []), (prof.get("site_text") or "")[:1200]] if x)
    ws = [w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w for w in re.findall(r"[a-z][a-z\-]{2,}", text.lower())]
    return Counter(w for w in ws if w not in STOP)


def _tfidf(rows: list[dict]) -> dict[int, dict]:
    docs = {r["id"]: _words(r) for r in rows}
    df = Counter(w for d in docs.values() for w in d)
    n = len(docs)
    out = {}
    for i, d in docs.items():
        v = {w: (1 + math.log(c)) * math.log((1 + n) / (1 + df[w])) for w, c in d.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        out[i] = {w: x / norm for w, x in v.items()}
    return out


def _profile_match(a: dict, b: dict) -> float | None:
    """How alike two signal profiles are, over the signals both have (at least four)."""
    both = [s for s in BY_ID if a.get(s) is not None and b.get(s) is not None]
    pairs = [(BY_ID[s].normalise(a[s]), BY_ID[s].normalise(b[s])) for s in both]
    pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
    return 1 - sum(abs(x - y) for x, y in pairs) / len(pairs) if len(pairs) >= 4 else None


def similar(levi, cid: int, limit: int = 10) -> list[dict]:
    def build():
        rows = [dict(r) for r in levi.db.companies()]
        return rows, _tfidf(rows), {}
    rows, vec, vals = levi.db.remember("similar", build)
    me = next(r for r in rows if r["id"] == cid)
    mine = signal_values(levi, cid)
    alpha = levi.db.scores_at(float("inf"))
    near, out, best = [], [], []  # best: the top similarities so far, lowest first
    for i, r in enumerate(rows):
        if r["id"] == cid:
            continue
        shared = {w: x * vec[r["id"]][w] for w, x in vec[cid].items() if w in vec[r["id"]]}
        text = sum(shared.values())
        model = 1.0 if r["model"] and r["model"] == me["model"] else 0.0
        near.append((0.6 * text + 0.2 * model, i, r, shared, text, model))
    near.sort(key=lambda x: (-x[0], x[1]))
    for base, i, r, shared, text, model in near:
        if len(best) == limit and base + 0.2 < best[0] - 0.001:
            break  # even a perfect signal match could not lift this one, or any after it, into the list
        if r["id"] not in vals:
            vals[r["id"]] = signal_values(levi, r["id"])
        prof = _profile_match(mine, vals[r["id"]])
        sim = base + 0.2 * (prof if prof is not None else 0.5)
        (heapq.heappush if len(best) < limit else heapq.heappushpop)(best, sim)
        why = [w for w, _ in sorted(shared.items(), key=lambda kv: -kv[1])[:4]]
        out.append((round(sim, 3), i, {"id": r["id"], "name": r["name"], "similarity": round(sim, 3), "alpha": alpha.get(r["id"]),
                    "category": r["category"], "status": r["status"], "same_model": bool(model), "text": round(text, 3), "shared_words": why}))
    return [x[2] for x in sorted(out, key=lambda x: (-x[0], x[1]))[:limit]]


# ---------------------------------------------------------------- add-ons for a platform
_ADJ = {k: v.split() for k, v in (p.split(":") for p in (
    "AL:FL GA MS TN|AK:|AZ:CA CO NM NV UT|AR:LA MO MS OK TN TX|CA:AZ NV OR|CO:AZ KS NE NM OK UT WY|CT:MA NY RI|"
    "DE:MD NJ PA|DC:MD VA|FL:AL GA|GA:AL FL NC SC TN|HI:|ID:MT NV OR UT WA WY|IL:IA IN KY MO WI|IN:IL KY MI OH|"
    "IA:IL MN MO NE SD WI|KS:CO MO NE OK|KY:IL IN MO OH TN VA WV|LA:AR MS TX|ME:NH|MD:DC DE PA VA WV|MA:CT NH NY RI VT|"
    "MI:IN OH WI|MN:IA ND SD WI|MS:AL AR LA TN|MO:AR IA IL KS KY NE OK TN|MT:ID ND SD WY|NE:CO IA KS MO SD WY|"
    "NV:AZ CA ID OR UT|NH:MA ME VT|NJ:DE NY PA|NM:AZ CO OK TX UT|NY:CT MA NJ PA VT|NC:GA SC TN VA|ND:MN MT SD|"
    "OH:IN KY MI PA WV|OK:AR CO KS MO NM TX|OR:CA ID NV WA|PA:DE MD NJ NY OH WV|RI:CT MA|SC:GA NC|SD:IA MN MT ND NE WY|"
    "TN:AL AR GA KY MO MS NC VA|TX:AR LA NM OK|UT:AZ CO ID NM NV WY|VT:MA NH NY|VA:DC KY MD NC TN WV|WA:ID OR|"
    "WV:KY MD OH PA VA|WI:IA IL MI MN|WY:CO ID MT NE SD UT").split("|"))}


def proximity(a: str | None, b: str | None) -> float | None:
    if not a or not b:
        return None
    a, b = a.strip().upper(), b.strip().upper()
    return 1.0 if a == b else 0.6 if b in _ADJ.get(a, ()) else 0.2


def addons(levi, cid: int, limit: int = 10) -> list[dict]:
    """Rank tracked companies as bolt-ons to a platform: same trade, nearby, smaller, and open to a deal.

    Trade is a gate, not a preference: a coffee chain next door is not an add-on for a kennel, so an empty
    list is a possible and useful answer (it means: go and discover some)."""
    plat = levi.db.company(cid)
    plat_rev = (levi.db.latest_signals(cid).get("_financials") or {}).get("mid")
    out = []
    for s in similar(levi, cid, limit=100_000):
        r = levi.db.company(s["id"])
        sig = levi.db.latest_signals(s["id"])
        rev = (sig.get("_financials") or {}).get("mid")
        trade = max(min(1.0, s["text"] / 0.3), 0.8 if s["same_model"] and r["model"] in TRADES else 0.0)
        if trade < 0.3 or r["status"] == "passed" or sig.get("founder_owned") == 0:
            continue
        near = proximity(plat["state"], r["state"])
        size = None if not rev or not plat_rev else 1.0 if rev <= 0.5 * plat_rev else 0.5 if rev <= plat_rev else 0.0
        parts = {"same trade": (trade, 0.45), "geography": (near, 0.25),
                 "size": (size, 0.15), "alpha": ((s["alpha"] or 0) / 100, 0.15)}
        known = [(v, w) for v, w in parts.values() if v is not None]
        fit = sum(v * w for v, w in known) / sum(w for _, w in known)
        why = ["shares: " + ", ".join(s["shared_words"][:3]) if s["shared_words"] else "same trade"]
        why += [{1.0: "same state", 0.6: "neighbouring state", 0.2: "different region"}[near]] if near else ["location unknown"]
        why += [{1.0: "less than half the size", 0.5: "similar size", 0.0: "larger than the platform"}[size]] if size is not None else ["size unknown"]
        out.append({"id": s["id"], "name": s["name"], "fit": round(fit * 100, 1), "alpha": s["alpha"], "state": r["state"],
                    "rev_mid": rev, "why": "; ".join(why)})
    return sorted(out, key=lambda x: -x["fit"])[:limit]


# ---------------------------------------------------------------- calibration
def calibrate(results: dict, folds: int = 5, repeats: int = 5) -> dict:
    """Fit pillar weights to a backtest, and say honestly whether the fit is worth using.

    Weights move only as far as the evidence pushes them (a penalty pulls every one back to its default), and
    they are judged on companies they were not fitted on."""
    import random

    from .backtest import auc
    data = []
    for c in results["companies"]:
        if (c.get("notes") or {}).get("incomplete"):
            continue  # its evidence was never collected, which says nothing about the company
        card = score(c["values"])
        # coverage share per pillar is recovered so this matches scoring.score exactly
        cover = {p: sum(s.weight for s in BY_ID.values() if s.pillar == p and s.id not in card.missing) /
                 sum(s.weight for s in BY_ID.values() if s.pillar == p) for p in PILLARS}
        data.append((1 if c["outcome"] == "acquired" else 0, {p: v / 100 for p, v in card.pillars.items() if v is not None}, cover))
    n1, n0 = sum(d[0] for d in data), sum(1 - d[0] for d in data)
    if min(n1, n0) < 10:
        return {"ok": False, "reason": f"need at least 10 bought companies and 10 controls, have {n1} and {n0}"}
    usable = [p for p in PILLARS if sum(p in d[1] for d in data) >= len(data) / 2]

    def value(d, m):
        num = den = 0.0
        for p, ps in d[1].items():
            w = DEFAULT_PILLAR_WEIGHTS[p] * m.get(p, 1.0) * (0.5 + 0.5 * d[2][p])
            num, den = num + ps * w, den + w
        return num / den if den else 0.0

    def loss(rows, m):
        pos, neg = [value(d, m) for d in rows if d[0]], [value(d, m) for d in rows if not d[0]]
        fit = sum(math.log1p(math.exp(-12 * (a - b))) for a in pos for b in neg) / (len(pos) * len(neg))
        return fit + 0.02 * sum(math.log(m.get(p, 1.0)) ** 2 for p in usable)

    def fit(rows):
        m = {p: 1.0 for p in usable}
        for _ in range(3):
            for p in usable:
                m[p] = min((0.4, 0.55, 0.75, 1.0, 1.35, 1.8, 2.5), key=lambda x: loss(rows, m | {p: x}))
        return m

    rng, held_out = random.Random(7), []
    for _ in range(repeats):
        pos, neg = [d for d in data if d[0]], [d for d in data if not d[0]]
        rng.shuffle(pos), rng.shuffle(neg)
        preds: tuple[list, list] = ([], [])
        for k in range(folds):
            test = pos[k::folds] + neg[k::folds]
            m = fit([d for d in data if not any(d is t for t in test)])
            for d in test:
                preds[1 - d[0]].append(value(d, m))
        held_out.append(auc(*preds))
    default = auc([value(d, {}) for d in data if d[0]], [value(d, {}) for d in data if not d[0]])
    fitted, cv = fit(data), sum(held_out) / len(held_out)
    # Both bars matter: with 14 and 14 random companies, "beats the default" alone accepted noise one time in four.
    ok = cv >= 0.65 and cv >= default + 0.05
    return {"ok": ok, "n_acquired": n1, "n_control": n0, "auc_default": round(default, 3),
            "auc_held_out": round(cv, 3), "not_fitted": [p for p in PILLARS if p not in usable],
            "weights": {p: round(DEFAULT_PILLAR_WEIGHTS[p] * fitted[p], 2) for p in usable},
            "reason": None if ok else "on companies they were not fitted on, the fitted weights are not clearly better "
                                      "than the defaults (needs AUC of 0.65 and a gain of 0.05): keep the defaults"}
