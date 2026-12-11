"""Tiny cached HTTP client (stdlib only)."""
from __future__ import annotations

import gzip
import json
import re
import threading
import time
import urllib.error
import urllib.request
import urllib.robotparser
from html import unescape
from urllib.parse import urlparse

from .config import Settings
from .db import DB


# Documented public APIs built for programs to call. Their terms, not robots.txt, govern use;
# robots.txt is for crawlers reading web pages, which is everything else Levi fetches.
API_HOSTS = {
    "serpapi.com", "places.googleapis.com", "hn.algolia.com", "en.wikipedia.org", "web.archive.org",
    "boards-api.greenhouse.io", "api.lever.co", "api.ashbyhq.com", "www.reddit.com",
}
MIN_GAP_SECONDS = 1.0  # at most one request per second to any one site


class Http:
    """Polite fetcher: honours robots.txt on every website, paces requests per site,
    names itself in the User-Agent, and never logs in or sends cookies."""

    def __init__(self, settings: Settings, db: DB):
        self.s = settings
        self.db = db
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def allowed(self, url: str) -> bool:
        """False when the site's robots.txt asks bots like Levi not to read this page."""
        u = urlparse(url)
        host = u.netloc.lower()
        if host in API_HOSTS:
            return True
        with self._lock:
            known = host in self._robots
        if not known:
            rp = urllib.robotparser.RobotFileParser()
            try:
                req = urllib.request.Request(f"{u.scheme}://{host}/robots.txt",
                                             headers={"User-Agent": self.s.user_agent})
                with urllib.request.urlopen(req, timeout=10) as r:
                    rp.parse(r.read().decode("utf-8", "replace").splitlines())
            except urllib.error.HTTPError as e:
                # 401/403 on robots.txt means "keep out"; a missing file means no rules
                rp = None if e.code in (401, 403) else "open"
            except Exception:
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
            wait = self._last.get(host, 0) + MIN_GAP_SECONDS - time.monotonic()
            self._last[host] = time.monotonic() + max(wait, 0)
        if wait > 0:
            time.sleep(wait)

    secrets: set = set()

    def add_secret(self, value: str | None) -> None:
        if value:
            self.secrets = self.secrets | {value}

    def get(self, url: str, *, headers: dict | None = None, data: bytes | None = None,
            cache_days: float | None = None, timeout: int = 20) -> tuple[int, str]:
        ttl = self.s.http_cache_days if cache_days is None else cache_days
        key = DB.key("http", url, headers, data)
        if ttl > 0:
            hit = self.db.cache_get(key, ttl)
            if hit is not None:
                return hit[0], hit[1]
        if not self.allowed(url):
            return 999, ""  # the site asked bots not to read this page: treat as no data
        self._pace(urlparse(url).netloc.lower())
        h = {"User-Agent": self.s.user_agent, "Accept-Encoding": "gzip"}
        h.update(headers or {})
        req = urllib.request.Request(url, headers=h, data=data)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
                status, text = r.status, body.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            status, text = e.code, ""
        except Exception:  # network errors are data, not crashes
            return 0, ""
        for secret in self.secrets:  # never cache or hand back an API key a response echoed
            text = text.replace(secret, "[redacted]")
        if ttl > 0 and status == 200:
            self.db.cache_put(key, [status, text])
        return status, text

    def json(self, url: str, **kw):
        status, text = self.get(url, **kw)
        if status != 200 or not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return None


def html_to_text(html: str, limit: int = 6000) -> str:
    """Compact visible text - what we send to an LLM instead of raw HTML (10-30x fewer tokens)."""
    html = re.sub(r"(?is)<(script|style|noscript|svg|head).*?</\1>", " ", html)
    text = unescape(re.sub(r"(?s)<[^>]+>", " ", html))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]
