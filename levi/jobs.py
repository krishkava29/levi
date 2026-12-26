"""Background work for the web app: one job at a time, with a log, a call budget, a stop button and schedules.

Jobs live in the database, so a restart loses nothing silently: what was waiting still runs, and what was
running is marked interrupted instead of being quietly paid for twice.
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path

from . import crm, directory, mail, plans, reader
from . import fill as F
from . import hubspot, hunt
from . import owner as OW
from . import register
from . import sites
from .http import Cancelled
from .pipeline import Levi

try:
    import fcntl
except ImportError:  # Windows: no lock, so run only one `levi serve` per folder there
    fcntl = None

LOG_LIMIT = 200_000
KEEP_BACKUPS = 14
EVERY = ("day", "week")


# ---------------------------------------------------------------- what a job can be
def _target(levi, p, thesis_ok=True) -> list[dict]:
    if p.get("company"):
        return levi.db.leaderboard(cid=p["company"]) or [{"id": p["company"]}]
    return levi.db.leaderboard(p.get("thesis"), limit=p.get("top", 20), include_passed=False)


def _run(levi, p):
    rows = levi.run(p["thesis"], enrich_top=p.get("enrich_top", 10), memo_top=p.get("memo_top", 3))
    if not rows:
        return "No companies found. The log above says which step did not answer."
    return f"{len(rows)} companies in this thesis. Highest alpha: " + ", ".join(f"{r['name']} ({r['alpha']})" for r in rows[:5])


def _watch(levi, p):
    r = levi.watch(p.get("thesis"))
    up = [f"{m['name']} {m['delta']:+}" for m in r["movers"] if abs(m["delta"]) >= 2][:10]
    return f"Checked {r['collected']} companies. {len(r['events'])} new things happened. " + ("Movers: " + ", ".join(up) if up else "No score moved by 2 or more.")


def _collect(levi, p):
    found, card = levi.collect_free(p["company"]), levi.score_company(p["company"])
    return f"{len(found)} signals found. Alpha {card.alpha}, score {card.score}."


def _enrich(levi, p):
    levi.enrich(p["company"])
    levi.score_company(p["company"])
    return "Research saved. Estimates and sources are on the company page."


def _memo(levi, p):
    return levi.memo(p["company"]).get("headline") or "Memo saved."


def _fill(levi, p):
    if p.get("company"):
        levi.score_company(p["company"])
    r = F.fill(levi, _target(levi, p), probe=False)
    return F.to_md(r)


def _owner(levi, p):
    return OW.to_md(OW.run(levi, _target(levi, p), ai=bool(p.get("ai")) and levi.llm.backend != "none"))


def _register(levi, p):
    r = register.add(levi, p["sector"], p["state"], p.get("least", 2), p.get("top", 200), p.get("thesis"))
    return register.to_text(r)


def _directory(levi, p):
    r = directory.load(levi)
    known = directory.match(levi)
    plans.attach(levi)
    return f"{r['firms']:,} companies are ready to search." + (f" {len(known)} you already track got their payroll record: {', '.join(known[:10])}." if known else "")


def _plans(levi, p):
    a = plans.load(levi)
    return plans.to_text(a, plans.attach(levi))


def _hunt(levi, p):
    return hunt.to_text(hunt.run(levi, p))


def _sites(levi, p):
    rows = [levi.db.company(r["id"]) for r in _target(levi, p | {"top": p.get("top", 200)})]
    return sites.to_text(sites.run(levi, rows, bool(p.get("search"))))


def _read(levi, p):
    rows = [levi.db.company(r["id"]) for r in _target(levi, p | {"top": p.get("top", 200)})]
    return reader.to_text(reader.run(levi, rows, bool(p.get("search"))))


def _crm(levi, p):
    return crm.sync(levi, p["system"], p.get("company"))


def _email(levi, p):
    return mail.everyone(levi)


def _draft(levi, p):
    from . import outreach as O
    O._may_contact(levi.db, p["company"])
    d = O.draft(levi, p["company"], p.get("sender", ""))
    O.save_message(levi, {"company": p["company"], "kind": "email", "subject": d["subject"], "body": d["email"]}, "AI draft")
    return f"The draft is under Outreach. {d['subject']}"


def _hubspot(levi, p):
    return hubspot.sync(levi, p.get("company"))


def _digest(levi, p):
    from . import digest as D
    hook = os.environ.get("SLACK_WEBHOOK_URL")
    if not hook:
        raise ValueError("SLACK_WEBHOOK_URL is not set on the server")
    D.post_slack(hook, D.to_md(D.build(levi, p.get("thesis"), 7)))
    return "Posted to Slack."


def _backup(levi, p):
    folder = levi.s.home / "backups"
    made = levi.db.backup(folder / f"levi-{time.strftime('%Y%m%d-%H%M%S')}.db")
    for old in sorted(folder.glob("levi-*.db"))[:-KEEP_BACKUPS]:
        old.unlink()
    return f"Saved {made.name} ({made.stat().st_size / 1e6:.1f} MB). Levi keeps the newest {KEEP_BACKUPS}."


#        kind      what the person sees      needs AI  who      function  parameters
KINDS = {
    "run": ("Find companies", True, "analyst", _run, {"thesis": "text!", "enrich_top": 50, "memo_top": 20}),
    "watch": ("Refresh signals and news", False, "analyst", _watch, {"thesis": "text"}),
    "collect": ("Refresh one company", False, "analyst", _collect, {"company": "id!"}),
    "enrich": ("Research a company", True, "analyst", _enrich, {"company": "id!"}),
    "fill": ("Fill missing facts", True, "analyst", _fill, {"company": "id", "thesis": "text", "top": 100}),
    "owner": ("Check who owns it", False, "analyst", _owner, {"company": "id", "thesis": "text", "top": 500, "ai": "flag"}),
    "memo": ("Write a screening memo", True, "analyst", _memo, {"company": "id!"}),
    "register": ("Search the health-care register", False, "analyst", _register, {"sector": "text!", "state": "text!", "least": 1000, "top": 1000, "thesis": "text"}),
    "directory": ("Load the US company directory", False, "analyst", _directory, {}),
    "plans": ("Load newer head counts", False, "analyst", _plans, {}),
    "hunt": ("Find who to call", False, "analyst", _hunt, {"industry": "text!", "state": "text!", "city": "text", "only": "text", "min_revenue": 10**10, "max_revenue": 10**10,
             "min_people": 10**6, "max_people": 10**6, "top": hunt.MOST, "thesis": "text", "franchisees": "flag"}),
    "sites": ("Find missing websites", False, "analyst", _sites, {"company": "id", "thesis": "text", "top": 2000, "search": "flag"}),
    "read": ("Read company websites", False, "analyst", _read, {"company": "id", "thesis": "text", "top": 2000, "search": "flag"}),
    "draft": ("Draft an email with AI", True, "analyst", _draft, {"company": "id!", "sender": "text"}),
    "crm": ("Sync with your CRM", False, "analyst", _crm, {"system": "text!", "company": "id"}),
    "email": ("Send the weekly email", False, "admin", _email, {}),
    "hubspot": ("Sync with HubSpot", False, "analyst", _hubspot, {"company": "id"}),
    "digest": ("Post the digest to Slack", False, "admin", _digest, {"thesis": "text"}),
    "backup": ("Back up the database", False, "admin", _backup, {}),
}


def plain_text(v, limit: int = 200) -> str:
    """A thesis typed on the web. On the command line it may be a file path, so nothing here may look like one."""
    text = " ".join("".join(c if c.isprintable() and c not in "/\\" else " " for c in str(v)).split())[:limit]
    return text.removesuffix(".toml")


def clean(db, kind: str, params: dict) -> dict:
    if kind not in KINDS:
        raise ValueError("unknown kind of job")
    out: dict = {}
    for name, rule in (KINDS[kind][4] | {"max_calls": 500}).items():
        v = params.get(name)
        if v in (None, "", False):
            if isinstance(rule, str) and rule.endswith("!"):
                raise ValueError("choose a company" if name == "company" else f"{name} is needed")
            continue
        if isinstance(rule, int):
            out[name] = int(v)
            if not 0 <= out[name] <= rule:
                raise ValueError(f"{name.replace('_', ' ')} must be between 0 and {rule}")
        elif rule.startswith("id"):
            out[name] = int(v)
            if not db.company(out[name]):
                raise ValueError("unknown company")
        elif rule == "flag":
            out[name] = True
        else:
            out[name] = plain_text(v)
            if not out[name] and rule.endswith("!"):
                raise ValueError(f"{name} is needed")
    return out


def next_time(every: str, weekday: int | None, hour: int, now: float | None = None) -> float:
    """The next time the server's clock shows this hour (on this weekday, Monday = 0)."""
    t = datetime.fromtimestamp(now or time.time())
    nxt = t.replace(hour=hour, minute=0, second=0, microsecond=0)
    while nxt <= t or (every == "week" and nxt.weekday() != weekday):
        nxt += timedelta(days=1)
    return nxt.timestamp()


# ---------------------------------------------------------------- the queue
class Jobs:
    def __init__(self, levi):
        self.levi, self.db = levi, levi.db
        self.cap = int(os.environ.get("LEVI_JOB_MAX_LLM_CALLS", levi.s.max_llm_calls))
        self._wake, self._quit, self._stop = threading.Event(), threading.Event(), threading.Event()
        self._current: int | None = None
        self._thread: threading.Thread | None = None
        self._lockfile = None
        self.beat = 0.0

    # ------------------------------------------------ asked from the web
    def add(self, kind: str, params: dict, user: dict, scheduled: bool = False) -> int:
        params = clean(self.db, kind, params)
        if KINDS[kind][1] and self.levi.llm.backend == "none":
            raise ValueError("this needs an AI model, and none is set up on the server (see `levi doctor`)")
        same = self.db.one("SELECT id FROM jobs WHERE kind=? AND params=? AND status IN ('waiting','running')", kind, json.dumps(params, sort_keys=True))
        if same:
            return same["id"]  # a double click, or a schedule catching up with itself
        if self.db.one("SELECT COUNT(*) n FROM jobs WHERE status='waiting'")["n"] >= 100:
            raise ValueError("100 jobs are already waiting. Let some finish first")
        jid = self.db.write("INSERT INTO jobs (kind,params,status,who,user_id,created) VALUES (?,?,'waiting',?,?,?)",
                            kind, json.dumps(params, sort_keys=True), user["name"] + (" (scheduled)" if scheduled else ""), user.get("id"), time.time()).lastrowid
        self._wake.set()
        return jid

    def stop(self, jid: int) -> None:
        if self.db.write("UPDATE jobs SET status='stopped', finished=? WHERE id=? AND status='waiting'", time.time(), jid).rowcount:
            return
        if self._current != jid:
            raise ValueError("that job is not running")
        self._stop.set()

    def list(self, limit: int = 50) -> list[dict]:
        rows = self.db.all("""SELECT id,kind,params,status,who,created,started,finished,result,calls,
                                     substr(log,-400) tail FROM jobs ORDER BY id DESC LIMIT ?""", limit)
        return [self._show(r) for r in rows]

    def get(self, jid: int) -> dict:
        r = self.db.one("SELECT * FROM jobs WHERE id=?", jid)
        if not r:
            raise ValueError("unknown job")
        return self._show(r)

    def _show(self, r: dict) -> dict:
        p = json.loads(r["params"] or "{}")
        co = self.db.company(p["company"]) if p.get("company") else None
        about = co["name"] if co else crm.NAMES.get(p.get("system")) or p.get("thesis") or (f"{p['industry']}, {p['state']}" if p.get("industry") else "") or (f"{p['sector']}, {p['state']}" if p.get("sector") else "") or (f"top {p['top']}" if p.get("top") else "")
        if r["status"] == "running" and self._stop.is_set() and r["id"] == self._current:
            r["status"] = "stopping"
        return r | {"params": p, "label": KINDS[r["kind"]][0] if r["kind"] in KINDS else r["kind"], "about": about}

    # ------------------------------------------------ schedules
    def schedules(self) -> list[dict]:
        return [r | {"params": json.loads(r["params"] or "{}"), "label": KINDS[r["kind"]][0]} for r in self.db.all("SELECT * FROM schedules ORDER BY next_run")]

    def schedule(self, kind: str, params: dict, every: str, weekday, hour, user: dict) -> int:
        params, hour, weekday = clean(self.db, kind, params), int(hour), int(weekday or 0)
        if every not in EVERY or not 0 <= hour <= 23 or not 0 <= weekday <= 6:
            raise ValueError("choose a day and an hour")
        return self.db.write("INSERT INTO schedules (kind,params,every,weekday,hour,next_run,who) VALUES (?,?,?,?,?,?,?)", kind,
                             json.dumps(params, sort_keys=True), every, weekday, hour, next_time(every, weekday, hour), user["name"]).lastrowid

    def _due(self) -> None:
        for s in self.db.all("SELECT * FROM schedules WHERE next_run<=?", time.time()):
            try:  # missed while Levi was off: run once now, not once per missed week
                jid = self.add(s["kind"], json.loads(s["params"]), {"name": s["who"], "id": None}, scheduled=True)
            except ValueError as e:
                jid = self.db.write("INSERT INTO jobs (kind,params,status,who,created,finished,result) VALUES (?,?,'failed',?,?,?,?)", s["kind"],
                                    s["params"], f"{s['who']} (scheduled)", time.time(), time.time(), str(e)).lastrowid
            self.db.write("UPDATE schedules SET next_run=?, last_job=? WHERE id=?", next_time(s["every"], s["weekday"], s["hour"]), jid, s["id"])

    def _daily(self) -> None:
        """Housekeeping and a backup every day without anyone having to remember."""
        last = self.db.one("SELECT MAX(created) t FROM jobs WHERE kind='backup'")["t"] or 0
        if time.time() - last > 86400 and self.db.one("SELECT 1 x FROM companies LIMIT 1"):
            self.db.housekeep()
            self.add("backup", {}, {"name": "Levi", "id": None}, scheduled=True)

    # ------------------------------------------------ the worker
    def start(self) -> bool:
        """False when another Levi on this folder is already doing the work."""
        if fcntl:
            self._lockfile = open(self.levi.s.home / "jobs.lock", "w")
            try:
                fcntl.flock(self._lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self._lockfile.close()
                self._lockfile = None
                return False
        self.db.write("UPDATE jobs SET status='interrupted', finished=?, result='Levi was restarted while this was running. What it had saved is kept.' "
                      "WHERE status='running'", time.time())
        self._thread = threading.Thread(target=self._loop, name="levi-jobs", daemon=True)
        self._thread.start()
        return True

    def close(self, wait: float = 20) -> None:
        self._quit.set()
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(wait)
        if self._lockfile and not (self._thread and self._thread.is_alive()):
            self._lockfile.close()

    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _loop(self) -> None:
        while not self._quit.is_set():
            self.beat = time.time()
            try:
                self._daily()
                self._due()
                job = self.db.one("SELECT * FROM jobs WHERE status='waiting' ORDER BY id LIMIT 1")
                if job and self.db.write("UPDATE jobs SET status='running', started=? WHERE id=? AND status='waiting'", time.time(), job["id"]).rowcount:
                    self._do(job)
                    continue
            except Exception:  # a full disk or a locked database must not end background work for good
                traceback.print_exc()
            self._wake.wait(15)
            self._wake.clear()

    def _do(self, job: dict) -> None:
        jid, size = job["id"], 0
        self._stop.clear()
        if self._quit.is_set():
            self._stop.set()
        self._current = jid

        def log(line):
            nonlocal size
            line = f"{time.strftime('%H:%M:%S')} {line}\n"
            size += len(line)
            if size < LOG_LIMIT:
                self.db.write("UPDATE jobs SET log=log||? WHERE id=?", line, jid)
            if self._stop.is_set():
                raise Cancelled
        p = json.loads(job["params"])
        s = copy.copy(self.levi.s)
        s.max_llm_calls = min(self.cap, p.get("max_calls", self.cap))
        levi, status, result = Levi(s, log=log), "done", ""
        levi.http.stop = levi.llm.stop = self._stop
        try:
            result = KINDS[job["kind"]][3](levi, p)
            quiet = levi.http.quiet_sources()
            if quiet:
                log(quiet)
        except Cancelled:
            status, result = ("interrupted", "Levi was shut down.") if self._quit.is_set() else ("stopped", "Stopped. What was already saved is kept.")
        except Exception as e:
            status, result = "failed", str(e) or type(e).__name__
            traceback.print_exc()
        finally:
            self.db.write("UPDATE jobs SET status=?, result=?, finished=?, calls=? WHERE id=?", status, str(result)[:50_000], time.time(), levi.llm.calls, jid)
            levi.db.conn.close()
            self._current = None
            self._stop.clear()


def restore(home: Path, source: Path) -> Path | None:
    """Put a backup in place. The database it replaces is kept beside it. Refuses while Levi is running."""
    import sqlite3

    from .db import MIGRATIONS
    source, live = Path(source), home / "levi.db"
    if not source.is_file():
        raise ValueError(f"no such file: {source}")
    try:
        c = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
        ok = c.execute("PRAGMA quick_check").fetchone()[0] == "ok" and c.execute("SELECT 1 FROM sqlite_master WHERE name='snapshots'").fetchone()
        newer = c.execute("PRAGMA user_version").fetchone()[0] > len(MIGRATIONS)
        c.close()
    except sqlite3.DatabaseError:
        ok = newer = False
    if not ok or newer:
        raise ValueError("that backup was made by a newer Levi" if newer else "that file is not a healthy Levi backup")
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    if fcntl:
        lock = open(home / "jobs.lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("Levi is running on this folder. Stop `levi serve` first") from None
    try:
        return _swap(home, source, live)
    finally:
        if fcntl:
            lock.close()


def _swap(home: Path, source: Path, live: Path) -> Path | None:
    from .db import DB
    kept = None
    if live.exists():
        old = DB(live)
        kept = old.backup(home / "backups" / f"before-restore-{time.strftime('%Y%m%d-%H%M%S')}.db")
        old.conn.close()
    part = live.with_name("levi.db.restoring")
    part.write_bytes(source.read_bytes())
    part.chmod(0o600)
    for extra in ("levi.db-wal", "levi.db-shm"):  # they belong to the old file and would corrupt the new one
        (home / extra).unlink(missing_ok=True)
    part.replace(live)
    DB(live).conn.close()  # brings an older backup up to date
    return kept
