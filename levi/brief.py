"""One printed page per company: what a deal professional reads before a call or takes to a meeting. No AI and no network, only what
Levi has stored, each fact with the number of its source. The page is measured before it is written, with the widths of the letters it
is printed in, so that it fits one Letter or A4 sheet: what does not fit is left out, and the page says so."""
from __future__ import annotations

import base64
import hashlib
import re
import time
from html import escape

from . import analysis, plans, reader
from .fill import shown
from .financials import fmt_usd
from .intel import AVOID, KINDS

MOST = 40  # companies in a pack: as many as its first page has lines for
WIDE, HIGH = 184, 249  # mm of text: the width an A4 sheet leaves and the height a Letter sheet leaves, less 6 mm to be safe
LABEL, GAP = 27, 4
PT = 25.4 / 72
# Arial, in thousandths of its size, from the space to the tilde. Helvetica and Liberation Sans have the same widths
ARIAL = [int(w) for w in ("278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 " + "556 " * 10 + "278 278 584 584 584 556 1015 667 667 722 722 667 611 778 722 278 500 667 556 833 722 778 "
                          "667 778 722 667 611 722 667 944 667 667 611 278 278 278 469 556 333 556 556 500 556 556 278 556 556 222 222 500 222 833 556 556 556 556 333 500 278 556 500 722 500 500 500 334 260 334 584").split()]
CSS = """@page{margin:12mm 13mm}*{box-sizing:border-box}body{margin:0;background:#fff;color:#16181d;font:9pt/12pt Arial,"Liberation Sans",Helvetica,sans-serif;font-variant-numeric:tabular-nums}
.page{width:184mm;margin:0 auto;overflow-wrap:anywhere;break-after:page}.page:last-child{break-after:auto}h1,h2,p,ul,dl,dd,ol{margin:0;padding:0}a{color:#1d4ed8;text-decoration:none}
.top{display:flex;justify-content:space-between;gap:6mm;font-size:8pt;color:#5b6070}h1{font-size:17pt;line-height:20pt;margin:1mm 0 .5mm}.soft,.s{color:#5b6070}
.first{border:1.2pt solid #a33a00;background:#fff6ee;padding:2mm 3mm;margin-top:3mm;print-color-adjust:exact;-webkit-print-color-adjust:exact}.first h2{color:#a33a00}h2{font-size:9pt;line-height:12pt}
.strip{display:grid;grid-template-columns:repeat(4,1fr);gap:4mm;margin-top:3mm;border-top:1.2pt solid #16181d;padding:1.8mm 0 2.4mm}.strip span{display:block;font-size:7.5pt;line-height:10pt;color:#5b6070}.strip b{display:block;font-size:12pt;line-height:15pt}
section{display:grid;grid-template-columns:27mm 1fr;gap:4mm;border-top:.5pt solid #c9ccd4;padding:1.6mm 0 1.8mm;break-inside:avoid}li{list-style:none;margin-bottom:.6mm}
.src{font-size:7pt;line-height:9pt}.src li{margin:0}.src a{color:inherit}.end{border-top:.5pt solid #c9ccd4;padding-top:1.4mm;font-size:7.5pt;line-height:10pt;color:#5b6070}
table{width:100%;border-collapse:collapse;margin-top:3mm;table-layout:fixed}th,td{text-align:left;font-size:8pt;line-height:10pt;height:5.2mm;padding:0 1.5mm 0 0;border-bottom:.5pt solid #c9ccd4;white-space:nowrap;overflow:hidden;vertical-align:middle}th{color:#5b6070;font-weight:400}
.a{width:6mm}.b{width:46mm}.c{width:27mm}.d{width:24mm}.e{width:26mm}.f{width:11mm}
.hint{display:none}@media screen{body{background:#eceef2;padding:0 0 10mm}.page{box-sizing:content-box;background:#fff;padding:12mm 13mm;margin:6mm auto 0}.hint{display:block;text-align:center;padding:4mm 4mm 0;color:#5b6070}}"""
# The style is allowed by its hash and nothing else is: no script, picture, font, form or frame can run or load here
CSP = f"default-src 'none'; style-src 'sha256-{base64.b64encode(hashlib.sha256(CSS.encode()).digest()).decode()}'; base-uri 'none'; form-action 'none'"


# ---------------------------------------------------------------- words, links and how much room they take
def _t(v, most: int = 300) -> str:
    """One clean line. Invisible characters go too: some turn the text around them."""
    v = " ".join("".join(c if c.isprintable() else " " if c.isspace() else "" for c in str(v if v is not None else "")).split())
    return v if len(v) <= most else v[:most - 1].rsplit(" ", 1)[0][:most - 1] + "…"


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _url(u) -> str | None:
    u = str(u or "").strip()
    return u if re.fullmatch(r"https?://[^\s\"'<>]+", u, re.I) else None


def _day(ts) -> str:
    t = time.localtime(ts)
    return f"{t.tm_mday} {time.strftime('%b %Y', t)}"


class B(str):
    """Bold."""


class Soft(str):
    """Grey."""


class Ref(str):
    """The address a fact comes from. Shown as its number in the list of sources."""


def _wide(text: str, pt: float, bold: bool = False) -> float:
    return sum(ARIAL[ord(c) - 32] if " " <= c <= "~" else 340 if c in "“”‘’·" else 780 if c < "ɐ" else 1000 for c in text) / 1000 * pt * PT * (1.09 if bold else 1)


def _rows(parts: list, wide: float, pt: float = 9) -> int:
    """How many lines the browser will need."""
    n, x = 1, 0.0
    for p in parts:
        for word in ("[00]" if isinstance(p, Ref) else p).split(" "):
            w = _wide(word + " ", pt, isinstance(p, B))
            if x and x + w > wide >= w:
                n, x = n + 1, 0.0
            n, x = n + int((x + w) // wide), (x + w) % wide  # a very long word is broken anywhere
    return n


def _cut(text, wide: float, pt: float, bold: bool = False) -> str:
    """For one line of a table."""
    text = _t(text)
    if _wide(text, pt, bold) <= wide:
        return text
    while text and _wide(text + "…", pt, bold) > wide:
        text = text[:-1]
    return text.rstrip(" ,.") + "…"


def _some(words: list[str], wide: float) -> str:
    """As many of them as go on one line, whole."""
    n = len(words)
    while n > 1 and _wide(", ".join(words[:n]), 8) > wide:
        n -= 1
    return ", ".join(words[:n])


# ---------------------------------------------------------------- what is known
def facts(levi, cid: int, also: list | tuple = (), notes: bool = True, crm=None) -> dict:
    """Everything on the page, before it is made to fit. Each section is a list of items, the most useful first; each item a list of words and Refs."""
    d, row = levi.dossier(cid), levi.db.company(cid)
    c, prof, fin, now = d["company"], d["profile"], d["financials"] or {}, time.localtime().tm_year
    raw = levi.db.latest_signals(cid).get("_site") or {}
    site = None if raw.get("problem") else raw or None
    says = {f["kind"]: f for f in (site or {}).get("facts") or []}
    plan, loan, sale = prof.get("plan") or {}, prof.get("directory") or {}, d["owner_check"] or {}
    loan = loan if loan.get("jobs") and not loan.get("filed") else {}
    checked = d["checked"] or {}
    added, held = list((checked.get("added") or {}).values()), list((checked.get("held") or {}).values())
    founder, verdict = d["signals"].get("founder_owned"), sale.get("verdict")
    proof = sale.get("evidence") or []
    buyer = _t(proof[0]["buyer"], 60) if proof else ""
    ref = lambda u: [Ref(u)] if _url(u) else []  # noqa: E731
    first, why, size, own, events, ask, dark, score, log = [], [], [], [], [], [], [], [], []

    # look before you call
    if row["no_contact"]:
        first.append([B("Do not contact. "), "They asked to be left alone."])
    if row["owned"]:
        first.append([B("You own this company.")])
    if source := (crm or levi.db.known_matcher())(c["name"], c["website"]):
        first.append([B("Already in your CRM"), f", from {_t(source, 60)}. Somebody may know them."])
    if verdict in ("sold", "possible"):
        first.append([B("Already sold. " if verdict == "sold" else "Possibly sold. Check before you call. ")])
        for n, e in enumerate(proof[:2]):
            first[-1] += [("" if n == 0 else " Also: ") + _t(e["buyer"], 60) + (f" (owned by {_t(e['backing'], 60)})" if e.get("backing") else "") + f": {_t(e['says'], 190).rstrip('.')}."
                          + (f" Not proven: {_t(e['why'], 100).rstrip('.')}." if e.get("why") else "" if e["sure"] or e["kind"] == "own words" else " Not proven: it may be another company of that name." if e["kind"] == "name only" else " Not proven."), *ref(e["url"])]
    seen = {e["url"] for e in proof}
    for e in d["events"]:
        if e["url"] and e["url"] in seen or not e["url"] and e["kind"] == "sold" and proof:
            continue
        if e["kind"] in AVOID | {"trouble"} and time.time() - e["ts"] < 270 * 86400 and len(first) < 5:
            first.append([B(KINDS[e["kind"]][0] + ". "), f"{_t(e['title'], 160)} ({_day(e['ts'])})", *ref(e["url"])])
        else:
            events.append([KINDS.get(e["kind"], (e["kind"],))[0] + ": " + _t(e["title"], 160), Soft(f" {_day(e['ts'])}"), *ref(e["url"])])
    if group := says.get("group"):
        first.append([B(_t(group["text"], 90) + ". "), f"Its website says: “{_t(group['quote'], 170)}”", *ref(group["url"])])
    if look := reader.look(prof, site):
        first.append([B("Look first. "), _t(look[0], 260) + ".", *ref(look[1])])
    if also:
        first.append([B("Same website as "), _t(", ".join(also), 120) + "."])

    # why it is on the list
    for f in (site or {}).get("facts") or []:
        if f["kind"] != "group":
            why.append([B(_t(f["text"], 80)), *([f": “{_t(f['quote'], 170)}”"] if f.get("quote") else []), *ref(f["url"])])
    for i in added:
        why.append([B(_cap(_t(shown(i["field"], i["value"]), 90))), f": “{_t(i['quote'], 170)}”" + (f" ({_t(i['as_of'], 20)})" if i.get("as_of") else ""), *ref(i["url"])])
    said = [Soft(f"Quotes are its website's own words, read {_day(site['ts'])}. Levi did not check them.")] if site and site.get("ts") and any(k != "group" for k in says) else []
    if not why:
        why.append(["Nothing quoted: " + ("its website was read and said nothing Levi looks for." if site else "its website has not been read" + (f" ({raw['problem']})." if raw.get("problem") else ".") if c["website"] else "Levi knows no website for it.")])
    if c["thesis"] not in (None, "", "adhoc"):
        why.append([f"It is on the list “{_t(c['thesis'].replace('-', ' '), 60)}”" + (" from public filings, for its trade, place and size." if prof.get("directory") else ".")])

    # size
    people, when = "Not known", ""
    if plan.get("now") or plan.get("then"):
        ended = not plan.get("now")
        people, when = str(plan["then"] if ended else plan["now"]), f"last staff plan found, {plan['then_year']}" if ended else f"in its staff plan in {plan['now_year']}" + (f", {plan['then']} in {plan['then_year']}" if plan.get("then") else "")
        size.append([B("People: "), f"{people} in {plan['then_year']}, the last staff plan Levi found" if ended else plans.words(plan), f", filed as {_t(plan['as'], 60)}" if plan.get("as") else "", ". ", Soft("Counts members of its retirement or health plan, not always all staff."), *ref(plan.get("url"))])
    if loan:
        jobs = f"{loan['jobs']}{'+' if loan['jobs'] >= 500 else ''}"
        if people == "Not known":
            people, when = jobs, f"in {loan['year']}, from a loan record"
        size.append([B(f"In {loan['year']}: "), f"{jobs} people" + (f" and about {fmt_usd(loan['payroll'])}{' or more' if loan.get('capped') else ''} payroll" if loan.get("payroll") else "") + ", worked back from its pandemic loan."
                     + (" The head count looks wrong for this payroll." if loan.get("odd") else ""), *ref(loan.get("url"))])
    if people == "Not known" and "team" in says:
        people, when = f"About {says['team']['value']}", "says its website"
    filed = next((m for m in fin.get("methods") or [] if m["method"] == "reported"), None)
    if fin.get("mid"):
        size.append([B(f"Revenue: {fmt_usd(fin['low'])} to {fmt_usd(fin['high'])}, "), f"{fin['confidence']:.0%} confidence. " + ("" if filed else "An estimate, not the company's figure. ") + "Worked out from: "])
        for n, m in enumerate(fin["methods"][:3]):
            size[-1] += [("; " if n else "") + _t(m["note"], 170), *ref(m.get("source"))]
        size[-1] += [f"; and {len(fin['methods']) - 3} more" if len(fin["methods"]) > 3 else "", "."]
        pnl = fin["indicative_pnl"]
        if "filed_net_income" in pnl:
            size.append([B(f"Its own filing shows a net {'loss' if pnl['filed_net_income'] < 0 else 'income'} of {fmt_usd(abs(pnl['filed_net_income']))}" + (f" in {pnl['filed_year']}" if pnl.get("filed_year") else "") + ". "), "Trust that over the industry figure.", *ref((d["fdd"] or {}).get("source"))])
        size.append([B("EBITDA, industry benchmark: "), f"{fmt_usd(pnl['ebitda_range'][0])} to {fmt_usd(pnl['ebitda_range'][1])}. The usual margin of its industry on the estimate above, not reported by the company."])
        size += [[B("The estimates disagree: "), _t("; ".join(fin["conflicts"]), 200) + "."]] if fin.get("conflicts") else []
    if reg := prof.get("register"):
        size.append([B(f"{reg['locations']} registered locations"), f" in {_t(reg['state'], 20)}, as {_t(reg['legal_name'], 80)}. The register keeps old addresses.", *ref(reg.get("url"))])

    # ownership
    kind = "sold" if verdict == "sold" else "founder" if founder else "backed" if founder is not None else None
    held_by = {"sold": "Already sold", "founder": "Founder or family", "backed": "Investor or corporate owned"}.get(kind, "Not known")
    if verdict == "sold":
        own.append([B("Already sold"), f" to {buyer}, found on {_day(sale['ts'])}. See the top of this page."])
    elif c["ownership"] or kind:
        proven = next((i for i in added if i["field"] == "ownership"), None)
        own.append([B("On file as " + _t((c["ownership"] or held_by).replace("_", " ").lower(), 60) + ". "), *([f"“{_t(proven['quote'], 170)}”", *ref(proven["url"])] if proven else ["Levi holds no quoted page for this, so ask."])])
    if verdict == "possible":
        own.append([f"Possibly sold to {buyer}, checked on {_day(sale['ts'])}. See the top of this page."])
    elif verdict == "none":
        k = sale["checked"]
        own.append([B("No sale found"), f" on {_day(sale['ts'])}: Levi looked " + " and ".join(x for x in (f"at {k['buyers']} buyers' own pages" if k.get("buyers") else "", "at its homepage" if k.get("own_site") and c["website"] else "", "with one AI web search" if k.get("asked_ai") else "",
                    f"{_t(k['searched_by'], 40)} searched the web" if k.get("searched") and k.get("searched_by") else "") if x) + ". This does not prove it is independent."] if k.get("buyers") or k.get("own_site") or k.get("searched") else ["Not checked for a past sale yet."])
    elif not verdict:
        own.append(["Not checked for a past sale yet."])
    if sale.get("claim"):
        own.append([f"Its website claims: “{_t(sale['claim'], 200)}”", *ref(raw.get("home") or c["website"])])

    # what is not known, and what to ask: fixed rules, one sentence each
    claim = says.get("family")
    if kind is None:
        dark.append(["Who owns it today" + (". Its website's words about its owner are a claim." if claim else ".")])
    if not filed:
        dark.append(["Its real revenue and profit." if fin.get("mid") else "Its revenue: Levi has nothing to estimate it from."])
    newest = plan.get("now_year") or loan.get("year")
    if people == "Not known":
        dark.append(["How many people work there."])
    elif not plan.get("now") and "team" not in says:
        dark.append([f"How many people work there now: the newest count is from {max(plan.get('then_year') or 0, loan.get('year') or 0)}."])
    if not c["website"]:
        dark.append(["Its website, so nothing here is in its own words."])
    elif not site:
        dark.append(["What its website says: " + (raw["problem"] if raw.get("problem") else "it has not been read") + "."])
    elif "since" not in says:
        dark.append(["When it started: its website does not say so where Levi looked."])
    phone, where = (site or {}).get("phone"), "from its website"
    if not phone and plan.get("phone"):
        phone, where = plan["phone"], "from its staff plan filing"
    if not phone:
        dark.append(["Its phone number."])
    dark += [[f"Not confirmed: {_t(shown(i['field'], i['value']), 80)}. {_cap(_t(i.get('why'), 110))}.", *ref(i.get("url"))] for i in held[:3]]

    if verdict == "sold":
        ask.append([f"Who decides now that it belongs to {buyer}?"])
    elif verdict == "possible":
        ask.append([f"Is there a link with {buyer}, and was the company sold?"])
    if group and verdict != "sold":
        ask.append([f"Does it belong to {_t(group['value'], 60)}, and who owns that?"])
    if plan.get("status") == "ended":
        ask.append([f"Why did its staff plan stop{' between' if plan.get('gone_by') else ' after'} {plan['then_year']}{' and ' + str(plan['gone_by']) if plan.get('gone_by') else ''}: a sale, a closure, or a change of plan?"])
    elif plan.get("status") == "new":
        ask.append(["Why does a new legal entity file its staff plan?"])
    if plan.get("now") and plan.get("then") and plan["now"] <= plan["then"] * .9:
        ask.append([f"Its staff plan went from {plan['then']} people in {plan['then_year']} to {plan['now']} in {plan['now_year']}. What changed?"])
    if site and site.get("off_trade"):
        ask.append([f"What work does it do today? It is registered in {_t(site['off_trade'], 80).lower()}, and its website does not mention that."])
    if kind is None and verdict != "possible":
        ask.append([("Its website says “" + _t(claim["value"], 50) + "”. " if claim and isinstance(claim["value"], str) else "") + "Who holds the shares today, and do they run it day to day?"])
    if not filed:
        ask.append(["What was revenue last year" + (f"? The range above is wide: {fmt_usd(fin['low'])} to {fmt_usd(fin['high'])}." if fin.get("mid") else ", and how much of it repeats?")])
    if not newest or not plan.get("now") or now - newest > 2:
        ask.append(["How many people work there now?"])
    elif plan.get("as"):
        ask.append([f"Its staff plan is filed as {_t(plan['as'], 60)}. How do the two companies belong together?"])
    if plan.get("now") and loan and plan["now"] < loan["jobs"] / 2:
        ask.append([f"How many people work there? Its staff plan counts {plan['now']} in {plan['now_year']}, its loan record {loan['jobs']} in {loan['year']}."])
    if loan.get("odd"):
        ask.append([f"Its {loan['year']} loan record shows {loan['jobs']} people, which looks wrong for its payroll. How many were there?"])
    if "since" not in says:
        ask.append(["When did it start, and who started it?"])
    if row["no_contact"]:
        ask, phone = [], None  # nobody should call

    # the score
    s = d["score"] if d["score"] and d["score"]["coverage"] else None  # a nought for want of any evidence is not a score
    if s:
        e = analysis.explain(levi, cid, 4)
        names = lambda k: ", ".join(f"{i['name']} ({i['impact']:+.1f})" for i in e[k][:4])  # noqa: E731
        score.append([B(f"Alpha {s['levi_alpha']:.1f}, score {s['levi_score']:.1f}"), f" of 100, on {s['coverage']:.0%} of the evidence Levi looks for." + (" That is thin: the score is a guide to what to read, not a judgement." if s["coverage"] < .25 else "")])
        score += [[lead, names(k) + "."] for k, lead in (("helping", "Lifts alpha: "), ("hurting", "Holds it back: ")) if e[k]]

    if notes:
        log = [[B(f"{_day(t['ts'])}, {t['kind']}{' by ' + _t(t['who'], 40) if t.get('who') else ''}: "), _t(t["body"], 260), Soft(f" Follow up {_day(t['due'])}.") if t["due"] else ""] for t in levi.db.touches(cid)]
    web = str(c["website"] or "").strip()
    return {"id": cid, "name": _t(c["name"], 90) or "No name", "trade": _t(c["category"], 80), "place": _t(", ".join(x for x in (c["city"], c["state"]) if x), 60), "website": _t(re.sub(r"^https?://(www\.)?|/$", "", web), 60),
            "link": _url(web if re.match(r"https?:", web, re.I) else "https://" + web if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", web) else ""), "phone": phone, "where": where, "no_contact": bool(row["no_contact"]), "status": c["status"],
            "strip": [("Revenue, estimated" if not filed else "Revenue, on record", f"{fmt_usd(fin['low'])} to {fmt_usd(fin['high'])}" if fin.get("mid") else "Not known", f"{fin['confidence']:.0%} confidence" if fin.get("mid") else ""), ("People", people, when),
                      ("Owner", held_by, "to " + buyer if verdict == "sold" else "possibly sold" if verdict == "possible" else "no sale found, which is not proof" if verdict == "none" else "not checked for a sale"),
                      ("Levi alpha", f"{s['levi_alpha']:.0f} of 100" if s else "Not scored", f"on {s['coverage']:.0%} of the evidence" if s else "")],
            "first": first, "why": why, "said": said, "size": size, "own": own, "events": events, "ask": ask, "dark": dark, "score": score, "notes": log,
            "words": [re.sub(r"^(says it is|in business|lists) ", "", f["text"].lower()) for f in (site or {}).get("facts") or []],
            "short": "Do not contact" if row["no_contact"] else f"{'Sold' if verdict == 'sold' else 'Possibly sold'} to {buyer}" if verdict in ("sold", "possible") else "Staff plan stopped" if plan.get("status") == "ended" else "New legal entity" if plan.get("status") == "new"
            else _t(group["text"], 60) if group else "Website is about other work" if site and site.get("off_trade") else "Read the top of its page" if first and not also else "No website read: who owns it?" if not site else ""}


# ---------------------------------------------------------------- one page
SECTIONS = (("why", "Why listed"), ("size", "Size"), ("own", "Ownership"), ("events", "What happened"), ("ask", "Ask them"), ("dark", "Not known"), ("score", "Levi's score"), ("notes", "Your last notes"))
CALLED = {"first": ("thing to check first", "things to check first"), "own": ("line on ownership", "lines on ownership"), "why": ("reason", "reasons"), "size": ("size fact", "size facts"), "events": ("event", "events"), "ask": ("question", "questions"), "dark": ("unknown", "unknowns"), "score": ("line on the score", "lines on the score"), "notes": ("note", "notes")}
KEEP = (("events", 2), ("notes", 2), ("why", 6), ("events", 1), ("size", 4), ("dark", 5), ("ask", 5), ("notes", 1), ("why", 4), ("events", 0), ("dark", 3), ("score", 1), ("ask", 3), ("size", 2), ("why", 2), ("dark", 2), ("score", 0), ("ask", 2), ("size", 1), ("why", 1), ("dark", 0), ("ask", 1), ("own", 2), ("notes", 0), ("first", 3), ("own", 1), ("ask", 0), ("first", 2))  # given up first to last


def _sources(b: dict) -> list[str]:
    return list(dict.fromkeys(p for k in ("first", *(k for k, _ in SECTIONS)) for item in b[k] for p in item if isinstance(p, Ref)))


def _tall(b: dict, most: bool = True) -> float:
    """The page's height in millimetres."""
    line, text = 12 * PT, WIDE - LABEL - GAP
    many = lambda items, wide: sum(_rows(i, wide) * line + .6 for i in items)  # noqa: E731
    h = line + 1.5 + _rows([B(b["name"])], WIDE, 17) * 20 * PT + _rows([_about(b)], WIDE) * line + 3 + 4.6 + 35 * PT
    h += max(_rows([x[2]], 43, 7.5) for x in b["strip"]) * 10 * PT - 10 * PT + max(_rows([B(x[1])], 43, 12) for x in b["strip"]) * 15 * PT - 15 * PT
    h += 3 + 5 + line + many(b["first"], WIDE - 7.5) if b["first"] else 0
    h += sum(3.6 + max(line, many(b[k] + ([b["said"]] if k == "why" and b["said"] else []), text)) for k, _ in SECTIONS if b[k])
    src = _sources(b)
    return h + (3.6 + sum(_rows([f"00 {_t(u, 200)}"], text, 7) for u in src) * 9 * PT if src else 0) + 1.6 + (30 if most else 20) * PT


def _about(b: dict) -> str:
    return " · ".join(x for x in (b["trade"], b["place"], b["website"], f"{b['phone']} ({b['where']})" if b["phone"] else "", "" if b["status"] == "new" else b["status"]) if x)


def fit(b: dict) -> dict:
    """The same page with the least useful items left out until it fits, and a line that says what is missing."""
    b, full = dict(b), {k: len(b[k]) for k in CALLED}
    b["notes"] = b["notes"][:3]
    for k, least in KEEP if _tall(b, len(b["notes"]) < full["notes"]) > HIGH else ():
        while len(b[k]) > least and _tall(b) > HIGH:
            b[k] = b[k][:-1]
    gone = [f"{n} {CALLED[k][n > 1]}" for k in CALLED if (n := full[k] - len(b[k]))]
    return b | {"gone": gone}


def _html(item: list, src: list[str]) -> str:
    out = ""
    for p in item:
        out += f'&nbsp;<a href="{escape(p)}" target="_blank" rel="noopener noreferrer">[{src.index(p) + 1}]</a>' if isinstance(p, Ref) else f"<b>{escape(p)}</b>" if isinstance(p, B) else f'<span class="s">{escape(p)}</span>' if isinstance(p, Soft) else escape(p)
    return f"<li>{out}</li>"


def page(b: dict, n: int = 0) -> str:
    b = fit(b)
    src, today = _sources(b), _day(time.time())
    web = f'<a href="{escape(b["link"])}" target="_blank" rel="noopener noreferrer">{escape(b["website"])}</a>' if b["link"] else escape(b["website"])
    items = lambda k: "<ul>" + "".join(_html(i, src) for i in b[k] + ([b["said"]] if k == "why" and b["said"] else [])) + "</ul>"  # noqa: E731
    about = " · ".join(x for x in (escape(b["trade"]), escape(b["place"]), web, f"<b>{escape(b['phone'])}</b> ({b['where']})" if b["phone"] else "", "" if b["status"] == "new" else escape(b["status"])) if x)
    out = [f'<div class="page"><div class="top"><span>Company brief{f" {n}" if n else ""}</span><span>{today}</span></div><h1>{escape(b["name"])}</h1><p>{about}</p>']
    if b["first"]:
        out.append(f'<div class="first"><h2>Check first</h2>{items("first")}</div>')
    out.append('<div class="strip">' + "".join(f"<div><span>{escape(k)}</span><b>{escape(v)}</b><span>{escape(more)}</span></div>" for k, v, more in b["strip"]) + "</div>")
    out += [f"<section><h2>{escape(title)}</h2>{items(k)}</section>" for k, title in SECTIONS if b[k]]
    if src:
        out.append('<section class="src"><h2>Sources</h2><ol>' + "".join(f'<li>{i} <a href="{escape(u)}" target="_blank" rel="noopener noreferrer">{escape(_t(u, 200))}</a></li>' for i, u in enumerate(src, 1)) + "</ol></section>")
    gone = f"Left out to fit one page: {', '.join(b['gone'])}. Levi has them. " if b["gone"] else ""
    gone += "Words cut short end in “…”. " if any(p.endswith(("…", "…”")) for k in ("first", *(k for k, _ in SECTIONS)) for i in b[k] for p in i) else ""
    return "".join(out) + f'<p class="end">{gone}Made by Levi from stored public sources, without AI. Estimates are ranges, not facts. “No sale found” does not mean independent.</p></div>'


def _document(title: str, pages: list[str]) -> str:
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{CSP}"><meta name="referrer" content="no-referrer"><meta name="viewport" content="width=800">'
            f'<title>{escape(title)}</title><style>{CSS}</style></head><body><p class="hint">Print with Ctrl+P, or ⌘P on a Mac. To keep a file, choose “Save as PDF” there.</p>{"".join(pages)}</body></html>')


def one(levi, cid: int, notes: bool = True) -> str:
    b = facts(levi, cid, notes=notes)
    return _document(f"{b['name']}: company brief", [page(b)])


def pack(levi, n: int, thesis: str | None = None, notes: bool = True, everything: list[dict] | None = None) -> tuple[str, int]:
    """The first n of the call list, in its order: one page with all of them, then a page for each. (html, how many)"""
    if not 1 <= n <= MOST:
        raise ValueError(f"a call pack holds 1 to {MOST} companies")
    calls = reader.call_list(levi, thesis, everything)
    if not calls:
        raise ValueError("there is nobody on the call list yet: run `levi read` first, or choose another thesis")
    crm = levi.db.known_matcher()
    got = [facts(levi, r["id"], r["also"], notes, crm) for r in calls[:n]]
    cells = lambda b, i: (("a", str(i), 0), ("b", b["name"], 1), ("c", b["place"], 0), ("d", b["phone"] or "", 0), ("e", b["strip"][0][1], 0), ("f", b["strip"][1][1].replace("Not known", "").replace("About ", "~"), 0), ("", b["short"] or _some(b["words"], room[""]), bool(b["short"])))  # noqa: E731
    room = {"a": 4.4, "b": 44.4, "c": 25.4, "d": 22.4, "e": 24.4, "f": 9.4, "": 42}
    head = "".join(f'<th class="{k}">{t}</th>' for k, t in zip(room, ("", "Company", "Place", "Phone", "Revenue estimate", "People", "Check first, or what its site says")))
    rows = "".join("<tr>" + "".join(f'<td class="{k}">{"<b>" * bold}{escape(_cut(v, room[k], 8, bool(bold)))}{"</b>" * bold}</td>' for k, v, bold in cells(b, i)) + "</tr>" for i, b in enumerate(got, 1))
    title = "Call pack" + (f": {_t(thesis.replace('-', ' '), 60)}" if thesis else "")
    front = (f'<div class="page"><div class="top"><span>Levi</span><span>{_day(time.time())}</span></div><h1>{escape(title)}</h1><p>The first {len(got)} of {len(calls)} on the call list, in its order. A page for each follows, with its sources. '
             f'Revenue is an estimate, not the company\'s figure. People are counted in a staff plan or a loan record, so some may be missing. Nobody here is known to be independent: ask.</p><table><tr>{head}</tr>{rows}</table></div>')
    return _document(title, [front, *(page(b, i) for i, b in enumerate(got, 1))]), len(got)
