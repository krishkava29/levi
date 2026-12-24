"""Outputs: terminal table, Markdown dossiers, CSV export."""
from __future__ import annotations

import csv
import io
import json

from .financials import fmt_usd
from .intel import KINDS
from .signals import BY_ID, PILLARS


def _loc(r) -> str:
    return ", ".join(x for x in (r.get("city"), r.get("state")) if x) or "n/a"


def leaderboard_rows(levi, thesis: str | None = None, by: str = "alpha", limit: int = 50,
                     include_passed: bool = True, hide_known: bool = False) -> list[dict]:
    out, in_crm = [], levi.db.known_matcher()
    for r in levi.db.leaderboard(thesis, by=by, limit=limit if not hide_known else 100_000,
                                 include_passed=include_passed):
        crm = in_crm(r["name"], r["website"])
        if hide_known and crm:
            continue
        if len(out) >= limit:
            break
        sig = levi.db.latest_signals(r["id"])
        fin = sig.get("_financials") or {}
        facts = sig.get("_facts") or {}
        card = json.loads(r["card"])
        prof = json.loads(r["profile"] or "{}")
        out.append({
            "id": r["id"], "name": r["name"], "location": _loc(r), "category": r["category"], "thesis": r["thesis"],
            "ownership": r["ownership"], "website": r["website"], "status": r["status"], "in_crm": crm,
            "levi_score": r["score"], "levi_alpha": r["alpha"], "coverage": r["coverage"],
            "rev_low": fin.get("low"), "rev_mid": fin.get("mid"), "rev_high": fin.get("high"),
            "rev_confidence": fin.get("confidence"),
            "rev_basis": ", ".join(m["method"] for m in fin.get("methods", [])),
            "system_sales": facts.get("system_sales"),
            "ebitda_est": (fin.get("indicative_pnl") or {}).get("ebitda"),
            "growth": facts.get("growth"),
            "reasons": card.get("reasons", []), "concerns": card.get("concerns", []),
            "pillars": card.get("pillars", {}),
            "pe_angle": prof.get("pe_angle") or (sig.get("_memo") or {}).get("thesis"),
            "red_flags": prof.get("red_flags"), "buzz": prof.get("buzz"),
            "sources": prof.get("sources") or prof.get("evidence") or [],
        })
    return out


def table(rows: list[dict]) -> str:
    hdr = f"{'#':>3} {'Company':<32} {'Location':<22} {'Alpha':>5} {'Score':>5} {'Revenue est.':>16} {'Conf':>4}  Why"
    lines = [hdr, "-" * len(hdr)]
    for i, r in enumerate(rows, 1):
        rev = fmt_usd(r["rev_mid"]) if r["rev_mid"] else "n/a"
        if r["rev_low"]:
            rev = f"{fmt_usd(r['rev_low'])}-{fmt_usd(r['rev_high'])}"
        lines.append(f"{i:>3} {r['name'][:32]:<32} {r['location'][:22]:<22} {r['levi_alpha']:>5.1f} "
                     f"{r['levi_score']:>5.1f} {rev:>16} {(r['rev_confidence'] or 0):>4.2f}  "
                     f"{'; '.join(r['reasons'][:2])}")
    return "\n".join(lines)


def to_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    keys = ["name", "location", "category", "thesis", "ownership", "website", "levi_alpha", "levi_score", "coverage",
            "rev_low", "rev_mid", "rev_high", "rev_confidence", "rev_basis", "system_sales", "ebitda_est", "growth",
            "reasons", "concerns", "pe_angle", "red_flags", "sources"]
    w = csv.DictWriter(buf, fieldnames=keys, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: _cell("; ".join(map(str, r[k])) if isinstance(r.get(k), list) else r.get(k)) for k in keys})
    return buf.getvalue()


CRM_FORMATS = {  # column names each CRM's company importer recognises
    "hubspot": {"Name": "name", "Company Domain Name": "website", "City": "city", "State/Region": "state", "Description": "note"},
    "affinity": {"Name": "name", "Website": "website", "Location": "location", "Notes": "note"},
}


def to_crm_csv(rows: list[dict], fmt: str) -> str:
    """Only identity and a one-line reason: estimates belong in Levi, next to their confidence, not in CRM fields."""
    cols, buf = CRM_FORMATS[fmt], io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        city, _, state = (r["location"] if r["location"] != "n/a" else "").partition(", ")
        note = f"Levi alpha {r['levi_alpha']}. " + "; ".join(r["reasons"])
        w.writerow([_cell({**r, "city": city, "state": state, "note": note, "location": f"{city}, {state}".strip(", ")}[k]) for k in cols.values()])
    return buf.getvalue()


def _cell(v):
    """Text from the web that starts like a formula must not run when the sheet is opened."""
    return "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r")) else v


def dossier_md(d: dict) -> str:
    c, s, fin = d["company"], d.get("score") or {}, d.get("financials") or {}
    prof = d.get("profile") or {}
    L = [f"# {c['name']}", "",
         f"**{c.get('category') or ''}** - {', '.join(x for x in (c.get('city'), c.get('state')) if x) or 'location n/a'}"
         f" - {c.get('website') or ''}", "",
         f"**Ownership:** {c.get('ownership') or 'unknown'}", ""]
    if s:
        L += [f"**Levi Alpha {s['levi_alpha']} / Levi Score {s['levi_score']}** (evidence coverage {s['coverage']:.0%})", "",
              "| Pillar | Score |", "|---|---|"]
        L += [f"| {PILLARS[p].split(' - ')[0]} | {v if v is not None else 'n/a'} |" for p, v in s["pillars"].items()]
        L += ["", f"**Strengths:** {', '.join(s.get('reasons') or []) or 'n/a'}",
              f"**Concerns:** {', '.join(s.get('concerns') or []) or 'n/a'}", ""]
    if fin.get("mid"):
        L += ["## Financials (estimated - private company)", "",
              f"Revenue **{fmt_usd(fin['low'])} - {fmt_usd(fin['high'])}** (mid {fmt_usd(fin['mid'])}, "
              f"confidence {fin['confidence']:.0%})", "", "| Method | Range | Confidence | Basis |", "|---|---|---|---|"]
        for m in fin["methods"]:
            src = f" [source]({m['source']})" if str(m.get("source") or "").startswith("http") else ""
            L.append(f"| {m['method']} | {fmt_usd(m['low'])}-{fmt_usd(m['high'])} | {m['confidence']:.2f} | {m['note']}{src} |")
        p = fin["indicative_pnl"]
        if "filed_net_income" in p:
            word = "loss" if p["filed_net_income"] < 0 else "income"
            L += ["", f"**The company's own filing shows a net {word} of {fmt_usd(abs(p['filed_net_income']))}"
                  f"{' in ' + str(p['filed_year']) if p['filed_year'] else ''}.** Trust that over the benchmark below."]
        L += ["", f"Indicative P&L ({p['basis']}): revenue {fmt_usd(p['revenue'])}, gross profit {fmt_usd(p['gross_profit'])} "
              f"({p['gross_margin']:.0%}), EBITDA ~{fmt_usd(p['ebitda'])} (range {fmt_usd(p['ebitda_range'][0])}-"
              f"{fmt_usd(p['ebitda_range'][1])})", ""]
    fdd = d.get("fdd")
    if fdd:
        f, o = fdd["financials"], fdd["outlets"]
        L += [f"## Franchise disclosure document (issued {fdd['issued'] or 'date not found'})", ""]
        if f.get("revenue"):
            L.append(f"- Franchisor revenue {fmt_usd(f['revenue'])}{' in ' + str(f['year']) if f['year'] else ''}, "
                     f"{'audited' if f['audited'] else 'not confirmed as audited'} ({f['where']}). This is the legal entity that files, "
                     "which may cover more than one brand.")
        if f.get("net_income") is not None:
            L.append(f"- Net {'loss' if f['net_income'] < 0 else 'income'} {fmt_usd(abs(f['net_income']))}")
        for y, t in (o.get("total") or {}).items():
            L.append(f"- {y}: {t['start']} outlets at the start, {t['end']} at the end")
        if o.get("latest_year"):
            ly = o["latest_year"]
            L.append(f"- Franchised outlets in {ly['year']}: {ly['opened']} opened, {ly['terminated'] + ly['not_renewed'] + ly['ceased_other']} "
                     f"closed, {ly['reacquired']} bought back")
        L += [f"- To check: {w}" for w in fdd["warnings"]]
        if fdd["item19_lines"]:
            L += ["", "Item 19 lines to read (what outlets sell):", ""] + [f"    {x}" for x in fdd["item19_lines"]]
        L.append("")
    if d.get("owner_check"):
        from .owner import LABEL, lines
        L += [f"## Ownership check: {LABEL[d['owner_check']['verdict']].lower()}", ""] + lines(d["owner_check"]) + [""]
    ck = d.get("checked")
    if ck and (ck["added"] or ck["held"]):
        from .fill import facts_md
        L += ["## Checked facts", ""] + facts_md(list(ck["added"].values()), list(ck["held"].values())) + [""]
    if d.get("events"):
        L += ["## What happened", ""] + [f"- {KINDS.get(e['kind'], (e['kind'],))[0]}: {e['title']}" + (f" ({e['url']})" if e["url"] else "")
                                         for e in d["events"]] + [""]
    sig = {k: v for k, v in (d.get("signals") or {}).items() if k in BY_ID}
    if sig:
        L += ["## Signals", "", "| Signal | Value |", "|---|---|"]
        L += [f"| {BY_ID[k].name} | {v} |" for k, v in sorted(sig.items())]
        L.append("")
    for key, title in (("growth_evidence", "Growth evidence"), ("buzz", "Why it's hot"), ("pe_angle", "PE angle"),
                       ("red_flags", "Red flags")):
        if prof.get(key):
            L += [f"## {title}", "", str(prof[key]), ""]
    memo = d.get("memo")
    if memo:
        L += ["## Screening memo", "", f"**{memo.get('headline', '')}**", "", memo.get("thesis", ""), ""]
        for k in ("why_now", "value_creation", "key_risks", "diligence_questions"):
            if memo.get(k):
                L += [f"**{k.replace('_', ' ').title()}**", ""] + [f"- {x}" for x in memo[k]] + [""]
        if memo.get("outreach_hook"):
            L += [f"**Outreach hook:** {memo['outreach_hook']}", ""]
    srcs = prof.get("sources") or prof.get("evidence") or []
    if srcs:
        L += ["## Sources", ""] + [f"- {u}" for u in srcs]
    return "\n".join(L)
