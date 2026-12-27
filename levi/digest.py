"""The Monday-morning view: what changed, what to do, whom to leave alone. Zero tokens."""
from __future__ import annotations

import json
import time
import urllib.request

from . import results
from .intel import AVOID, KINDS

DAY = 86400


def build(levi, thesis: str | None = None, days: int = 7, min_delta: float = 2.0, limit: int = 10) -> dict:
    db, now = levi.db, time.time()
    since = now - days * DAY
    board = [r for r in db.leaderboard(thesis, limit=100_000, include_passed=False) if not r["owned"]]
    in_crm, called = db.known_matcher(), {k for k, v in results.latest(db).items() if v["final"]}
    was = db.scores_at(since)
    events = [e for e in db.events(since=since, thesis=thesis) if e["status"] != "passed"]
    # a sale headline stays relevant for months, long after it leaves this week's news
    flagged = {}
    for e in db.events(since=now - 180 * DAY, thesis=thesis):
        if e["kind"] in AVOID and e["company_id"] not in flagged:
            flagged[e["company_id"]] = KINDS[e["kind"]][0].lower()

    for r in board:  # a sale shown on the buyer's own page does not expire like a headline
        if (db.latest_signals(r["id"]).get("_owner") or {}).get("verdict") == "sold":
            flagged[r["id"]] = "already sold"

    def row(r, **kw):
        return {"id": r["id"], "name": r["name"], "alpha": r["alpha"], "status": r["status"],
                "warning": flagged.get(r["id"])} | kw

    movers = [row(r, delta=round(r["alpha"] - was[r["id"]], 1)) for r in board if r["id"] in was]
    movers = sorted((m for m in movers if abs(m["delta"]) >= min_delta), key=lambda m: -abs(m["delta"]))
    tells: dict[str, list] = {k: [] for k in KINDS}
    for e in events:
        tells.setdefault(e["kind"], []).append({k: e[k] for k in ("company_id", "name", "title", "url", "ts")})
    return {
        "days": days, "thesis": thesis, "tracked": len(board), "generated": now,
        "follow_ups": follow_ups(levi, thesis, now),
        "first_calls": [row(r, reasons=json.loads(r["card"]).get("reasons", [])[:2]) for r in board
                        if r["status"] in ("new", "watching") and r["id"] not in flagged and r["id"] not in called and not r["no_contact"]
                        and not in_crm(r["name"], r["website"])][:5],
        "new": [row(r) for r in board if r["first_seen"] >= since][:limit],
        "movers": movers[:limit], "tells": {k: v[:limit] for k, v in tells.items() if v},
        "thin": sum(1 for r in board if r["coverage"] < 0.25),
    }


def follow_ups(levi, thesis: str | None = None, now: float | None = None, quiet_days: int = 21) -> list[dict]:
    """Due reminders, plus companies marked contacted that nobody has touched for three weeks."""
    now, out, latest, due = now or time.time(), [], {}, {}
    for t in levi.db.touches():  # newest first
        latest.setdefault(t["company_id"], t["ts"])
        if t["company_id"] not in due:  # the latest entry decides: logging a call clears the old reminder
            due[t["company_id"]] = t["due"]
    for c in levi.db.companies(thesis):
        if c["status"] == "passed":
            continue
        d, last = due.get(c["id"]), latest.get(c["id"])
        if d and d <= now:
            out.append({"id": c["id"], "name": c["name"], "why": f"follow-up was due {time.strftime('%d %b', time.gmtime(d))}", "at": d})
        elif not d and c["status"] == "contacted" and now - (last or c["updated"]) > quiet_days * DAY:
            quiet = int((now - (last or c["updated"])) / DAY)
            out.append({"id": c["id"], "name": c["name"], "why": f"contacted, then quiet for {quiet} days", "at": last or c["updated"]})
    return sorted(out, key=lambda x: x["at"])


def to_md(d: dict) -> str:
    L = [f"# Levi digest: last {d['days']} days", "",
         f"{d['tracked']} companies tracked" + (f" for {d['thesis']}" if d["thesis"] else "") + ".", ""]

    def section(title, lines):
        if lines:
            L.extend([f"## {title}", ""] + lines + [""])

    def flag(r):
        return f" (careful: {r['warning']})" if r.get("warning") else ""

    section("Follow up", [f"- **{f['name']}**: {f['why']}" for f in d["follow_ups"]])
    section("Best first calls", [f"- **{r['name']}** (alpha {r['alpha']}): {'; '.join(r['reasons']) or 'no strong signal yet'}"
                                 for r in d["first_calls"]])
    for kind, items in d["tells"].items():
        label, meaning = KINDS.get(kind, (kind, ""))
        section(f"{label} ({meaning})", [f"- **{e['name']}**: {_link(e['title'], e['url'])}" for e in items])
    section("Movers", [f"- {'Up' if m['delta'] > 0 else 'Down'} {abs(m['delta'])}: **{m['name']}** (alpha {m['alpha']}){flag(m)}" for m in d["movers"]])
    section("New this period", [f"- **{r['name']}** (alpha {r['alpha']}){flag(r)}" for r in d["new"]])
    if d["thin"]:
        L += [f"{d['thin']} companies are scored on less than a quarter of the evidence. `levi explain <company>` "
              "shows what to find out first.", ""]
    if d["tells"]:
        L.append("Headlines are sorted by rules and can be misread. Open the link before acting on one.")
    return "\n".join(L).rstrip() + "\n"


def _link(title, url):
    title = title.replace("[", "(").replace("]", ")")
    return f"[{title}]({url})" if url and url.startswith("http") else title


def post_slack(webhook: str, md: str) -> None:
    """Post to an incoming webhook the user configured. Slack wants *bold* and <url|text>."""
    import re
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"<\2|\1>", md.replace("&", "&amp;"))
    text = re.sub(r"^#+ (.+)$", r"*\1*", re.sub(r"\*\*(.+?)\*\*", r"*\1*", text), flags=re.M)
    req = urllib.request.Request(webhook, data=json.dumps({"text": text[:39000]}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        if r.status != 200:
            raise RuntimeError(f"Slack answered {r.status}")
