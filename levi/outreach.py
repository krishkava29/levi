"""Outreach prep: real reasons to call this founder now, then (optionally) a short draft. Levi never sends."""
from __future__ import annotations

import json
import re
import time

from . import reader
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
    group = next((f for f in (sig.get("_site") or {}).get("facts") or [] if f["kind"] == "group"), None)
    if group:
        before.append(f"Its website says: {group['quote']} ({group['url']})")
    if first := reader.look(prof, sig.get("_site")):
        before.append(f"{first[0]} ({first[1]})")
    if row["no_contact"]:
        before.insert(0, "They asked not to be contacted")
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


# ---------------------------------------------------------------- what was drafted, sent and answered
TEMPLATE = {"subject": "{company}", "body": "Hello,\n\n{opening}\n\nI am {sender}. We invest in companies like {company} and keep them running the way their owners built them. "
            "Would you be open to a short call in the next weeks? No preparation needed, and no pressure if now is not the time.\n\nBest regards,\n{sender}",
            "follow_up": "Hello,\n\nI wrote to you last week about {company}. If a short call is of interest, tell me a time that suits you. If not, a one-word reply is enough and I will not write again.\n\nBest regards,\n{sender}"}
KINDS = ("email", "letter", "call")
# answer -> (what the person reads, new status, days until the next step or None)
ANSWERS = {"interested": ("Interested", "pipeline", 2), "later": ("Not now, later", None, 90), "no": ("Not interested", "passed", None),
           "stop": ("Asked us not to contact them", "passed", None)}
DAY = 86400


class _Known(dict):
    def __missing__(self, k):
        return "{" + k + "}"


def template(db) -> dict:
    return TEMPLATE | (db.pref("template") or {})


def set_template(db, t: dict) -> None:
    new = {k: str(t.get(k) or "").strip()[:5000] for k in TEMPLATE}
    if not new["body"]:
        raise ValueError("the template needs some text")
    db.set_pref("template", new)


def opening(levi, cid: int) -> dict:
    """One true sentence about this company, with its source. {"text": "", "source": None} when there is none, never a filler."""
    row, sig = levi.db.company(cid), levi.db.latest_signals(cid)
    site = {f["kind"]: f for f in (sig.get("_site") or {}).get("facts") or []}
    if "since" in site and (site["since"]["quote"] and time.gmtime().tm_year - site["since"]["value"] >= 10) and "about" not in site["since"]["text"]:
        return {"text": f"I read on your website that {row['name']} has been in business since {site['since']['value']}.", "source": site["since"]["url"]}
    if "family" in site and "family" in site["family"]["value"]:
        return {"text": f"I read on your website that {row['name']} is family owned.", "source": site["family"]["url"]}
    if "locations" in site and site["locations"]["text"].endswith("locations"):
        return {"text": f"I saw that {row['name']} now has {site['locations']['value']} locations.", "source": site["locations"]["url"]}
    n = sig.get("review_count")
    if (sig.get("review_rating") or 0) >= 4.6 and n and n >= 100:
        return {"text": f"I noticed your {sig['review_rating']:.1f}-star average across {n:,.0f} reviews.", "source": row["website"]}
    return {"text": "", "source": None}


def fill(levi, cid: int, sender: str = "", part: str = "body") -> dict:
    """The firm's template with this company's facts. No AI. Nothing is made up: without a sourced fact the opening stays for a person to write."""
    row, t, o = levi.db.company(cid), template(levi.db), opening(levi, cid)
    v = _Known(company=row["name"], city=row["city"] or "", state=row["state"] or "", sender=sender or "[your name and firm]",
               opening=o["text"] or "[one true sentence about this company]")
    return {"subject": _put(t["subject"], v), "body": _put(t[part], v), "source": o["source"]}


def _put(text: str, v: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(v[m[1]]), text)  # not str.format: a template may reach into objects with that


def save_message(levi, b: dict, who: str | None = None) -> int:
    """A new draft, or changes to one not yet sent."""
    db = levi.db
    kind, subject, body = b.get("kind") or "email", " ".join(str(b.get("subject") or "").split())[:300], str(b.get("body") or "").strip()[:20_000]
    if kind not in KINDS:
        raise ValueError("choose email, letter or call")
    if not body:
        raise ValueError("the draft is empty")
    if b.get("message"):
        m = message(db, b["message"])
        if m["state"] != "draft":
            raise ValueError("that one was already sent")
        db.write("UPDATE messages SET kind=?, subject=?, body=?, changed=? WHERE id=?", kind, subject, body, time.time(), m["id"])
        return m["id"]
    _may_contact(db, b["company"])
    return db.write("INSERT INTO messages (company_id,kind,subject,body,state,who,created,changed) VALUES (?,?,?,?,'draft',?,?,?)",
                    b["company"], kind, subject, body, who, time.time(), time.time()).lastrowid


def _may_contact(db, cid: int) -> None:
    c = db.company(cid)
    if c["no_contact"]:
        raise ValueError(f"{c['name']} asked not to be contacted")


def message(db, mid) -> dict:
    m = db.one("SELECT * FROM messages WHERE id=?", int(mid or 0))
    if not m:
        raise ValueError("that message is gone")
    return m


def sent(levi, mid: int, follow_days: int = 7, who: str | None = None) -> None:
    """A person sent it, in their own mail program. Levi notes it and sets the reminder."""
    db, m = levi.db, message(levi.db, mid)
    if m["state"] != "draft":
        raise ValueError("that one was already marked as sent")
    if not 0 <= follow_days <= 365:
        raise ValueError("remind after 0 to 365 days")
    if "[one true sentence" in m["body"] or "[your name" in m["body"]:
        raise ValueError("the draft still has a blank in [brackets]. Fill it in first")
    _may_contact(db, m["company_id"])
    now = time.time()
    db.write("UPDATE messages SET state='sent', sent=?, changed=? WHERE id=?", now, now, m["id"])
    db.add_touch(m["company_id"], "call" if m["kind"] == "call" else "email" if m["kind"] == "email" else "note",
                 {"email": "Sent an email", "letter": "Sent a letter", "call": "Called"}[m["kind"]] + (f": {m['subject']}" if m["subject"] else ""),
                 now + follow_days * DAY if follow_days else None, who)
    if db.company(m["company_id"])["status"] in ("new", "watching"):
        db.set_status(m["company_id"], "contacted", who=who)


def answered(levi, mid: int, answer: str, note: str = "", who: str | None = None) -> None:
    db, m = levi.db, message(levi.db, mid)
    if answer not in ANSWERS:
        raise ValueError("choose what they answered")
    if m["state"] == "draft":
        raise ValueError("mark it as sent first")
    said, status, days = ANSWERS[answer]
    now, cid = time.time(), m["company_id"]
    db.write("UPDATE messages SET state='answered', answer=?, answered=?, changed=? WHERE id=?", answer, now, now, m["id"])
    db.add_touch(cid, "note", f"They answered: {said.lower()}." + (f" {note.strip()[:2000]}" if note.strip() else ""), now + days * DAY if days else None, who)
    if answer == "stop":
        db.write("UPDATE companies SET no_contact=1 WHERE id=?", cid)
        db.write("DELETE FROM messages WHERE company_id=? AND state='draft'", cid)
    if status and db.company(cid)["status"] != status:
        db.set_status(cid, status, ["not_for_sale"] if status == "passed" else [], said, who)


def discard(levi, mid: int) -> None:
    if message(levi.db, mid)["state"] != "draft":
        raise ValueError("only a draft can be thrown away: what was sent stays on record")
    levi.db.write("DELETE FROM messages WHERE id=?", int(mid))


def board(levi) -> dict:
    """Everything drafted and sent, the ones to act on first."""
    due = {}
    for t in levi.db.touches():
        due.setdefault(t["company_id"], t["due"])  # newest first: the latest entry decides
    out: dict = {"draft": [], "due": [], "waiting": [], "answered": []}
    for m in levi.db.all("SELECT m.*, c.name, c.city, c.state AS st, c.status, c.assignee FROM messages m JOIN companies c ON c.id=m.company_id ORDER BY m.changed DESC"):
        m["due"] = due.get(m["company_id"])
        key = m["state"] if m["state"] != "sent" else "due" if m["due"] and m["due"] <= time.time() else "waiting"
        out[key].append(m)
    n = sum(len(out[k]) for k in ("due", "waiting", "answered"))
    return {"lists": {k: v[:200] for k, v in out.items()}, "counts": {k: len(v) for k, v in out.items()} | {"sent": n},
            "answers": {k: v[0] for k, v in ANSWERS.items()}, "said": {k: sum(m["answer"] == k for m in out["answered"]) for k in ANSWERS}, "template": template(levi.db)}


def board_text(b: dict) -> str:
    L = [f"{b['counts']['sent']} sent, {b['counts']['answered']} answered."]
    for k, t in (("due", "Time to follow up"), ("draft", "Drafts"), ("waiting", "Waiting for an answer"), ("answered", "Answered")):
        L += ["", t] + [f"  no. {m['id']}  {m['name']}: {m['subject'] or m['kind']}" + (f" ({ANSWERS[m['answer']][0].lower()})" if m["answer"] else "") for m in b["lists"][k]] if b["lists"][k] else []
    return "\n".join(L)
