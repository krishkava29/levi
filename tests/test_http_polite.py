import gzip
import io
import socket
import tempfile
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from levi.config import Settings
from levi.db import DB
from levi import collectors
import levi.http as lh
from levi.http import Http


def fake_robots(body=None, code=None):
    def opener(req, timeout=10):
        if code:
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, None)
        return io.BytesIO(body.encode())
    return opener


class Robots(unittest.TestCase):
    def http(self):
        return Http(Settings(), DB(Path(tempfile.mkdtemp()) / "t.db"))

    def test_disallowed_path_is_not_fetched(self):
        h = self.http()
        with mock.patch("levi.http._open", fake_robots("User-agent: *\nDisallow: /private/\n")):
            self.assertFalse(h.allowed("https://acme.com/private/page"))
            self.assertTrue(h.allowed("https://acme.com/locations/"))
            self.assertEqual(h.get("https://acme.com/private/page", cache_days=0), (999, ""))

    def test_missing_robots_means_no_rules_but_forbidden_means_keep_out(self):
        h = self.http()
        with mock.patch("levi.http._open", fake_robots(code=404)):
            self.assertTrue(h.allowed("https://open.example/"))
        with mock.patch("levi.http._open", fake_robots(code=403)):
            self.assertFalse(h.allowed("https://closed.example/"))

    def test_reddit_is_asked_like_any_website(self):
        h = self.http()
        with mock.patch("levi.http._open", fake_robots("User-agent: *\nDisallow: /\n")):
            self.assertEqual(collectors.reddit(h, "Acme"), ({}, {}))
        self.assertIn("www.reddit.com (robots.txt says no", h.quiet_sources())

    def test_documented_apis_skip_robots(self):
        h = self.http()
        with mock.patch("levi.http._open", side_effect=AssertionError("should not fetch robots")):
            self.assertTrue(h.allowed("https://web.archive.org/cdx/search/cdx?url=acme.com"))


class StartTests(unittest.TestCase):
    def test_the_first_requests_of_many_threads_all_go_out(self):
        """The shared opener was visible before it was complete, so a run's first requests came back empty."""
        import threading
        import time
        import urllib.request
        from concurrent.futures import ThreadPoolExecutor
        from levi import http as H
        real, gate = urllib.request.OpenerDirector.add_handler, threading.Barrier(8)

        def slow(self, h):
            time.sleep(0.01)
            real(self, h)

        def ask(_):
            gate.wait()
            try:
                return H._open(urllib.request.Request("http://127.0.0.1:9/"), timeout=1)
            except H.Inside:
                return "refused by the guard"
        with mock.patch.object(H, "_opener", None), mock.patch.object(urllib.request.OpenerDirector, "add_handler", slow), ThreadPoolExecutor(8) as pool:
            self.assertEqual(set(pool.map(ask, range(8))), {"refused by the guard"})


class InsideTests(unittest.TestCase):
    """A colleague, or a page Levi reads, must not be able to point the server at the firm's own network."""

    def setUp(self):
        hits = self.hits = []

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                if self.path == "/inward":
                    self.send_response(302)
                    self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
                    self.end_headers()
                elif self.path == "/bomb":
                    body = gzip.compress(b"0" * 30_000_000)
                    self.send_response(200)
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(200 if self.path == "/page" else 404)
                    self.end_headers()
                    self.wfile.write(b"hello" if self.path == "/page" else b"")

            def log_message(self, *a):
                pass
        self.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        for p in (mock.patch.object(lh, "_opener", None), mock.patch.object(lh, "MIN_GAP_SECONDS", 0),
                  mock.patch("urllib.request.getproxies", lambda: {})):
            p.start()
            self.addCleanup(p.stop)
        self.h = Http(Settings(), DB(Path(tempfile.mkdtemp()) / "t.db"))
        self.addCleanup(self.h.db.conn.close)

    def test_inside_addresses_and_other_schemes(self):
        for url in (self.url + "/page", "http://localhost/", "http://10.1.2.3/", "http://169.254.169.254/latest/", "http://[::1]/", "http://[::ffff:10.0.0.1]/",
                    "http://intranet/", "http://crm.internal/", "http://metadata.google.internal./", "file:///etc/passwd", "ftp://a.test/x", "data:,hi"):
            self.assertEqual(self.h.get(url, cache_days=0), (0, ""), url)
            self.assertFalse(self.h.download(url, Path(tempfile.mkdtemp()) / "x"))
        self.assertEqual(self.hits, [])

    def test_a_public_name_that_leads_inside(self):
        real = socket.getaddrinfo
        with mock.patch("socket.getaddrinfo", lambda host, *a, **k: real("127.0.0.1", *a, **k)):
            self.assertEqual(self.h.get(f"http://nice.example:{self.srv.server_port}/page", cache_days=0), (0, ""))
        self.assertEqual(self.hits, [])

    def test_redirects_inward_are_refused_and_bombs_are_cut_off(self):
        real = lh._check
        with mock.patch.object(lh, "_check", lambda ip: None if ip == "127.0.0.1" else real(ip)):  # pretend our test site is public
            self.assertEqual(self.h.get(self.url + "/page", cache_days=0), (200, "hello"))
            self.assertEqual(self.h.get(self.url + "/inward", cache_days=0), (0, ""))
            self.assertEqual(len(self.h.get(self.url + "/bomb", cache_days=0)[1]), lh.MAX_PAGE)


if __name__ == "__main__":
    unittest.main()
