"""Outreach prep: real reasons to call this founder now, then (optionally) a short draft. Levi never sends."""
from __future__ import annotations

import json
import time

from . import prompts as P

# only things a founder would be glad to hear mentioned; a sale rumour or a lawsuit is not an opening line
WARM = {"expansion": 5, "new_location": 4, "leadership": 3, "hiring_jump": 2}


def hooks(levi, cid: int) -> dict:
    """Zero tokens. Every hook is a fact with its source and date."""
    row, sig = levi.db.company(cid), levi.db.latest_signals(cid)
    prof = json.loads(row["profile"] or "{}")
    enr = prof.get("enrichment") or {}
    now, out = time.time(), []
    events = levi.db.events(cid, since=now - 270 * 86400)
    for e in events:
        if e["kind"] in WARM:
            out.append((WARM[e["kind"]], {"hook": e["title"], "source": e["url"], "date": time.strftime("%Y-%m-%d", time.gmtime(e["ts"]))}))
    src = (enr.get("sources") or prof.get("sources") or [None])[0]
    if sig.get("awards"):
        out.append((3.5, {"hook": "On a published growth list", "source": src, "date": None}))
    n = sig.get("review_count")
    if (sig.get("review_rating") or 0) >= 4.6 and n and n >= 200:
        out.append((3, {"hook": f"{sig['review_rating']:.1f}-star average across {n:,.0f} reviews", "source": row["website"], "date": None}))
    for tp in (enr.get("talking_points") or [])[:3]:
        out.append((2.5, {"hook": tp, "source": src, "date": None}))
    if prof.get("buzz"):
        out.append((2, {"hook": prof["buzz"], "source": src, "date": None}))
    out.sort(key=lambda x: -x[0])
    in_crm = levi.db.known_matcher()(row["name"], row["website"])
    before = [f"{e['title']} ({e['url'] or 'no link'})" for e in events if e["kind"] in ("sale_process", "sold", "raised", "trouble")]
    sale = sig.get("_owner") or {}
    before += [f"{e['buyer']}: {e['says']} ({e['url'] or 'no link'})" for e in sale.get("evidence") or []
               if not any(e["url"] and e["url"] in b for b in before)]
    return {"company": row["name"], "hooks": [h for _, h in out[:6]], "read_first": before,
            "already_in_crm": in_crm, "history": [{k: t[k] for k in ("kind", "body", "ts")} for t in levi.db.touches(cid)][:10]}


SCHEMA = {"type": "object", "properties": {
    "subject": {"type": "string"}, "email": {"type": "string"},
    "call_opener": {"type": "string"}, "follow_up": {"type": "string"},
    "hook_used": {"type": "string"}}}


def draft(levi, cid: int, sender: str = "", angle: str = "") -> dict:
    """One LLM call. The prompt sees only sourced hooks, so it has nothing else to embellish."""
    h = hooks(levi, cid)
    if not h["hooks"]:
        raise ValueError(f"no sourced hook for {h['company']} yet: run `levi collect` or `levi enrich` first, "
                         "a generic email would waste the first impression")
    row = levi.db.company(cid)
    prompt = (f"Write a first email from an investor to the founder of {row['name']} ({row['category'] or 'business'}).\n"
              f"Sender: {sender or '[your name, your firm]'}. {('Angle: ' + angle) if angle else ''}\n"
              f"Facts you may use (nothing else is verified): {json.dumps(h['hooks'])}\n"
              "Rules: under 110 words; open with one specific fact; plain and warm; ask for a short call, not a deal; "
              "no flattery, no revenue or valuation guesses, no claim of having used the product, no mention of data tools. "
              "follow_up: two sentences to send a week later. call_opener: one spoken sentence.")
    return levi.llm.ask(prompt, SCHEMA, purpose="outreach", tier="fast", system=P.SYSTEM) | {"read_first": h["read_first"]}


def to_md(h: dict, d: dict | None = None) -> str:
    L = [f"# Reaching {h['company']}", ""]
    if h["already_in_crm"]:
        L += [f"Already in your CRM ({h['already_in_crm']}). Check who owns the relationship first.", ""]
    if h["read_first"]:
        L += ["## Read before calling", ""] + [f"- {x}" for x in h["read_first"]] + [""]
    L += ["## Reasons to call now", ""]
    L += [f"- {x['hook']}" + (f" ({x['date']})" if x["date"] else "") + (f" - {x['source']}" if x["source"] else "") for x in h["hooks"]] or \
        ["- None on record yet. Run `levi collect` or `levi enrich` first."]
    if d:
        L += ["", "## Draft (review before sending)", "", f"**Subject:** {d['subject']}", "", d["email"], "",
              f"**Call opener:** {d['call_opener']}", "", f"**A week later:** {d['follow_up']}"]
    return "\n".join(L) + "\n"
