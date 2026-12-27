"""SQLite store: companies, time-series signal snapshots, scores, and caches.

Snapshots are the secret weapon. Every enrichment writes a dated row, so the second
time Levi looks at a company it can compute *velocity* (reviews/month, follower
growth, new roles) instead of static levels. Velocity is what finds companies early.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
  id INTEGER PRIMARY KEY,
  slug TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  website TEXT,
  city TEXT, state TEXT, country TEXT DEFAULT 'US',
  category TEXT, model TEXT, thesis TEXT,
  ownership TEXT,
  profile JSON DEFAULT '{}',
  status TEXT DEFAULT 'new',          -- new | watching | contacted | passed | pipeline
  first_seen REAL, updated REAL
);
CREATE TABLE IF NOT EXISTS snapshots (
  company_id INTEGER, signal TEXT, value REAL, raw JSON, source TEXT, ts REAL,
  PRIMARY KEY (company_id, signal, ts)
);
CREATE TABLE IF NOT EXISTS scores (
  company_id INTEGER, ts REAL, score REAL, alpha REAL, coverage REAL, card JSON,
  PRIMARY KEY (company_id, ts)
);
CREATE TABLE IF NOT EXISTS cache (
  key TEXT PRIMARY KEY, value BLOB, ts REAL
);
CREATE TABLE IF NOT EXISTS theses (       -- ad-hoc and custom theses, so later commands score with the same rules
  name TEXT PRIMARY KEY, body JSON, ts REAL
);
CREATE TABLE IF NOT EXISTS places (       -- one row per location per sweep: the review-velocity engine
  company_id INTEGER, place_id TEXT, address TEXT, rating REAL, reviews INTEGER, ts REAL,
  PRIMARY KEY (company_id, place_id, ts)
);
CREATE TABLE IF NOT EXISTS events (       -- dated things that happened: tells, openings, spikes
  id INTEGER PRIMARY KEY, company_id INTEGER, kind TEXT, title TEXT, url TEXT, ts REAL, ukey TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS touches (      -- the team's own notes, calls and follow-up dates
  id INTEGER PRIMARY KEY, company_id INTEGER, kind TEXT, body TEXT, due REAL, ts REAL
);
CREATE TABLE IF NOT EXISTS known (        -- companies already in the fund's CRM
  slug TEXT, domain TEXT, name TEXT, source TEXT, ts REAL, PRIMARY KEY (slug, source)
);
CREATE TABLE IF NOT EXISTS usage (
  ts REAL, backend TEXT, purpose TEXT, cached INTEGER, in_chars INTEGER, out_chars INTEGER, seconds REAL
);
"""


# Applied in order, once each, on top of SCHEMA. Never edit one that has shipped: add another.
MIGRATIONS: list[list[str]] = [
    [   # 1: accounts, background jobs, saved views, tags
        """CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL,
             pw TEXT NOT NULL, must_change INTEGER DEFAULT 1, disabled INTEGER DEFAULT 0, created REAL, last_login REAL)""",
        "CREATE TABLE sessions (hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created REAL, seen REAL)",
        "CREATE TABLE tokens (id INTEGER PRIMARY KEY, hash TEXT UNIQUE NOT NULL, user_id INTEGER NOT NULL, name TEXT, created REAL, used REAL)",
        "CREATE TABLE audit (id INTEGER PRIMARY KEY, ts REAL, user_id INTEGER, who TEXT, action TEXT, target TEXT, detail TEXT)",
        """CREATE TABLE jobs (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, params JSON, status TEXT NOT NULL, who TEXT, user_id INTEGER,
             created REAL, started REAL, finished REAL, log TEXT DEFAULT '', result TEXT, calls INTEGER DEFAULT 0)""",
        """CREATE TABLE schedules (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, params JSON, every TEXT NOT NULL, weekday INTEGER, hour INTEGER,
             next_run REAL, who TEXT, last_job INTEGER)""",
        "CREATE TABLE views (id INTEGER PRIMARY KEY, name TEXT NOT NULL, filters JSON, user_id INTEGER, who TEXT, created REAL)",
        "CREATE TABLE view_seen (view_id INTEGER, user_id INTEGER, ids JSON, PRIMARY KEY (view_id, user_id))",
        "CREATE TABLE tags (company_id INTEGER, tag TEXT, PRIMARY KEY (company_id, tag))",
        "ALTER TABLE companies ADD COLUMN assignee INTEGER",
        "ALTER TABLE touches ADD COLUMN who TEXT",
        "CREATE INDEX snap_by_signal ON snapshots (signal, company_id, ts)",
        "CREATE INDEX events_by_ts ON events (ts)",
        "CREATE INDEX touches_by_company ON touches (company_id, ts)",
    ],
    [   # 2: two-factor and single sign-on
        "ALTER TABLE users ADD COLUMN totp TEXT",
        "ALTER TABLE users ADD COLUMN totp_step INTEGER DEFAULT 0",
        "ALTER TABLE users ADD COLUMN recovery JSON",
        "ALTER TABLE sessions ADD COLUMN sso INTEGER DEFAULT 0",
    ],
    [   # 3: why the team decided, outreach, the weekly email, companies the fund owns
        "CREATE TABLE prefs (k TEXT PRIMARY KEY, v JSON)",
        "CREATE TABLE decisions (id INTEGER PRIMARY KEY, company_id INTEGER, status TEXT, reasons JSON, note TEXT, who TEXT, ts REAL)",
        "CREATE INDEX decisions_by_company ON decisions (company_id, ts)",
        "INSERT INTO decisions (company_id,status,reasons,ts) SELECT id,status,'[]',updated FROM companies WHERE status IN ('contacted','pipeline','passed')",
        """CREATE TABLE messages (id INTEGER PRIMARY KEY, company_id INTEGER, kind TEXT, subject TEXT, body TEXT, state TEXT NOT NULL,
             answer TEXT, who TEXT, created REAL, changed REAL, sent REAL, answered REAL)""",
        "CREATE INDEX messages_by_company ON messages (company_id, state)",
        "ALTER TABLE companies ADD COLUMN owned INTEGER DEFAULT 0",
        "ALTER TABLE companies ADD COLUMN no_contact INTEGER DEFAULT 0",
        "ALTER TABLE users ADD COLUMN weekly INTEGER DEFAULT 0",
        "ALTER TABLE users ADD COLUMN mailed REAL",
    ],
    [   # 4: AI assistants a person let in (oauth.py)
        """CREATE TABLE connections (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, client TEXT NOT NULL, name TEXT, scope TEXT NOT NULL,
             access TEXT UNIQUE, until REAL, refresh TEXT UNIQUE, spent TEXT, created REAL, used REAL)""",
    ],
    [   # 5: how the calls went, with what Levi knew at that moment (results.py)
        """CREATE TABLE results (id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL, outcome TEXT NOT NULL, note TEXT, knew JSON, who TEXT,
             source TEXT, undone INTEGER DEFAULT 0, ts REAL)""",
        "CREATE INDEX results_by_company ON results (company_id, ts)",
    ],
]


class _Rows(list):
    def fetchone(self):
        return self[0] if self else None


class _Locked:
    """Serialise all access to a sqlite3 connection across threads."""

    def __init__(self, conn):
        object.__setattr__(self, "_c", conn)
        object.__setattr__(self, "_l", threading.RLock())

    def __getattr__(self, name):
        attr = getattr(self._c, name)
        if not callable(attr):
            return attr

        def call(*a, **kw):
            with self._l:
                res = attr(*a, **kw)
                if isinstance(res, sqlite3.Cursor) and name == "execute" and \
                        str(a[0]).lstrip().upper().startswith("SELECT"):
                    return _Rows(res.fetchall())  # materialise inside the lock
                return res
        return call

    def __setattr__(self, name, value):
        setattr(self._c, name, value)


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


STATUSES = ["new", "watching", "contacted", "pipeline", "passed"]
LEGAL = {"inc", "llc", "ltd", "co", "corp", "corporation", "company", "holdings", "group", "the", "usa", "lp", "pllc"}
# pages many unrelated businesses share: the same host says nothing about being the same company
SHARED_HOSTS = {"facebook.com", "instagram.com", "linkedin.com", "tiktok.com", "youtube.com", "x.com", "linktr.ee",
                "sites.google.com", "yelp.com", "etsy.com", "amazon.com", "apps.apple.com", "play.google.com"}


def domain_of(url: str | None) -> str | None:
    if not url:
        return None
    if "://" not in url:
        url = "https://" + url
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host or None


def core_name(name: str) -> frozenset:
    """The words that identify a company, without 'Inc.', 'The', 'Group'..."""
    words = [w for w in slugify(name).split("-") if w]
    return frozenset(w for w in words if w not in LEGAL) or frozenset(words)


class DB:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fresh = not path.exists()
        self.path = path
        self._memory, self._memory_stamp, self._memory_lock = {}, None, threading.RLock()
        # collectors run in threads; one connection guarded by a lock is plenty for this write volume
        self.conn = _Locked(sqlite3.connect(str(path), check_same_thread=False, timeout=30))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")  # dashboard, MCP server and CLI can share one file
        if fresh:
            path.chmod(0o600)  # deal data, password hashes: nobody else's business on a shared machine
        version = self.version()
        if version > len(MIGRATIONS):
            raise RuntimeError(f"{path} was written by a newer Levi (data version {version}, this one knows {len(MIGRATIONS)}). Upgrade Levi.")
        self.conn.executescript(SCHEMA)
        if version < len(MIGRATIONS):
            if not fresh and self.conn.execute("SELECT 1 FROM companies LIMIT 1").fetchone():
                keep = path.with_name(f"{path.name}.before-v{len(MIGRATIONS)}")
                if not keep.exists():
                    self.backup(keep)
            self._migrate()

    def version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self) -> None:
        with self.conn._l:
            self.conn.execute("BEGIN IMMEDIATE")  # two processes may start at once: the second finds the work done
            try:
                for n, steps in enumerate(MIGRATIONS[self.version():], self.version() + 1):
                    for sql in steps:
                        self.conn.execute(sql)
                    self.conn.execute(f"PRAGMA user_version={n}")
                self.conn.commit()
            except BaseException:
                self.conn.rollback()
                raise

    def backup(self, dest: Path) -> Path:
        """A consistent copy, safe while Levi is running. Checked before it takes its final name."""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        part = dest.with_name(dest.name + ".part")
        part.unlink(missing_ok=True)
        out = sqlite3.connect(str(part))
        try:
            part.chmod(0o600)
            self.conn.backup(out)
            out.execute("PRAGMA journal_mode=DELETE")  # one self-contained file, no -wal beside it
            if out.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("the backup did not pass its integrity check")
        finally:
            out.close()
        part.replace(dest)
        return dest

    def housekeep(self) -> None:
        """Drop what nobody will read again. Company data, scores and the audit log are never touched."""
        day = time.time() - 86400
        for sql, days in (("DELETE FROM cache WHERE ts<?", 180), ("DELETE FROM sessions WHERE seen<?", 30),
                          ("DELETE FROM jobs WHERE finished<?", 180), ("DELETE FROM connections WHERE used<?", 30)):
            self.conn.execute(sql, (day - days * 86400,))
        self.conn.commit()

    # ------------------------------------------------------------ small helpers for the web app
    def remember(self, name: str, build, seconds: float = 60):
        """build()'s answer, reused until this or any other process changes the database. Treat it as read-only."""
        with self._memory_lock:  # twelve people opening the board build it once, not twelve times
            stamp = (self.conn.execute("PRAGMA data_version").fetchone()[0], self.conn.total_changes)
            if self._memory_stamp != stamp:
                self._memory.clear()
                self._memory_stamp = stamp
            kept = self._memory.get(name)
            if not kept or time.time() - kept[0] > seconds:
                kept = self._memory[name] = (time.time(), build())
            return kept[1]

    def all(self, sql: str, *args) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, args)]

    def one(self, sql: str, *args) -> dict | None:
        r = self.conn.execute(sql, args).fetchone()
        return dict(r) if r else None

    def write(self, sql: str, *args) -> sqlite3.Cursor:
        with self.conn._l:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur

    def pref(self, k: str, default=None):
        r = self.one("SELECT v FROM prefs WHERE k=?", k)
        return json.loads(r["v"]) if r else default

    def set_pref(self, k: str, v) -> None:
        self.write("INSERT OR REPLACE INTO prefs VALUES (?,?)", k, json.dumps(v))

    def log_action(self, user: dict, action: str, target: str = "", detail: str = "") -> None:
        self.write("INSERT INTO audit (ts,user_id,who,action,target,detail) VALUES (?,?,?,?,?,?)",
                   time.time(), user.get("id"), user.get("name"), action, target, detail[:500])

    def set_tag(self, cid: int, tag: str, on: bool = True) -> None:
        self.write("INSERT OR IGNORE INTO tags VALUES (?,?)" if on else "DELETE FROM tags WHERE company_id=? AND tag=?", cid, tag)

    def delete_company(self, cid: int) -> None:
        with self.conn._l:
            for table in ("snapshots", "scores", "places", "events", "touches", "tags", "decisions", "messages", "results"):
                self.conn.execute(f"DELETE FROM {table} WHERE company_id=?", (cid,))
            self.conn.execute("DELETE FROM companies WHERE id=?", (cid,))
            self.conn.commit()

    # ------------------------------------------------------------ cache
    @staticmethod
    def key(*parts) -> str:
        return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()

    def cache_get(self, key: str, max_age_days: float):
        row = self.conn.execute("SELECT value, ts FROM cache WHERE key=?", (key,)).fetchone()
        if row and time.time() - row["ts"] < max_age_days * 86400:
            return json.loads(row["value"])
        return None

    def cache_put(self, key: str, value) -> None:
        self.conn.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)", (key, json.dumps(value), time.time()))
        self.conn.commit()

    def log_usage(self, backend, purpose, cached, in_chars, out_chars, seconds) -> None:
        self.conn.execute("INSERT INTO usage VALUES (?,?,?,?,?,?,?)",
                          (time.time(), backend, purpose, int(cached), in_chars, out_chars, seconds))
        self.conn.commit()

    def usage_summary(self) -> list[dict]:
        q = """SELECT backend, purpose, COUNT(*) calls, SUM(cached) cache_hits,
                      SUM(in_chars) in_chars, SUM(out_chars) out_chars, ROUND(SUM(seconds),1) seconds
               FROM usage GROUP BY backend, purpose ORDER BY calls DESC"""
        return [dict(r) for r in self.conn.execute(q)]

    # ------------------------------------------------------------ companies
    def upsert_company(self, c: dict) -> int:
        slug = slugify(c["name"])
        now = time.time()
        row = self.conn.execute("SELECT id, profile FROM companies WHERE slug=?", (slug,)).fetchone() or \
            self._same_company(c["name"], c.get("website"))
        cols = ["website", "city", "state", "country", "category", "model", "thesis", "ownership"]
        if row:
            prof = json.loads(row["profile"] or "{}")
            prof.update(c.get("profile") or {})
            sets = ", ".join(f"{k}=COALESCE(?, {k})" for k in cols)
            self.conn.execute(f"UPDATE companies SET {sets}, profile=?, updated=? WHERE id=?",
                              [c.get(k) for k in cols] + [json.dumps(prof), now, row["id"]])
            cid = row["id"]
        else:
            cur = self.conn.execute(
                f"INSERT INTO companies (slug,name,{','.join(cols)},profile,first_seen,updated) "
                f"VALUES (?,?,{','.join('?' * len(cols))},?,?,?)",
                [slug, c["name"]] + [c.get(k) for k in cols] + [json.dumps(c.get("profile") or {}), now, now])
            cid = cur.lastrowid
        self.conn.commit()
        return cid

    def _same_company(self, name: str, website: str | None):
        """'Anchor Heating' and 'Anchor Heating Inc.' on one domain are one company. Same domain alone is not
        enough: a parent and its brands can share a site, so one name must also contain the other."""
        d = domain_of(website)
        if not d or d in SHARED_HOSTS:
            return None
        mine = core_name(name)
        for r in self.conn.execute("SELECT id, name, website, profile FROM companies WHERE website LIKE ?", (f"%{d}%",)):
            theirs = core_name(r["name"])
            if domain_of(r["website"]) == d and (mine <= theirs or theirs <= mine):
                return r
        return None

    def company(self, ident) -> sqlite3.Row | None:
        if isinstance(ident, int) or str(ident).isdigit():
            return self.conn.execute("SELECT * FROM companies WHERE id=?", (int(ident),)).fetchone()
        return self.conn.execute("SELECT * FROM companies WHERE slug=? OR name=? COLLATE NOCASE",
                                 (slugify(str(ident)), ident)).fetchone()

    def companies(self, thesis: str | None = None) -> list[sqlite3.Row]:
        if thesis:
            return list(self.conn.execute("SELECT * FROM companies WHERE thesis=?", (thesis,)))
        return list(self.conn.execute("SELECT * FROM companies"))

    def search(self, text: str, limit: int = 10) -> list[dict]:
        like = f"%{text}%"
        return [dict(r) for r in self.conn.execute(
            """SELECT id, name, website, city, state, category, thesis, status FROM companies
               WHERE name LIKE ? OR category LIKE ? OR website LIKE ? ORDER BY name LIMIT ?""",
            (like, like, like, limit))]

    # ------------------------------------------------------------ theses
    def save_thesis(self, t: dict) -> None:
        self.conn.execute("INSERT OR REPLACE INTO theses VALUES (?,?,?)", (t["name"], json.dumps(t), time.time()))
        self.conn.commit()

    def thesis(self, name: str) -> dict | None:
        r = self.conn.execute("SELECT body FROM theses WHERE name=?", (name,)).fetchone()
        return json.loads(r["body"]) if r else None

    # ------------------------------------------------------------ locations
    def save_places(self, cid: int, places: list[dict], ts: float | None = None) -> None:
        ts = ts or time.time()
        for p in places:
            self.conn.execute("INSERT OR REPLACE INTO places VALUES (?,?,?,?,?,?)",
                              (cid, p["id"], p.get("address"), p.get("rating"), p.get("reviews") or 0, ts))
        self.conn.commit()

    def place_sweeps(self, cid: int) -> list[tuple[float, dict]]:
        """[(ts, {place_id: row})], oldest first."""
        out: dict[float, dict] = {}
        for r in self.conn.execute("SELECT * FROM places WHERE company_id=? ORDER BY ts", (cid,)):
            out.setdefault(r["ts"], {})[r["place_id"]] = dict(r)
        return sorted(out.items())

    # ------------------------------------------------------------ events, touches, CRM matches
    def add_event(self, cid: int, kind: str, title: str, url: str | None = None, ts: float | None = None,
                  key: str | None = None) -> bool:
        """True when this is news to us. The key makes re-collection idempotent."""
        ukey = f"{cid}|{kind}|{key or url or title}"
        cur = self.conn.execute("INSERT OR IGNORE INTO events (company_id,kind,title,url,ts,ukey) VALUES (?,?,?,?,?,?)",
                                (cid, kind, title, url, ts or time.time(), ukey))
        self.conn.commit()
        return cur.rowcount > 0

    def drop_event(self, cid: int, kind: str, key: str) -> None:
        self.conn.execute("DELETE FROM events WHERE ukey=?", (f"{cid}|{kind}|{key}",))
        self.conn.commit()

    def set_ownership(self, cid: int, ownership: str | None) -> None:
        self.conn.execute("UPDATE companies SET ownership=? WHERE id=?", (ownership, cid))
        self.conn.commit()

    def events(self, cid: int | None = None, since: float = 0, thesis: str | None = None) -> list[dict]:
        q = """SELECT e.*, c.name, c.status, c.thesis FROM events e JOIN companies c ON c.id=e.company_id
               WHERE e.ts>=? AND (? IS NULL OR e.company_id=?) AND (? IS NULL OR c.thesis=?) ORDER BY e.ts DESC"""
        return [dict(r) for r in self.conn.execute(q, (since, cid, cid, thesis, thesis))]

    def add_touch(self, cid: int, kind: str, body: str, due: float | None = None, who: str | None = None) -> None:
        self.conn.execute("INSERT INTO touches (company_id,kind,body,due,ts,who) VALUES (?,?,?,?,?,?)",
                          (cid, kind, body, due, time.time(), who))
        self.conn.commit()

    def touches(self, cid: int | None = None) -> list[dict]:
        q = """SELECT t.*, c.name, c.status, c.thesis FROM touches t JOIN companies c ON c.id=t.company_id
               WHERE ? IS NULL OR t.company_id=? ORDER BY t.ts DESC"""
        return [dict(r) for r in self.conn.execute(q, (cid, cid))]

    def add_known(self, name: str, website: str | None, source: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO known VALUES (?,?,?,?,?)",
                          (slugify(name), domain_of(website), name, source, time.time()))
        self.conn.commit()

    def known(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM known ORDER BY name")]

    def known_matcher(self):
        """A function (name, website) -> CRM source or None, built once so a long leaderboard stays fast."""
        rows = self.known()
        slugs = {r["slug"]: r["source"] for r in rows}
        domains = {r["domain"]: r["source"] for r in rows if r["domain"] and r["domain"] not in SHARED_HOSTS}
        return lambda name, website: slugs.get(slugify(name)) or slugs.get(slugify(name.replace("&", "and"))) or domains.get(domain_of(website))

    def set_status(self, cid: int, status: str, reasons: list[str] | tuple = (), note: str = "", who: str | None = None) -> None:
        with self.conn._l:
            was = self.conn.execute("SELECT status FROM companies WHERE id=?", (cid,)).fetchone()
            self.conn.execute("UPDATE companies SET status=?, updated=? WHERE id=?", (status, time.time(), cid))
            if was and (was["status"] != status or reasons):
                self.conn.execute("INSERT INTO decisions (company_id,status,reasons,note,who,ts) VALUES (?,?,?,?,?,?)",
                                  (cid, status, json.dumps(list(reasons)), note, who, time.time()))
            self.conn.commit()

    # ------------------------------------------------------------ signals
    def snap(self, cid: int, signal: str, value, raw=None, source: str = "") -> None:
        v = None
        if isinstance(value, bool):
            v = 1.0 if value else 0.0
        elif isinstance(value, (int, float)):
            v = float(value)
        self.conn.execute("INSERT OR REPLACE INTO snapshots VALUES (?,?,?,?,?,?)",
                          (cid, signal, v, json.dumps(raw if raw is not None else value, default=str),
                           source, time.time()))
        self.conn.commit()

    def latest_signals(self, cid: int) -> dict:
        q = """SELECT s.signal, s.value, s.raw FROM snapshots s
               JOIN (SELECT signal, MAX(ts) ts FROM snapshots WHERE company_id=? GROUP BY signal) m
               ON s.signal=m.signal AND s.ts=m.ts WHERE s.company_id=?"""
        out = {}
        for r in self.conn.execute(q, (cid, cid)):
            out[r["signal"]] = r["value"] if r["value"] is not None else json.loads(r["raw"])
        return out

    def history(self, cid: int, signal: str, source: str | None = None) -> list[tuple[float, float]]:
        return [(r["ts"], r["value"]) for r in self.conn.execute(
            """SELECT ts, value FROM snapshots WHERE company_id=? AND signal=? AND value IS NOT NULL
               AND (? IS NULL OR source=?) ORDER BY ts""", (cid, signal, source, source))]

    def signal_source(self, cid: int, signal: str) -> str | None:
        r = self.conn.execute("SELECT source FROM snapshots WHERE company_id=? AND signal=? ORDER BY ts DESC LIMIT 1",
                              (cid, signal)).fetchone()
        return r["source"] if r else None

    def last_seen(self, cid: int, signal: str) -> float | None:
        return self.conn.execute("SELECT MAX(ts) ts FROM snapshots WHERE company_id=? AND signal=?", (cid, signal)).fetchone()["ts"]

    def score_history(self, cid: int) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT ts, score, alpha, coverage FROM scores WHERE company_id=? ORDER BY ts", (cid,))]

    def scores_at(self, ts: float) -> dict[int, float]:
        """{company_id: alpha} as it stood at a moment in the past."""
        q = """SELECT s.company_id, s.alpha FROM scores s
               JOIN (SELECT company_id, MAX(ts) ts FROM scores WHERE ts<=? GROUP BY company_id) m
                 ON m.company_id=s.company_id AND m.ts=s.ts"""
        return {r["company_id"]: r["alpha"] for r in self.conn.execute(q, (ts,))}

    def save_score(self, cid: int, card) -> None:
        self.conn.execute("INSERT OR REPLACE INTO scores VALUES (?,?,?,?,?,?)",
                          (cid, time.time(), card.score, card.alpha, card.coverage,
                           json.dumps({"pillars": card.pillars, "reasons": card.top_reasons(),
                                       "concerns": card.concerns()})))
        self.conn.commit()

    def leaderboard(self, thesis: str | None = None, by: str = "alpha", limit: int = 50,
                    include_passed: bool = True, cid: int | None = None) -> list[dict]:
        by = "alpha" if by not in ("alpha", "score") else by
        q = f"""SELECT c.*, s.score, s.alpha, s.coverage, s.card FROM companies c
                JOIN scores s ON s.company_id=c.id
                JOIN (SELECT company_id, MAX(ts) ts FROM scores GROUP BY company_id) m
                  ON m.company_id=s.company_id AND m.ts=s.ts
                WHERE (? IS NULL OR c.thesis=?) AND (? OR c.status!='passed') AND (? IS NULL OR c.id=?)
                ORDER BY s.{by} DESC LIMIT ?"""
        return [dict(r) for r in self.conn.execute(q, (thesis, thesis, int(include_passed), cid, cid, limit))]
