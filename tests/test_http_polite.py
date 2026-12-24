import io
import tempfile
import unittest
import urllib.error
from unittest import mock

from levi.config import Settings
from levi.db import DB
from levi import collectors
from levi.http import Http


def fake_robots(body=None, code=None):
    def opener(req, timeout=10):
        if code:
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, None)
        return io.BytesIO(body.encode())
    return opener


class Robots(unittest.TestCase):
    def http(self):
        from pathlib import Path
        return Http(Settings(), DB(Path(tempfile.mkdtemp()) / "t.db"))

    def test_disallowed_path_is_not_fetched(self):
        h = self.http()
        with mock.patch("urllib.request.urlopen", fake_robots("User-agent: *\nDisallow: /private/\n")):
            self.assertFalse(h.allowed("https://acme.com/private/page"))
            self.assertTrue(h.allowed("https://acme.com/locations/"))
            self.assertEqual(h.get("https://acme.com/private/page", cache_days=0), (999, ""))

    def test_missing_robots_means_no_rules_but_forbidden_means_keep_out(self):
        h = self.http()
        with mock.patch("urllib.request.urlopen", fake_robots(code=404)):
            self.assertTrue(h.allowed("https://open.example/"))
        with mock.patch("urllib.request.urlopen", fake_robots(code=403)):
            self.assertFalse(h.allowed("https://closed.example/"))

    def test_reddit_is_asked_like_any_website(self):
        h = self.http()
        with mock.patch("urllib.request.urlopen", fake_robots("User-agent: *\nDisallow: /\n")):
            self.assertEqual(collectors.reddit(h, "Acme"), ({}, {}))
        self.assertIn("www.reddit.com (robots.txt says no", h.quiet_sources())

    def test_documented_apis_skip_robots(self):
        h = self.http()
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("should not fetch robots")):
            self.assertTrue(h.allowed("https://web.archive.org/cdx/search/cdx?url=acme.com"))


if __name__ == "__main__":
    unittest.main()
