"""How the calls went, and whether the call list was right. No AI.

A caller's words are a claim: "already sold" is shown and counted, but it never changes a company's ownership or status. What Levi
knew about the company is kept with every result, because it changes later and the question is what it was worth at the time."""
from __future__ import annotations

import csv
import io
import json
import math
import re
import threading
import time
from pathlib import Path

from .db import slugify
from .sites import STATE

OUTCOMES = {"good": "Good target", "not_interested": "Not interested", "sold": "Already sold", "wrong_trade": "Wrong trade",
            "closed": "Closed", "no_answer": "No answer", "wrong_number": "Wrong number"}
REACHED = ("good", "not_interested", "sold", "wrong_trade", "closed")  # the call settled what this company is
LEAST = 10  # reached companies in a group before its share means anything
HIGH = 5  # points; family owned (3) and 25 years old (2) gets there

# Whole phrases only: a cell Levi does not fully understand goes back to the person.
PHRASES = {
    "good": r"(?:a )?(?:good|great)(?: (?:target|fit|one|lead|company))?|(?:very )?interested",
    "not_interested": r"(?:not|no|isnt|is not)(?: an?y?)? ?(?:interest(?:ed)?|for sale|selling|looking to sell)(?: in selling)?|(?:does not|doesnt|do not|dont) want to sell|declined",
    "sold": r"(?:(?:already|was|has|been|they|recently|just) )*(?:sold|acquired|bought)(?: out)?(?: already)?",
    "wrong_trade": r"(?:wrong|different|another|other) (?:trade|industry|business|sector|line of business)",
    "closed": r"(?:(?:permanently|they|has|is|now) )*(?:closed|shut)(?: down| for good| permanently)?|out of business|no longer in business|went out of business|defunct",
    "no_answer": r"(?:no|didnt|did not|nobody|no one|not|never) (?:answer(?:ed)?|pick(?:ed)? up|reply|response|replied)|(?:left (?:an? )?)?(?:voice ?mail|message)|l?vm|line busy|busy",
    "wrong_number": r"(?:wrong|bad|old|dead) (?:phone(?: number)?|number|no)|(?:(?:phone |number )?(?:is )?)(?:disconnected|not in service|out of service|no longer in service)"}
SOLD_TO = re.compile(r"(?:(?:already|was|has|been|they|recently|just) )*(?:sold (?:to|in)|(?:acquired|bought) (?:by|in)) .+")
NOT_THIS = re.compile(r"(?:they |are |is |it )*(?:not|no|dont do|do not do|doesnt do|does not do)(?: an?| in| doing| into| any)? (.+?)(?: (?:company|business|contractors?|work|firm|shop|clinic|services?))*")
TRADES = set("hvac heating cooling air conditioning ac refrigeration plumbing plumber plumbers roofing roofer roofers electrical electrician electricians landscaping "
             "landscaper painting painter flooring paving concrete masonry carpentry fencing pest control pool pools septic veterinary vet vets dental dentist machine "
             "machining welding printing trucking towing auto repair restaurant bakery pharmacy accounting insurance security janitorial cleaning and or".split())
UNSURE = re.compile(r"\?|\b(?:maybe|perhaps|possibly|probably|might|may|unsure|not sure|i think|seems)\b")
ONE_AT_A_TIME = threading.Lock()
LEGAL = set("inc llc ltd co corp corporation company lp llp pllc pc".split())


def understand(text: str) -> tuple[str | None, bool]:
    """(outcome, does the text say more than that?) or (None, False). 'sold to Apex' and 'not HVAC' are worth keeping as a note."""
    t = " ".join(re.sub(r"[^a-z0-9?]+", " ", re.sub(r"['’]", "", str(text or "").lower())).split())
    if not t or UNSURE.search(t):
        return None, False
    for k, p in PHRASES.items():
        if t in (k.replace("_", " "), OUTCOMES[k].lower()) or re.fullmatch(p, t):
            return k, False
    if SOLD_TO.fullmatch(t):
        return "sold", True
    m = NOT_THIS.fullmatch(t)
    return ("wrong_trade", True) if m and set(m[1].split()) <= TRADES else (None, False)


# ---------------------------------------------------------------- recording
def knew(r: dict) -> dict:
    """What the call list knew about this company, from its row in search.rows."""
    s = r["site"]
    return {"website": bool(s), "filing": not s and bool((r["plan"] or {}).get("phone")), "look": bool(r["look"]), "sale": bool(r["sold"] or r["maybe_sold"]),
            "family": any(f["kind"] == "family" and "family" in str(f["value"]).lower() for f in s["facts"]) if s else None,
            "points": s["points"] if s else None, "alpha": r["alpha"]}


def _row(levi, cid: int) -> dict:
    from . import search
    if not levi.db.one("SELECT 1 x FROM scores WHERE company_id=?", cid):
        levi.score_company(cid)  # an imported company nobody scored yet is not on the board
    return next(r for r in search.rows(levi) if r["id"] == cid)


def record(levi, cid: int, outcome: str, note: str = "", who: str | None = None, source: str = "", row: dict | None = None) -> str:
    """Adds one result. Status and ownership stay as they are: a person sets those."""
    if outcome not in OUTCOMES:
        raise ValueError("say how the call went: " + ", ".join(v.lower() for v in OUTCOMES.values()))
    db, note, label = levi.db, " ".join(str(note or "").split())[:500], OUTCOMES[outcome]
    known = knew(row or _row(levi, cid))
    # logging a call clears the reminder to make it, unless nobody answered
    due = (db.one("SELECT due FROM touches WHERE company_id=? ORDER BY ts DESC, id DESC", cid) or {}).get("due") if outcome == "no_answer" else None
    db.write("INSERT INTO results (company_id,outcome,note,knew,who,source,ts) VALUES (?,?,?,?,?,?,?)", cid, outcome, note, json.dumps(known), who, source, time.time())
    db.add_touch(cid, "call", f"Call result: {label.lower()}{', as told on the call' if outcome == 'sold' else ''}." + (f" {note}" if note else ""), due, who)
    return label


def undo(levi, cid: int, who: str | None = None) -> str:
    """Takes back the newest result, for one saved by mistake. It stays in the company's history and out of the counts."""
    r = levi.db.one("SELECT * FROM results WHERE company_id=? AND undone=0 ORDER BY ts DESC, id DESC", cid)
    if not r:
        raise ValueError("no call result to take back")
    levi.db.write("UPDATE results SET undone=1 WHERE id=?", r["id"])
    levi.db.add_touch(cid, "note", f"Took back the call result: {OUTCOMES[r['outcome']].lower()}.", None, who)
    return OUTCOMES[r["outcome"]]


def latest(db) -> dict[int, dict]:
    """{company: the result that counts}: the newest one that is not "no answer", or else the newest "no answer"."""
    out: dict = {}
    for r in db.all("SELECT * FROM results WHERE undone=0 ORDER BY ts, id"):
        old, final = out.get(r["company_id"]), r["outcome"] != "no_answer"
        tries = (old["tries"] if old else 0) + (not final)
        if old and old["final"] and not final:
            old["tries"] = tries
            continue
        out[r["company_id"]] = {"outcome": r["outcome"], "label": OUTCOMES[r["outcome"]], "note": r["note"], "who": r["who"], "ts": r["ts"], "final": final, "tries": tries,
                                "knew": json.loads(r["knew"] or "{}")}
    return out


def called(levi, thesis: str | None = None, everything: list[dict] | None = None) -> list[dict]:
    """Every company with a result, newest first, in the shape of the call list."""
    from . import reader, search
    rows = [r for r in (search.rows(levi) if everything is None else everything) if r["result"] and (not thesis or r["thesis"] == thesis)]
    empty = {"facts": [], "phone": None, "points": 0, "ts": None, "unread": True}
    return [r | {"site": r["site"] or (reader._filed(r) if (r["plan"] or {}).get("phone") else empty), "also": []} for r in sorted(rows, key=lambda r: -r["result"]["ts"])]


# ---------------------------------------------------------------- a filled-in spreadsheet
def _state(s) -> str:
    s = " ".join(str(s or "").replace(".", "").lower().split())
    return next((k for k, v in STATE.items() if v.lower() == s), s.upper())


def _names(name: str) -> tuple[str, str]:
    full = slugify(name.replace("&", " and "))
    w = full.split("-")
    w = w[1:] if w[0] == "the" and len(w) > 1 else w
    while len(w) > 1 and w[-1] in LEGAL:
        w = w[:-1]
    return full, "-".join(w)


def _match(index: dict, name: str, state: str) -> tuple[dict | None, str]:
    why = "no company of that name is tracked"
    for key in dict.fromkeys(_names(name)):
        hit = list({c["id"]: c for c in index.get(key, [])}.values())
        fits = [c for c in hit if c["st"] == state] if state else hit
        fits = fits or [c for c in hit if not c["st"]]
        if len(fits) == 1:
            return fits[0], ""
        if fits:
            return None, "more than one company fits that name" + ("" if state else ": add the state")
        if hit:
            why = f"Levi has that name in {', '.join(sorted({c['st'] for c in hit}))}, not {state}"
    return None, why


def decode(raw: bytes) -> str:
    if raw[:2] == b"PK":
        raise ValueError("that is an Excel workbook: save it as CSV first")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")  # what Excel on Windows writes


def import_sheet(levi, text: str, who: str | None = None) -> dict:
    """Reads the results somebody typed into the file of `levi calls --csv`. What it cannot match or understand is listed, never guessed.
    A result already recorded for that company is not added again, so the same file can be read twice."""
    from . import search
    text = text.lstrip("\ufeff")
    first = text.split("\n", 1)[0]
    rd = csv.DictReader(io.StringIO(text, newline=""), delimiter=max(",;\t", key=first.count))
    cols = {re.sub(r"[^a-z]+", " ", (f or "").lower()).strip(): f for f in rd.fieldnames or []}
    name, state, said, more = (next((cols[k] for k in names if k in cols), None) for names in
                               (("company", "company name", "name"), ("state",), ("result", "call result", "outcome"), ("result note", "result notes", "note", "notes")))
    if not name or not said:
        raise ValueError("this needs a column called company and one called result, as in the file from `levi calls --csv`")
    out: dict = {"filled": 0, "blank": 0, "added": [], "same": 0, "problems": []}
    with ONE_AT_A_TIME:  # two people sending the same file at once: the second one finds the work done
        index: dict = {}
        for c in levi.db.all("SELECT id, name, state FROM companies"):
            for key in dict.fromkeys(_names(c["name"])):
                index.setdefault(key, []).append(c | {"st": _state(c["state"])})
        board = {r["id"]: r for r in search.rows(levi)}
        before: dict = {}
        for r in levi.db.all("SELECT company_id, outcome, note FROM results"):
            before.setdefault(r["company_id"], []).append((r["outcome"], r["note"]))
        now, here = {k: v["outcome"] for k, v in latest(levi.db).items()}, {}
        for r in rd:
            who_, what = (r.get(name) or "").strip(), (r.get(said) or "").strip()
            note = " ".join(((r.get(more) if more else "") or "").split())[:500]
            if not what and not note:
                out["blank"] += 1
                continue
            out["filled"] += 1

            def no(why):
                out["problems"].append({"line": rd.line_num, "company": who_, "result": what, "why": why})
            if not what:
                no("there is a note but no result")
                continue
            c, why = _match(index, re.sub(r"^'(?=[=+\-@])", "", who_), _state(r.get(state) if state else ""))
            outcome, says_more = understand(what)
            if not c or not outcome:
                no(why if not c else "not a result Levi knows: use " + ", ".join(v.lower() for v in OUTCOMES.values()))
                continue
            if says_more:
                note = f"{what}. {note}".strip() if note else what
                note = " ".join(note.split())[:500]
            if outcome != "no_answer":
                if here.setdefault(c["id"], outcome) != outcome:
                    no(f"another line gives {OUTCOMES[here[c['id']]].lower()} for the same company")
                    continue
            old = before.setdefault(c["id"], [])
            if any(o == outcome and (n == note or not note) for o, n in old):
                out["same"] += 1
                if outcome != "no_answer" and now.get(c["id"]) != outcome:
                    no("this was recorded before and changed since: use `levi called` to set it again")
                continue
            record(levi, c["id"], outcome, note, who, "spreadsheet", board.get(c["id"]))
            old.append((outcome, note))
            now[c["id"]] = outcome if outcome != "no_answer" else now.get(c["id"], outcome)
            out["added"].append({"id": c["id"], "name": c["name"], "label": OUTCOMES[outcome]})
    return out


def import_text(r: dict) -> str:
    L = [f"{len(r['added'])} results recorded, {r['same']} were recorded before, {r['blank']} lines have none yet."]
    L += [f"  {x['name']}: {x['label'].lower()}" for x in r["added"]]
    if r["problems"]:
        L += ["", "Not recorded, for you to look at:"] + [f"  line {p['line']}, {p['company'] or 'no name'}, \"{p['result']}\": {p['why']}" for p in r["problems"]]
    return "\n".join(L)


# ---------------------------------------------------------------- was the list right?
def wilson(good: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """The range the true share is likely in (95%). Honest with few calls, where good/n is not."""
    p, d = good / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, mid - half), min(1.0, mid + half)


# (question, [(group, does it belong?)]); a company none of them fits is left out of that question
SPLITS = [
    ("What Levi had read", [("Its website", lambda k: k.get("website")), ("Only a phone number from a filing", lambda k: k.get("filing")),
                            ("Neither", lambda k: not k.get("website") and not k.get("filing"))]),
    ("Marked look first", [("Yes", lambda k: k.get("look")), ("No", lambda k: not k.get("look"))]),
    ("Possible sale flagged", [("Yes", lambda k: k.get("sale")), ("No", lambda k: not k.get("sale"))]),
    ("Website says family owned", [("Yes", lambda k: k.get("family") is True), ("No", lambda k: k.get("family") is False)]),
    ("Points, where a website was read", [(f"{HIGH} or more", lambda k: k.get("points") is not None and k["points"] >= HIGH),
                                         (f"Under {HIGH}", lambda k: k.get("points") is not None and k["points"] < HIGH)])]


def _count(rows: list[dict]) -> dict:
    reached, good = sum(r["outcome"] in REACHED for r in rows), sum(r["outcome"] == "good" for r in rows)
    out = {"called": len(rows), "reached": reached, "good": good, "share": None, "low": None, "high": None}
    if reached >= LEAST:
        lo, hi = wilson(good, reached)
        out |= {"share": round(good / reached, 3), "low": round(lo, 3), "high": round(hi, 3)}
    return out


def report(levi, thesis: str | None = None) -> dict:
    ours = {c["id"] for c in levi.db.companies(thesis)}
    rows = [r for cid, r in latest(levi.db).items() if cid in ours]
    out = _count(rows) | {"thesis": thesis, "least": LEAST, "splits": [],
                          "outcomes": [{"outcome": k, "label": v, "n": sum(r["outcome"] == k for r in rows)} for k, v in OUTCOMES.items()]}
    for title, groups in SPLITS:
        g = [{"label": label} | _count([r for r in rows if fits(r["knew"])]) for label, fits in groups]
        g = [x for x in g if x["called"]]
        sure = [x for x in g if x["share"] is not None]
        says = f"Too few calls to compare: at least two groups need {LEAST} reached." if len(sure) < 2 else \
            "A clear difference: the ranges do not touch." if any(a["low"] > b["high"] for a in sure for b in sure) else "No clear difference yet: the ranges overlap."
        out["splits"].append({"title": title, "groups": g, "says": says, "sure": len(sure) > 1})
    return out


def _share(x: dict) -> str:
    return "too few calls to say" if x["share"] is None else f"{x['share']:.0%} good, likely between {x['low']:.0%} and {x['high']:.0%}"


def to_text(r: dict) -> str:
    if not r["called"]:
        return "No call has been recorded yet. Use `levi called \"<Company>\" <result>`, or fill in the file of `levi calls --csv` and read it with `levi results --import FILE`."
    L = [f"{r['called']} companies called, {r['reached']} reached, {r['good']} good targets: {_share(r)}.",
         "  " + ", ".join(f"{o['n']} {o['label'].lower()}" for o in r["outcomes"] if o["n"]),
         "", "By what Levi knew when the result was recorded:"]
    some = any(s["sure"] for s in r["splits"])
    L += [] if some else [r["splits"][0]["says"]]
    for s in r["splits"]:
        L += ["", f"{s['title']}. {s['says']}" if some else s["title"]]
        L += [f"  {g['label']}: {g['called']} called, {g['reached']} reached, {g['good']} good" + (f", {_share(g)}" if g["share"] is not None else "") for g in s["groups"]]
    L += ["", "Reached means the call settled what the company is, closed ones included. Each company counts once, by its newest result. What was said on a call is a claim."]
    return "\n".join(L)


def read_file(levi, path: str) -> dict:
    return import_sheet(levi, decode(Path(path).read_bytes()))
