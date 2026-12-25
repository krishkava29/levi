"""What connects Levi to a firm's own systems: two-factor, single sign-on, HubSpot, the provider register. All faked, no network."""
import base64
import hashlib
import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock
from urllib.parse import parse_qs, urlparse

from levi import auth, hubspot, jobs, register
from levi.auth import totp, totp_step
from tests.test_app import PW, ServerCase
from tests.test_features import Case


class TwoFactorTests(ServerCase):
    public = "https://levi.fund.test"

    def test_codes_match_the_standard(self):
        secret = base64.b32encode(b"12345678901234567890").decode()  # RFC 6238, appendix B
        for t, want in ((59, "287082"), (1111111109, "081804"), (20000000000, "353130")):
            self.assertEqual(totp(secret, t // 30), want)

    def turn_on(self, cookie):
        secret = self.req("POST", "/api/2fa/start", {}, cookie)[1]["secret"]
        self.assertEqual(self.req("POST", "/api/2fa/on", {"secret": secret, "code": "000000x"}, cookie)[0], 400)
        code, r = self.req("POST", "/api/2fa/on", {"secret": secret, "code": totp(secret, int(time.time() // 30))}, cookie)
        self.assertEqual((code, len(r["codes"])), (200, 10))
        return secret, r["codes"]

    def login(self, **kw):
        return self.req("POST", "/api/login", {"email": "admin@fund.test", "password": PW} | kw)

    def test_password_alone_is_no_longer_enough(self):
        cookie = self.person("admin")
        secret, codes = self.turn_on(cookie)
        code, r = self.login()
        self.assertEqual((code, r.get("code")), (400, True))
        self.assertNotIn("Set-Cookie", self.head)
        self.assertNotIn("code", self.login(password="wrong")[1])  # a wrong password learns nothing about the second step
        now = int(time.time() // 30)
        self.assertEqual(self.login(code=totp(secret, now))[0], 400)  # used once to turn it on
        self.assertEqual(self.login(code=totp(secret, now + 1))[0], 200)
        self.assertEqual(self.login(code=totp(secret, now + 1))[0], 400)
        self.assertEqual(self.login(code=codes[0].lower())[0], 200)
        self.assertEqual(self.login(code=codes[0])[0], 400)
        self.assertNotIn(codes[1].replace("-", ""), json.dumps(self.db.all("SELECT * FROM users")))

    def test_guessing_codes_is_slowed(self):
        self.turn_on(self.person("admin"))
        self.assertEqual([self.login(code=f"{i:06}")[0] for i in range(7)][-1], 429)

    def test_turning_it_off_needs_the_password_and_a_token_cannot(self):
        cookie = self.person("admin")
        token = self.req("POST", "/api/tokens/add", {"name": "x"}, cookie)[1]["token"]
        self.turn_on(cookie)
        self.assertEqual(self.req("POST", "/api/2fa/off", {"password": "no"}, cookie)[0], 400)
        for path in ("start", "on", "off"):
            self.assertEqual(self.req("POST", f"/api/2fa/{path}", {"password": PW}, token=token)[0], 400)
        self.assertEqual(self.req("POST", "/api/2fa/off", {"password": PW}, cookie)[0], 200)
        self.assertEqual(self.login()[0], 200)

    def test_a_firm_can_require_it(self):
        with mock.patch.dict(os.environ, {"LEVI_REQUIRE_2FA": "1"}):
            cookie = self.person("admin")
            self.assertEqual(self.req("GET", "/api/board", cookie=cookie)[0], 403)
            self.turn_on(cookie)
            self.assertEqual(self.req("GET", "/api/board", cookie=cookie)[0], 200)


class SsoTests(ServerCase):
    """A complete provider in a few lines, so that Levi's side runs for real."""
    public = "https://levi.fund.test"

    def setUp(self):
        case = self
        self.claims, self.codes, self.conf, self.me = {}, {}, {}, {}

        class Idp(BaseHTTPRequestHandler):
            def answer(self, obj):
                body = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/me":
                    return self.answer(case.me if self.headers["Authorization"] == "Bearer at" else {})
                self.answer(case.conf | {"issuer": case.issuer, "authorization_endpoint": case.issuer + "/auth", "token_endpoint": case.issuer + "/token"})

            def do_POST(self):
                f = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()}
                asked = case.codes.pop(f["code"], None)
                if case.conf.get("token_endpoint_auth_methods_supported") == ["client_secret_basic"]:
                    assert "client_secret" not in f
                    f["client_secret"] = base64.b64decode(self.headers["Authorization"][6:]).decode().partition(":")[2]
                proof = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).decode().rstrip("=")
                if not asked or proof != asked["code_challenge"] or f["client_secret"] != "shh" or f["redirect_uri"] != asked["redirect_uri"]:
                    return self.answer({"error": "invalid_grant"})
                c = {"iss": case.issuer, "aud": "levi", "exp": time.time() + 300, "nonce": asked["nonce"], "email": "Ana@fund.test", "email_verified": True} | case.claims
                c = {k: v for k, v in c.items() if v is not None}
                self.answer({"access_token": "at", "id_token": "x." + base64.urlsafe_b64encode(json.dumps(c).encode()).decode().rstrip("=") + ".y"})

            def log_message(self, *a):
                pass
        idp = HTTPServer(("127.0.0.1", 0), Idp)
        threading.Thread(target=idp.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(idp.server_close)
        self.addCleanup(idp.shutdown)
        self.issuer = f"http://127.0.0.1:{idp.server_port}"
        p = mock.patch.dict(os.environ, {"LEVI_OIDC_ISSUER": self.issuer, "LEVI_OIDC_CLIENT_ID": "levi", "LEVI_OIDC_CLIENT_SECRET": "shh"})
        p.start()
        self.addCleanup(p.stop)
        super().setUp()

    def go(self, change=lambda q: q, keep=None):
        self.assertEqual(self.req("GET", "/sso/start")[0], 302)
        asked = {k: v[0] for k, v in parse_qs(urlparse(self.head["Location"]).query).items()}
        cookie = self.head["Set-Cookie"].split(";")[0]
        self.codes["c1"] = asked
        q = change({"code": "c1", "state": asked["state"]})
        code, _ = self.req("GET", "/sso/callback?" + "&".join(f"{k}={v}" for k, v in q.items()), cookie=cookie if keep is None else keep)
        self.assertEqual(code, 302)
        return self.head["Location"], self.head["Set-Cookie"].split(";")[0]

    def test_people_with_an_account_get_in_and_nobody_else(self):
        self.assertEqual(self.go()[0], "/?signin=unknown")
        self.api.auth.add_user("ana@fund.test", "Ana", "admin")
        where, cookie = self.go()
        self.assertEqual(where, "/")
        self.assertEqual(self.req("GET", "/api/board", cookie=cookie)[0], 200)
        self.assertEqual(self.req("GET", "/api/audit", cookie=cookie)[1]["entries"][0]["action"], "signed in with single sign-on")
        self.db.write("UPDATE users SET disabled=1")
        self.assertEqual(self.go()[0], "/?signin=unknown")

    def test_forged_answers_are_refused(self):
        self.api.auth.add_user("ana@fund.test", "Ana", "admin")
        self.assertEqual(self.go(lambda q: q | {"state": "other"})[0], "/?signin=failed")
        self.assertEqual(self.go(keep="levi-sso=")[0], "/?signin=failed")  # a link sent to someone else's browser
        self.assertEqual(self.go(lambda q: q | {"code": "stolen"})[0], "/?signin=failed")
        for bad in ({"iss": "https://evil.test"}, {"aud": "other"}, {"exp": 1}, {"nonce": "old"}, {"email_verified": False}, {"email": ""}, {"azp": "other"}):
            self.claims = bad
            self.assertEqual(self.go()[0], "/?signin=failed", bad)
        self.claims = {}
        self.assertEqual(self.go()[0], "/")

    def test_a_provider_that_keeps_the_email_apart(self):
        self.api.auth.add_user("ana@fund.test", "Ana", "admin")
        self.conf = {"userinfo_endpoint": self.issuer + "/me", "token_endpoint_auth_methods_supported": ["client_secret_basic"]}
        self.claims = {"sub": "7", "email": None, "email_verified": None}
        for me, where in (({"sub": "7", "email": "ana@fund.test"}, "/"), ({"sub": "8", "email": "ana@fund.test"}, "/?signin=failed"),
                          ({"sub": "7", "email": "ana@fund.test", "email_verified": False}, "/?signin=failed"), ({}, "/?signin=failed")):
            self.me = me
            self.assertEqual(self.go()[0], where, me)

    def test_passwords_can_be_switched_off(self):
        self.assertEqual(self.req("GET", "/api/signin")[1], {"sso": True, "password": True})
        with mock.patch.dict(os.environ, {"LEVI_PASSWORD_LOGIN": "off"}):
            self.serve(self.public)
        self.assertEqual(self.req("GET", "/api/signin")[1], {"sso": True, "password": False})
        self.api.auth.add_user("ana@fund.test", "Ana", "admin", PW)
        self.assertEqual(self.req("POST", "/api/login", {"email": "ana@fund.test", "password": PW})[0], 403)

    def test_a_shared_microsoft_address_is_refused(self):
        with mock.patch.dict(os.environ, {"LEVI_OIDC_ISSUER": "https://login.microsoftonline.com/common/v2.0"}), self.assertRaises(ValueError):
            self.serve(self.public)


class HubSpotTests(Case):
    def setUp(self):
        super().setUp()
        self.records = [{"name": f"Old {i}", "domain": f"old{i}.test"} for i in range(150)] + [{"name": "Web Only", "domain": None, "website": "https://www.webonly.test/"}]
        self.sent, self.codes = [], []
        for p in (mock.patch.dict(os.environ, {"HUBSPOT_TOKEN": "pat-secret"}), mock.patch.object(self.levi.http, "get", self.api), mock.patch("levi.hubspot.time.sleep")):
            p.start()
            self.addCleanup(p.stop)

    def api(self, url, data=None, headers=None, cache_days=None):
        self.assertEqual(headers["Authorization"], "Bearer pat-secret")
        self.assertEqual(cache_days, 0)
        if self.codes and self.codes[0] != 200:
            return self.codes.pop(0), ""
        q, body = parse_qs(urlparse(url).query), json.loads(data) if data else None
        rec = [{"id": str(i), "properties": r} for i, r in enumerate(self.records)]
        if url.endswith("/search"):
            assert len(data) <= 3000, len(data)
            f = body["filterGroups"][0]["filters"][0]
            assert f["operator"] == "IN" and len(f["values"]) <= 100 and all(v == v.lower() for v in f["values"])
            return 200, json.dumps({"results": [r for r in rec if (r["properties"].get(f["propertyName"]) or "").rstrip("/") in f["values"]]})
        if url.endswith("/batch/create"):
            assert len(body["inputs"]) <= 100
            self.sent += [i["properties"] for i in body["inputs"]]
            self.records += [i["properties"] for i in body["inputs"]]
            return 201, json.dumps({"results": []})
        at = int(q.get("after", ["0"])[0])
        more = {"paging": {"next": {"after": str(at + 100)}}} if at + 100 < len(rec) else {}
        return 200, json.dumps({"results": rec[at:at + 100]} | more)

    def test_reads_everything_and_adds_only_what_is_missing(self):
        a = self.co("Fresh Vets", website="https://www.fresh.test", state="TX")
        b, c, d = self.co("Old 120", website="old120.test"), self.co("No Site"), self.co("Web Only", website="webonly.test")
        self.co("Only New", website="new.test")  # not in the pipeline: stays here
        for x in (a, b, c, d):
            self.db.set_status(x, "pipeline")
        said = hubspot.sync(self.levi)
        self.assertEqual([(s["name"], s["domain"], s["state"]) for s in self.sent], [("Fresh Vets", "fresh.test", "TX")])
        self.assertIn("No Site", said)
        self.assertIn("2 were already there", said)
        self.assertEqual(self.db.known_matcher()("Old 7", "old7.test"), "HubSpot")
        hubspot.sync(self.levi)
        self.assertEqual(len(self.sent), 1)

    def test_a_hundred_long_names_and_a_second_click(self):
        for i in range(120):
            self.db.set_status(self.co(f"Company {i}", website=f"https://www.a-rather-long-company-name-{i}.example.test"), "contacted")
        rows = [dict(c) for c in self.db.companies()]
        self.assertEqual(len(hubspot.push(self.levi, rows)["created"]), 120)
        self.records = []  # HubSpot's search does not know them yet
        self.assertEqual(hubspot.push(self.levi, rows)["created"], [])

    def test_a_failed_read_keeps_the_old_list_and_says_why(self):
        self.db.add_known("Kept", "kept.test", "HubSpot")
        self.codes = [401]
        with self.assertRaisesRegex(RuntimeError, "token"):
            hubspot.sync(self.levi)
        self.assertEqual(len(self.db.known()), 1)
        self.codes = [429, 200]
        self.assertEqual(hubspot.pull(self.levi), 151)


class RegisterTests(Case):
    def row(self, n, name, street, zip5="75001", desc="Clinic/Center, Dental", **basic):
        return {"number": str(n), "basic": {"organization_name": name, "status": "A", "authorized_official_last_name": "SECRETPERSON"} | basic, "other_names": [],
                "taxonomies": [{"desc": desc, "primary": True}], "addresses": [{"address_purpose": "LOCATION", "address_1": street, "city": "DALLAS", "state": "TX", "postal_code": zip5 + "0000"}]}

    def fake(self, rows, limit=1200):
        def get(url, **kw):
            q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
            area, word = q.get("postal_code", "").rstrip("*"), q["taxonomy_description"][:-1]
            hit = [r for r in rows if r["addresses"][0]["postal_code"].startswith(area) and word in r["taxonomies"][0]["desc"]][:limit]
            at = int(q["skip"])
            return {"results": hit[at:at + 200]}
        p = mock.patch.object(self.levi.http, "json", get)
        p.start()
        self.addCleanup(p.stop)

    def test_groups_by_owner_and_leaves_people_out(self):
        self.fake([self.row(1, "BRIGHT SMILES, P.L.L.C.", "1 Main St"), self.row(2, "Bright Smiles PLLC", "2 Oak St", "77001"), self.row(3, "BRIGHT SMILES PLLC", "2 OAK ST.", "77001"),
                   self.row(4, "NORTH LLC", "3 Elm", parent_organization_legal_business_name="BRIGHT SMILES PLLC"), self.row(5, "JO DOE DDS PA", "9 Solo"),
                   self.row(6, "CLOSED INC", "1 A", status="D"), self.row(7, "CLOSED INC", "2 A", status="D"),
                   self.row(8, "HOSPITAL INC", "1 H", desc="Hospital, Dental") | {"taxonomies": [{"desc": "Hospital", "primary": True}, {"desc": "Dental", "primary": False}]}])
        r = register.add(self.levi, "Dental", "tx")
        self.assertEqual([(g["name"], g["locations"]) for g in r["groups"]], [("Bright Smiles", 3)])
        co = self.db.company("Bright Smiles")
        self.assertEqual((co["state"], json.loads(co["profile"])["register"]["locations"]), ("TX", 3))
        self.assertNotIn("SECRETPERSON", json.dumps([dict(x) for x in self.db.companies()]))
        self.assertIsNone(self.levi.db.latest_signals(co["id"]).get("_facts"))  # a registration count is not a fact about size
        self.assertEqual(register.add(self.levi, "dental", "TX")["updated"], 1)

    def test_a_big_state_is_asked_area_by_area(self):
        rows = [self.row(i, f"G{i % 900} LLC", f"{i} St", f"{75 + i % 5}{i % 10}01") for i in range(3000)]
        rows += [self.row(5000 + i, "CROWDED LLC", f"{i} St", f"7700{i % 2}") for i in range(2000)]  # one three-digit area
        self.fake(rows)
        r = register.groups(self.levi, "dental", "TX")
        self.assertEqual((r["registrations"], r["incomplete"]), (5000, []))

    def test_one_group_under_several_spellings(self):
        for a, b in (("SOUTH DENTAL L P", "South Dental, LLC"), ("HEALTH ASSOCIATES OF TX PLLC", "HEALTH ASSOCIATES OF TEXAS"), ("DBA MINT INC", "MINT")):
            self.assertEqual(register._key(a), register._key(b))

    def test_unknown_requests(self):
        for a in (("plumbing", "TX"), ("dental", "Texas"), ("dental", "XX")):
            with self.assertRaises(ValueError):
                register.groups(self.levi, *a)

    def test_as_a_job(self):
        self.fake([self.row(1, "A LLC", "1 Main"), self.row(2, "A LLC", "2 Main")])
        p = jobs.clean(self.db, "register", {"sector": "dental", "state": "TX"})
        self.assertIn("1 added", jobs.KINDS["register"][3](self.levi, p))


class CodeStepTests(unittest.TestCase):
    def test_clock_drift(self):
        s = "A" * 32
        with mock.patch.object(auth.time, "time", lambda: 3000.0):
            self.assertEqual([totp_step(s, totp(s, n)) for n in (98, 99, 100, 101, 102)], [0, 99, 100, 101, 0])


if __name__ == "__main__":
    unittest.main()
