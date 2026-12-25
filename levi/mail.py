"""The weekly email: what each person has to do, one message a week, only to people who asked for it.

Set SMTP_HOST and SMTP_FROM on the server (and SMTP_USER, SMTP_PASSWORD, SMTP_PORT, SMTP_TLS=starttls|ssl|none). Nothing here
is ever sent to a company: Levi drafts outreach, a person sends it."""
from __future__ import annotations

import json
import os
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from html import escape

from . import digest as D
from . import search
from .intel import AVOID, KINDS

DAY = 86400
ADDRESS = re.compile(r"[^@\s<>,;\"]+@[^@\s<>,;\"]+\.[^@\s<>,;\".]{2,}")


def ready() -> bool:
    return bool(os.environ.get("SMTP_HOST") and os.environ.get("SMTP_FROM"))


def send(to: str, subject: str, text: str, html: str) -> None:
    host, sender = os.environ.get("SMTP_HOST"), os.environ.get("SMTP_FROM")
    if not host or not sender:
        raise ValueError("email is not set up on the server: SMTP_HOST and SMTP_FROM are needed")
    if not ADDRESS.fullmatch(to):
        raise ValueError("that is not an email address")
    port = int(os.environ.get("SMTP_PORT") or 587)
    how = (os.environ.get("SMTP_TLS") or ("ssl" if port == 465 else "starttls")).lower()
    user, password = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASSWORD")
    if how not in ("ssl", "starttls", "none"):
        raise ValueError("SMTP_TLS must be starttls, ssl or none")
    if how == "none" and user:
        raise ValueError("SMTP_TLS=none would send the mail password unprotected, so Levi will not")
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, to, " ".join(subject.split())[:200]
    m["Date"], m["Message-ID"] = formatdate(localtime=True), make_msgid(domain=sender.rsplit("@")[-1].strip("> ") or "levi")
    m.set_content(text)
    m.add_alternative(html, subtype="html")
    try:
        safe = ssl.create_default_context()
        with (smtplib.SMTP_SSL(host, port, timeout=30, context=safe) if how == "ssl" else smtplib.SMTP(host, port, timeout=30)) as s:
            if how == "starttls":
                s.starttls(context=safe)
            if user:
                s.login(user, password or "")
            s.send_message(m)
    except smtplib.SMTPAuthenticationError:
        raise RuntimeError("the mail server does not accept SMTP_USER and SMTP_PASSWORD") from None
    except (OSError, smtplib.SMTPException) as e:
        raise RuntimeError(f"the mail server did not take the message ({type(e).__name__})") from None


def build(levi, user: dict, days: int = 7) -> dict | None:
    """One person's week, or None when there is nothing to say."""
    db, d, everything = levi.db, D.build(levi, None, days), search.rows(levi)
    who, mine = {r["id"]: r["assignee"] for r in everything}, user.get("id")
    due = [f for f in d["follow_ups"] if who.get(f["id"]) in (None, mine)]
    views = []
    for v in db.all("SELECT * FROM views WHERE COALESCE(user_id,0)=? ORDER BY name", mine or 0):
        seen = db.one("SELECT ids FROM view_seen WHERE view_id=? AND user_id=?", v["id"], mine or 0)
        now = search.find(levi, json.loads(v["filters"]), everything)
        fresh = [r for r in now if r["id"] not in set(json.loads(seen["ids"]))] if seen else []
        if fresh:
            views.append({"name": v["name"], "total": len(fresh), "rows": [{"id": r["id"], "name": r["name"], "why": f"alpha {r['alpha']}"} for r in fresh[:5]]})
    sections = [
        ("Follow up", [{"id": f["id"], "name": f["name"], "why": f["why"]} for f in due[:15]]),
        *[(f"New in “{v['name']}”" + (f" ({v['total']}, the first 5)" if v["total"] > 5 else ""), v["rows"]) for v in views],
        ("Possible sales and deals: look before you call", [{"id": e["company_id"], "name": e["name"], "why": e["title"], "url": e["url"]}
                                                          for k, items in d["tells"].items() if k in AVOID for e in items][:10]),
        ("Good news worth a call", [{"id": e["company_id"], "name": e["name"], "why": f"{KINDS[k][0]}: {e['title']}", "url": e["url"]}
                                    for k, items in d["tells"].items() if k not in AVOID for e in items][:10]),
        ("Big movers", [{"id": m["id"], "name": m["name"], "why": f"alpha {'up' if m['delta'] > 0 else 'down'} {abs(m['delta'])} to {m['alpha']}"} for m in d["movers"][:5]])]
    sections = [(t, rows) for t, rows in sections if rows]
    if not sections:
        return None
    n = [f"{len(due)} follow-up{'s' * (len(due) != 1)} due"] if due else []
    fresh = sum(v["total"] for v in views)
    n += [f"{fresh} new match{'es' * (fresh != 1)}"] if fresh else []
    return {"subject": "Levi, this week: " + (", ".join(n) or f"news on {len({r['id'] for _, rows in sections for r in rows})} companies"), "sections": sections}


def render(week: dict, name: str, base: str | None) -> tuple[str, str]:
    """(plain text, HTML). Names and headlines come from the open web, so all of it is escaped."""
    def page(r):
        return f"{base}/#targets?company={r['id']}" if base else None

    def web(u):
        return u if re.match(r"https?://", u or "") else None
    text, html = [f"Hello {name},", ""], []
    for title, rows in week["sections"]:
        text += [title.upper()]
        html.append(f'<h2 style="font-size:15px;margin:26px 0 6px">{escape(title)}</h2>')
        for r in rows:
            src = web(r.get("url"))
            text.append(f"- {r['name']}: {r['why']}" + "".join(f"\n  {u}" for u in (src, page(r)) if u))
            head = f'<a href="{escape(page(r))}" style="color:#a8480a">{escape(r["name"])}</a>' if base else f"<b>{escape(r['name'])}</b>"
            why = f'<a href="{escape(src)}" style="color:#60646e">{escape(r["why"])}</a>' if src else escape(r["why"])
            html.append(f'<p style="margin:0 0 7px">{head}<br><span style="color:#60646e">{why}</span></p>')
        text.append("")
    foot = "Headlines are sorted by rules and can be misread: open the link first. You asked for this email in Levi, and can turn it off under Settings."
    return "\n".join(text + [foot]) + "\n", (
        '<!doctype html><html lang="en"><body style="margin:0;padding:24px;background:#fff;color:#17181c;font:14px/1.5 system-ui,sans-serif"><div style="max-width:600px">'
        f"<p style='margin:0'>Hello {escape(name)},</p>{''.join(html)}<p style='margin:28px 0 0;color:#60646e;font-size:12.5px'>{escape(foot)}</p></div></body></html>")


def readers(levi) -> list[dict]:
    """People who asked for it. Without accounts, the one address saved in Settings."""
    out = levi.db.all("SELECT id, name, email, mailed FROM users WHERE weekly=1 AND disabled=0")
    solo = levi.db.pref("weekly_to")
    if solo and not levi.db.one("SELECT 1 x FROM users"):
        out.append({"id": None, "name": "there", "email": solo, "mailed": levi.db.pref("weekly_mailed")})
    return out


def one(levi, user: dict) -> bool:
    week = build(levi, user)
    if not week:
        return False
    send(user["email"], week["subject"], *render(week, user["name"], levi.s.public_url))
    if user["id"] is None:
        levi.db.set_pref("weekly_mailed", time.time())
    else:
        levi.db.write("UPDATE users SET mailed=? WHERE id=?", time.time(), user["id"])
    return True


def everyone(levi) -> str:
    """A job that is interrupted and run again does not write to anyone twice within half a day."""
    sent, quiet, failed = 0, 0, []
    todo = [u for u in readers(levi) if time.time() - (u["mailed"] or 0) > DAY / 2]
    for u in todo:
        try:
            ok = one(levi, u)
            sent, quiet = sent + ok, quiet + (not ok)
        except (RuntimeError, ValueError) as e:
            failed.append(f"{u['email']}: {e}")
            levi.log(failed[-1])
    if failed and not sent:
        raise RuntimeError(failed[0])
    return f"Sent to {sent} {'person' if sent == 1 else 'people'}." + (f" {quiet} had nothing new, so no email." if quiet else "") + (f" Not sent: {'; '.join(failed)}." if failed else "")
