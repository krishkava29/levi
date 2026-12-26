"""Company websites from Overture Maps, a free and open list of places (docs.overturemaps.org). Levi keeps one state at a time on its own
disk: names, towns, ZIP codes and websites, no phone numbers, e-mails or people. A website found here is a suggestion: sites.py still opens
the page and wants proof. Only the area of the state is asked for, so nobody learns which companies you look at.

The files are in a format the standard library cannot read, so this needs DuckDB: `pip install "levi[maps]"`. Docker has it. Without
it Levi works as before and finds fewer websites. Places data: Overture Maps Foundation, from Meta, Microsoft, Foursquare and others.
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import threading
import time
from collections import namedtuple
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import urljoin

from .db import SHARED_HOSTS, domain_of
from .http import Cancelled
from .register import STATES, _key

CATALOG = "https://stac.overturemaps.org/"
FILE = re.compile(r"https://overturemaps-us-west-2\.s3\.us-west-2\.amazonaws\.com/release/[\w.=/-]+\.parquet")
KEEP_DAYS = 90
WORTH = 5             # missing websites in a state before it is worth a few hundred MB
NEEDS = 1_500_000_000
CROWD = 5             # a site this many differently named places share belongs to a franchisor or a portal
KEYS = 2              # raise when name_key changes, so that files on disk are brought up to date
Place = namedtuple("Place", "url name zip same")  # same: listed under exactly this name


def ready() -> bool:
    return os.environ.get("LEVI_MAPS", "").lower() != "off" and find_spec("duckdb") is not None


def path(home: Path, state: str) -> Path:
    return home / f"places-{state}.db"


def fresh(home: Path, state: str) -> bool:
    p = path(home, state)
    return p.exists() and time.time() - p.stat().st_mtime < KEEP_DAYS * 86400


def name_key(name: str) -> str:
    from .sites import _flat, tidy
    return _flat(_key(tidy(name))).replace(" ", "")


def _area(state: str) -> tuple[float, float, float, float]:
    from .geo import _table
    at = [v for k, v in _table().items() if k.startswith(state + " ")]
    return min(a for a, _ in at) - .3, max(a for a, _ in at) + .3, min(b for _, b in at) - .3, max(b for _, b in at) + .3


def _files(levi, area) -> list[str]:
    """The files of the latest edition that cover this area, from Overture's own catalogue. Plain https: no account, nothing signed."""
    south, north, west, east = area
    release = str((levi.http.json(CATALOG + "catalog.json", cache_days=1) or {}).get("latest"))
    if not re.fullmatch(r"\d{4}-\d\d-\d\d\.\d+", release):
        raise RuntimeError("Overture Maps did not say which edition is the latest")
    index = CATALOG + release + "/places/place/collection.json"
    items = [urljoin(index, x["href"]) for x in (levi.http.json(index, cache_days=1) or {}).get("links", []) if x.get("rel") == "item"]
    out = []
    for item in (levi.http.json(u, cache_days=30) for u in items if u.startswith(CATALOG)):
        if not item:
            raise RuntimeError("Overture's catalogue did not answer")  # half a state would look like a whole one
        w, s, e, n = item["bbox"]
        if w <= east and e >= west and s <= north and n >= south:
            out.append(item["assets"]["aws"]["href"])
    if not out or not all(FILE.fullmatch(u) for u in out):
        raise RuntimeError("Overture's catalogue has changed, so this Levi cannot read it")
    return out


def _rows(levi, state: str):
    """Batches of (name, website, town, ZIP) for one state."""
    import duckdb
    south, north, west, east = area = _area(state)
    files = _files(levi, area)
    con, over = duckdb.connect(), threading.Event()

    def watch():  # the query itself cannot be asked to stop, only interrupted
        while not over.wait(.5):
            if levi.http.stop and levi.http.stop.is_set():
                con.interrupt()
                return
    threading.Thread(target=watch, daemon=True).start()
    try:
        try:
            con.execute("LOAD httpfs")
        except duckdb.Error:
            con.execute("INSTALL httpfs; LOAD httpfs")
        con.execute("SET memory_limit='1GB'; SET threads=4; SET preserve_insertion_order=false")
        found = con.execute(f"""SELECT names."primary", websites[1], addresses[1].locality, left(addresses[1].postcode, 5)
            FROM read_parquet({files})
            WHERE bbox.xmin BETWEEN ? AND ? AND bbox.ymin BETWEEN ? AND ? AND addresses[1].country = 'US' AND addresses[1].region IN (?, ?)
              AND len(websites) > 0 AND names."primary" IS NOT NULL AND coalesce(operating_status, 'open') <> 'permanently_closed'""",
                            [west, east, south, north, state, "US-" + state])
        while batch := found.fetchmany(20_000):
            yield batch
    except duckdb.Error as e:
        if levi.http.stop and levi.http.stop.is_set():
            raise Cancelled from None
        raise RuntimeError(f"the map data could not be read ({str(e).splitlines()[0][:200]})") from None
    finally:
        over.set()
        con.close()


def load(levi, state: str) -> int:
    """Into a new file that replaces the old one at the end."""
    from .sites import DIRECTORIES
    if state not in STATES:
        raise ValueError("choose a US state, such as TX")
    if shutil.disk_usage(levi.s.home).free < NEEDS:
        raise RuntimeError("the map data needs about 1.5 GB of free disk space for a while, and there is less")
    levi.log(f"Getting the open map data for {state}, up to a few hundred MB, once every {KEEP_DAYS} days")
    new, n = path(levi.s.home, state).with_suffix(".new"), 0
    new.unlink(missing_ok=True)
    db = sqlite3.connect(new)
    try:
        db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; CREATE TABLE places (key TEXT, name TEXT, city TEXT, zip TEXT, url TEXT, host TEXT);")
        for batch in _rows(levi, state):
            keep = []
            for name, url, city, zip5 in batch:
                try:
                    host = domain_of(url.strip())
                except ValueError:
                    continue
                if host and "." in host and host not in SHARED_HOSTS and not DIRECTORIES.search(host) and (key := name_key(name)):
                    keep.append((key, name[:200], (city or "").lower(), zip5, url.strip()[:300], host))
            db.executemany("INSERT INTO places VALUES (?,?,?,?,?,?)", keep)
            n += len(keep)
            if levi.http.stop and levi.http.stop.is_set():
                raise Cancelled
            time.sleep(0.002)  # let the web app answer in between
        if not n:
            raise RuntimeError("the map data came back empty")
        db.executescript(f"""PRAGMA user_version={KEYS}; CREATE INDEX by_key ON places (key); CREATE INDEX by_zip ON places (zip);
            CREATE TABLE crowded AS SELECT host FROM places GROUP BY host HAVING COUNT(DISTINCT key) >= {CROWD}; CREATE UNIQUE INDEX by_host ON crowded (host);""")
        db.commit()
        db.close()
        os.replace(new, path(levi.s.home, state))
    finally:
        db.close()
        new.unlink(missing_ok=True)
    levi.log(f"{n:,} places with a website in {state}. Data: Overture Maps Foundation")
    return n


def _rekey(home: Path, state: str) -> None:
    db = sqlite3.connect(path(home, state), timeout=60)
    try:
        if db.execute("PRAGMA user_version").fetchone()[0] < KEYS:
            db.create_function("name_key", 1, name_key, deterministic=True)
            db.execute("UPDATE places SET key = name_key(name) WHERE key <> name_key(name)")
            db.execute(f"PRAGMA user_version={KEYS}")
            db.commit()
    finally:
        db.close()


def prepare(levi, rows: list) -> set:
    """The states whose map data is on disk after this, loading those where enough websites are missing."""
    states = [(r["state"] or "").upper() for r in rows]
    out = set()
    for st in sorted(set(states) & set(STATES)):
        if not fresh(levi.s.home, st) and ready() and states.count(st) >= WORTH:
            try:
                load(levi, st)
            except (RuntimeError, OSError, LookupError, TypeError, sqlite3.Error) as e:  # websites can still be found the other ways
                levi.log(f"No map data for {st}: {e}")
        if path(levi.s.home, st).exists() and os.environ.get("LEVI_MAPS", "").lower() != "off":
            _rekey(levi.s.home, st)
            out.add(st)
    return out


def lookup(home: Path, name: str, city: str | None, state: str, zip5: str | None, most: int = 4) -> list[Place]:
    """Places that may be this company, likeliest first."""
    from .sites import _core, _words, people
    key, core = name_key(name), "".join(_core(_words(name)))
    db = sqlite3.connect(f"{path(home, state).absolute().as_uri()}?mode=ro", uri=True, timeout=10)
    try:
        ask = "SELECT name, city, zip, url, host FROM places WHERE {} AND host NOT IN (SELECT host FROM crowded) LIMIT 200"
        exact = db.execute(ask.format("key = ?"), (key,)).fetchall() if len(key) >= 3 else []
        # one ZIP code and the same first words: "Parobek Plumbing" is on the map as "Parobek Plumbing & Air"
        near = db.execute(ask.format("zip = ? AND key LIKE ?"), (zip5, core + "%")).fetchall() if zip5 and len(core) >= 4 else []
        # "Kelm Acubar" is on the map as "Armor Acubar", but its address is still kelmacubar.com
        near += db.execute(ask.format("zip = ? AND replace(host, '-', '') LIKE ?"), (zip5, f"%{core}%")).fetchall() if zip5 and len(core) >= 6 else []
        for first, last in people(name) if zip5 else []:  # "Dr. Daniel Etheridge", "Etheridge Family Dentistry"
            near += [p for p in db.execute(ask.format("zip = ? AND name LIKE ?"), (zip5, f"%{last}%"))
                     if re.search(rf"\b{last}\b", p[0], re.I) and re.search(rf"\b(?:{first}|dr|dds|dmd|dvm|d\.d\.s|dent\w*|ortho\w*|smiles?|vet\w*|animal|oral|perio\w*|endo\w*)\b", p[0], re.I)]
    finally:
        db.close()
    exact.sort(key=lambda p: (p[2] != zip5, p[1] != (city or "").lower(), (p[2] or "")[:3] != (zip5 or "-")[:3]))
    out: dict = {}
    for same, found in ((True, exact), (False, near)):
        for p in found:
            out.setdefault(p[4], Place(p[3] if "://" in p[3] else "https://" + p[3], p[0], p[2], same))
    return list(out.values())[:most]
