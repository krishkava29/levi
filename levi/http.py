"""Tiny cached HTTP client (stdlib only)."""
from __future__ import annotations

import http.client
import ipaddress
import json
import re
import socket
import threading
import time
import zlib
import urllib.error
import urllib.request
import urllib.robotparser
from collections import Counter
from html import unescape
from pathlib import Path
from urllib.parse import urlparse

from .config import Settings
from .db import DB, domain_of


# Documented public APIs built for programs to call. Their terms, not robots.txt, govern use;
# robots.txt is for crawlers reading web pages, which is everything else Levi fetches.
API_HOSTS = {
    "serpapi.com", "places.googleapis.com", "hn.algolia.com", "en.wikipedia.org", "web.archive.org",
    "boards-api.greenhouse.io", "api.lever.co", "api.ashbyhq.com", "api.gdeltproject.org",
    "npiregistry.cms.hhs.gov", "api.hubapi.com",
}
# Not exempt from robots.txt, but reported by name when it does not answer.
NAMED_SOURCES = API_HOSTS | {"www.reddit.com"}
MIN_GAP_SECONDS = 1.0  # at most one request per second to any one site
HOST_GAP = {"api.gdeltproject.org": 5.5,  # GDELT asks for at most one request every five seconds
            "web.archive.org": 4.5}  # the Internet Archive blocks addresses that go much faster than 15 a minute
MAX_DOWNLOAD = 80_000_000


MAX_PAGE = 20_000_000  # bytes, after unpacking


class Inside(OSError):
    """The address leads into a private network. Levi reads the public web only."""


def _check(ip: str) -> None:
    a = ipaddress.ip_address(ip.split("%")[0])
    a = getattr(a, "ipv4_mapped", None) or a
    if not a.is_global or a.is_multicast:
        raise Inside(f"{ip} is not a public address")


def _guarded(base):
    class Guarded(base):
        def connect(self):
            super().connect()
            if self.host not in _proxies():
                try:  # the address really connected to, so neither a redirect nor changing DNS can get around it
                    _check(self.sock.getpeername()[0])
                except Inside:
                    self.close()
                    raise
    return Guarded


def _proxies() -> set:
    return {urlparse(p if "//" in p else "//" + p).hostname for p in urllib.request.getproxies().values()}


class _Http(urllib.request.HTTPHandler):
    def http_open(self, req):
        _refuse_inside(req)
        return self.do_open(_guarded(http.client.HTTPConnection), req)


class _Https(urllib.request.HTTPSHandler):
    def https_open(self, req):
        _refuse_inside(req)
        return self.do_open(_guarded(http.client.HTTPSConnection), req, context=self._context)


def _refuse_inside(req) -> None:
    """Before a proxy gets the request: the proxy may stand inside the network and reach what we must not."""
    host = (urlparse(req.full_url).hostname or "").rstrip(".").lower()
    try:
        _check(host)
    except Inside:
        raise
    except ValueError:  # a name, not an address
        if "." not in host or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
            raise Inside(f"{host} is not a public name") from None


def _open(req, timeout: float):
    """urlopen for the public web: http(s) only (never file: or ftp:), and never into a private network."""
    global _opener
    if urlparse(req.full_url).scheme not in ("http", "https"):
        raise Inside("only http and https pages can be read")
    if _opener is None:
        whole = urllib.request.OpenerDirector()
        for h in (urllib.request.ProxyHandler, _Http, _Https, urllib.request.HTTPDefaultErrorHandler, urllib.request.HTTPRedirectHandler,
                  urllib.request.HTTPErrorProcessor, urllib.request.UnknownHandler):
            whole.add_handler(h())
        _opener = whole  # shared only when complete: other threads are already asking
    return _opener.open(req, timeout=timeout)


_opener = None


class Cancelled(BaseException):
    """Someone pressed Stop. Not an Exception, so no "carry on without this source" handler swallows it."""


class Http:
    """Polite fetcher: honours robots.txt on every website, paces requests per site,
    names itself in the User-Agent, and never logs in or sends cookies."""

    def __init__(self, settings: Settings, db: DB):
        self.s = settings
        self.db = db
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        self._gone: dict[str, float] = {}
        self._lock = threading.Lock()
        self._landed: dict[str, str] = {}
        self.refused: Counter = Counter()  # (host, why) -> times, so a run can say which sources went quiet

    def allowed(self, url: str) -> bool:
        """False when the site's robots.txt asks bots like Levi not to read this page."""
        u = urlparse(url)
        host = u.netloc.lower()
        if host in API_HOSTS or host in self.trusted:
            return True
        with self._lock:
            known = host in self._robots
        if not known:
            rp = urllib.robotparser.RobotFileParser()
            try:
                req = urllib.request.Request(f"{u.scheme}://{host}/robots.txt",
                                             headers={"User-Agent": self.s.user_agent})
                with _open(req, timeout=10) as r:
                    rp.parse(r.read(500_000).decode("utf-8", "replace").splitlines())
            except urllib.error.HTTPError as e:
                # 401/403 on robots.txt means "keep out"; a missing file means no rules
                rp = None if e.code in (401, 403) else "open"
            except Exception as e:
                if isinstance(getattr(e, "reason", None), socket.gaierror) or "Tunnel connection failed: 502" in str(e):
                    self._gone[host] = time.monotonic()  # there is no such address, so do not ask twice
                    return True
                rp = "open"  # site unreachable: the page fetch will fail on its own
            with self._lock:
                self._robots[host] = rp
        rp = self._robots[host]
        if rp is None:
            return False
        if rp == "open":
            return True
        return rp.can_fetch(self.s.user_agent, url)

    def _pace(self, host: str):
        with self._lock:
            wait = self._last.get(host, -1e9) + HOST_GAP.get(host, MIN_GAP_SECONDS) - time.monotonic()
            self._last[host] = time.monotonic() + max(wait, 0)
        if wait > 0:
            time.sleep(wait)

    def quiet_sources(self) -> str:
        """'Missing' and 'refused' look the same in a score, so say it out loud."""
        api = [(h, why, n) for (h, why), n in self.refused.most_common() if h in NAMED_SOURCES]
        sites = len({h for h, _ in self.refused if h not in NAMED_SOURCES})
        parts = [f"{h} ({why}, {n}x)" for h, why, n in api] + ([f"{sites} company websites"] if sites else [])
        return "did not answer, treated as unknown: " + ", ".join(parts) if parts else ""

    secrets: set = set()
    trusted: frozenset = frozenset()

    def trust(self, host: str) -> None:
        """An API the firm has its own account for, at an address of its own (company.my.salesforce.com)."""
        self.trusted = self.trusted | {host}

    def reached(self) -> int:
        """How many websites exist and were asked so far. None at all means there is no network."""
        return len(self._robots)

    stop = None  # a threading.Event: set, it ends the job at the next request

    def add_secret(self, value: str | None) -> None:
        if value:
            self.secrets = self.secrets | {value}

    def get(self, url: str, *, headers: dict | None = None, data: bytes | None = None,
            cache_days: float | None = None, timeout: int = 20, only_json: bool = False) -> tuple[int, str]:
        if self.stop and self.stop.is_set():
            raise Cancelled
        ttl = self.s.http_cache_days if cache_days is None else cache_days
        key = DB.key("http", url, headers, data)
        if ttl > 0:
            hit = self.db.cache_get(key, ttl)
            if hit is not None:
                if len(hit) > 2:
                    self._landed[url] = hit[2]
                return hit[0], hit[1]
        if not self.allowed(url):
            self.refused[(urlparse(url).netloc.lower(), "robots.txt says no")] += 1
            return 999, ""  # the site asked bots not to read this page: treat as no data
        if time.monotonic() - self._gone.get(urlparse(url).netloc.lower(), -1e9) < 600:
            self.refused[(urlparse(url).netloc.lower(), "no connection")] += 1
            return 0, ""
        self._pace(urlparse(url).netloc.lower())
        h = {"User-Agent": self.s.user_agent, "Accept-Encoding": "gzip"}
        h.update(headers or {})
        req = urllib.request.Request(url, headers=h, data=data)
        try:
            with _open(req, timeout=timeout) as r:
                body = r.read(MAX_PAGE)
                if r.headers.get("Content-Encoding") == "gzip":  # a small file can unpack to gigabytes: stop at the limit
                    body = zlib.decompressobj(31).decompress(body, MAX_PAGE)
                status, text, end = r.status, body.decode("utf-8", "replace"), r.geturl()
        except urllib.error.HTTPError as e:
            status, text, end = e.code, "", url
            if e.code != 404:
                self.refused[(urlparse(url).netloc.lower(), "rate limited" if e.code == 429 else f"HTTP {e.code}")] += 1
        except Exception:  # network errors are data, not crashes
            self.refused[(urlparse(url).netloc.lower(), "no connection")] += 1
            return 0, ""
        for secret in self.secrets:  # never cache or hand back an API key a response echoed
            text, end = text.replace(secret, "[redacted]"), end.replace(secret, "[redacted]")
        if ttl > 0 and status == 200 and not (only_json and _parse(text) is None):
            # a "slow down" page served with status 200 must not be remembered as the answer
            self.db.cache_put(key, [status, text, *([end] if domain_of(end) != domain_of(url) else [])])
        if status == 200 and domain_of(end) != domain_of(url):
            self._landed[url] = end
        return status, text

    def landed(self, url: str) -> str | None:
        """Where get(url) ended up, when that was another website."""
        return self._landed.get(url)

    def cached(self, url: str, cache_days: float) -> bool:
        """True when get(url) would answer from the cache, so it costs nothing."""
        return self.db.cache_get(DB.key("http", url, None, None), cache_days) is not None

    def json(self, url: str, **kw):
        status, text = self.get(url, only_json=True, **kw)
        return _parse(text) if status == 200 else None

    def download(self, url: str, dest: Path, timeout: int = 60) -> bool:
        """Save a public document (an FDD, say) to disk. Same manners as get(); False if refused or failed."""
        if urlparse(url).scheme not in ("http", "https") or not self.allowed(url):
            return False
        self._pace(urlparse(url).netloc.lower())
        try:
            with _open(urllib.request.Request(url, headers={"User-Agent": self.s.user_agent}),
                                        timeout=timeout) as r:
                body = r.read(MAX_DOWNLOAD + 1)
        except Exception:
            return False
        if len(body) > MAX_DOWNLOAD:
            return False
        dest.write_bytes(body)
        return True

    def save(self, url: str, dest: Path, log=lambda m: None, limit: int = 3_000_000_000) -> None:
        """Stream a large public file to disk. Picks up where an earlier try stopped; raises RuntimeError when it cannot."""
        if not self.allowed(url):
            raise RuntimeError(f"{urlparse(url).netloc} asks programs not to read this file")
        part, tag = dest.with_name(dest.name + ".part"), dest.with_name(dest.name + ".tag")
        for attempt in range(5):
            have = part.stat().st_size if part.exists() and tag.exists() else 0
            head = {"User-Agent": self.s.user_agent} | ({"Range": f"bytes={have}-", "If-Range": tag.read_text()} if have else {})
            self._pace(urlparse(url).netloc.lower())
            total = 0
            try:
                with _open(urllib.request.Request(url, headers=head), timeout=60) as r:
                    if r.status != 206:
                        have = 0  # the file has changed, or the site only sends it whole
                    total = have + int(r.headers.get("Content-Length") or 0)
                    if total > limit:
                        raise RuntimeError("that file is larger than expected")
                    tag.write_text(r.headers.get("ETag") or "")
                    said = have
                    with open(part, "ab" if have else "wb") as f:
                        while chunk := r.read(1 << 20):
                            if self.stop and self.stop.is_set():
                                raise Cancelled
                            f.write(chunk)
                            have += len(chunk)
                            if have > limit:
                                raise RuntimeError("that file is larger than expected")
                            if have - said >= 50_000_000:
                                said = have
                                log(f"{have / 1e6:.0f} MB" + (f" of {total / 1e6:.0f} MB" if total else ""))
                if have and (not total or have == total):
                    part.replace(dest)
                    tag.unlink(missing_ok=True)
                    return
            except urllib.error.HTTPError as e:
                if e.code == 416:  # what is on disk does not fit the file any more
                    part.unlink(missing_ok=True)
                elif e.code < 500:
                    raise RuntimeError(f"{urlparse(url).netloc} refused the download ({e.code})") from None
            except OSError as e:
                log(f"the connection broke ({e}), trying again")
            if not tag.exists() or not tag.read_text():
                part.unlink(missing_ok=True)  # without a version mark, joining two halves could mix two files
        raise RuntimeError("the download keeps breaking. Start it again and it continues where it stopped")


def _parse(text: str):
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None


def html_to_text(html: str, limit: int = 6000) -> str:
    """Compact visible text - what we send to an LLM instead of raw HTML (10-30x fewer tokens)."""
    html = re.sub(r"(?is)<(script|style|noscript|svg|head).*?</\1>", " ", html)
    text = unescape(re.sub(r"(?s)<[^>]+>", " ", html))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]
