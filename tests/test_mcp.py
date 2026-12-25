"""AI assistants over the network: the protocol at /mcp, how a person lets one in, and what it can and cannot do. No network."""
import base64
import hashlib
import http.client
import json
import os
import time
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlencode, urlparse

from levi import jobs, mcp, oauth, taste
from tests.test_app import PW, ServerCase
from tests.test_features import Case

BACK = "https://claude.ai/api/mcp/auth_callback"
PROOF = "p" * 50
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(PROOF.encode()).digest()).decode().rstrip("=")


class Remote(ServerCase):
    public = "https://levi.fund.test"

    def rpc(self, method, token=None, headers=None, **params):
        code, r = self.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, token=token, **(headers or {}))
        return code, r

    def tool(self, token, tool, /, **args):
        code, r = self.rpc("tools/call", token, name=tool, arguments=args)
        self.assertEqual(code, 200, r)
        return r["result"]["isError"], r["result"]["content"][0]["text"]

    def names(self, token):
        return {t["name"] for t in self.rpc("tools/list", token)[1]["result"]["tools"]}

    def form(self, path, **f):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=5)
        c.request("POST", path, urlencode(f), {"Host": self.host, "Content-Type": "application/x-www-form-urlencoded"})
        r = c.getresponse()
        out = r.status, json.loads(r.read())
        c.close()
        return out

    def client(self, uri=BACK, name="Claude"):
        code, r = self.req("POST", "/oauth/register", {"client_name": name, "redirect_uris": [uri], "token_endpoint_auth_method": "none"})
        self.assertEqual(code, 201, r)
        return r["client_id"]

    def request(self, cid, **more):
        return {"response_type": "code", "client_id": cid, "redirect_uri": BACK, "code_challenge": CHALLENGE, "code_challenge_method": "S256", "state": "s&1",
                "scope": " ".join(oauth.SCOPES), "resource": self.public + "/mcp"} | more

    def answer(self, cookie, b):
        code, r = self.req("POST", "/api/oauth/answer", b, cookie=cookie)
        self.assertEqual(code, 200, r)
        return {k: v[0] for k, v in parse_qs(urlparse(r["go"]).query).items()}

    def connect(self, cookie, **yes):
        cid = self.client()
        got = self.answer(cookie, self.request(cid) | {"allow": True} | yes)
        self.assertEqual((got["state"], got["iss"]), ("s&1", self.public))
        code, t = self.form("/oauth/token", grant_type="authorization_code", code=got["code"], client_id=cid, redirect_uri=BACK, code_verifier=PROOF, resource=self.public + "/mcp")
        self.assertEqual(code, 200, t)
        return cid, got["code"], t


class ConnectTests(Remote):
    def test_the_way_in_is_announced(self):
        self.person("admin")
        self.assertEqual(self.rpc("tools/list")[0], 401)
        where = self.head["WWW-Authenticate"].split('resource_metadata="')[1].split('"')[0]
        self.assertEqual(where, self.public + "/.well-known/oauth-protected-resource/mcp")
        r = self.req("GET", urlparse(where).path)[1]
        self.assertEqual((r["resource"], r["authorization_servers"]), (self.public + "/mcp", [self.public]))
        s = self.req("GET", "/.well-known/oauth-authorization-server")[1]
        self.assertEqual((s["issuer"], s["code_challenge_methods_supported"]), (self.public, ["S256"]))
        self.assertIn(b"<title>Levi</title>", self.req("GET", "/oauth/authorize?client_id=x")[1])

    def test_connect_use_refresh_and_end(self):
        cookie = self.person("admin")
        self.co("Acme")
        cid, _, t = self.connect(cookie, write=True)
        self.assertEqual(t["scope"], "levi:read levi:write")
        self.assertIn("Acme", self.tool(t["access_token"], "levi_search", query="acme")[1])
        self.assertEqual(self.req("GET", "/api/board", token=t["access_token"])[0], 401)  # good for /mcp and nothing else
        code, again = self.form("/oauth/token", grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=cid)
        self.assertEqual(code, 200)
        self.assertEqual(self.rpc("tools/list", t["access_token"])[0], 401)
        self.assertEqual(self.rpc("tools/list", again["access_token"])[0], 200)
        mine = self.req("GET", "/api/connections", cookie=cookie)[1]
        self.assertEqual([(c["name"], c["write"], c["ai"]) for c in mine["connections"]], [("Claude", True, False)])
        self.assertEqual(self.req("POST", "/api/connections/delete", {"id": mine["connections"][0]["id"]}, cookie=cookie)[0], 200)
        self.assertEqual(self.rpc("tools/list", again["access_token"])[0], 401)
        self.assertEqual({r["action"] for r in self.db.all("SELECT action FROM audit")} & {"connected an assistant", "disconnected an assistant"}, {"connected an assistant", "disconnected an assistant"})

    def test_a_copied_refresh_token_or_code_ends_the_connection(self):
        cookie = self.person("admin")
        cid, _, t = self.connect(cookie)
        new = self.form("/oauth/token", grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=cid)[1]
        self.assertEqual(self.form("/oauth/token", grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=cid), (400, mock.ANY))
        self.assertEqual(self.rpc("tools/list", new["access_token"])[0], 401)
        cid, code, t = self.connect(cookie)
        self.assertEqual(self.form("/oauth/token", grant_type="authorization_code", code=code, client_id=cid, redirect_uri=BACK, code_verifier=PROOF)[1]["error"], "invalid_grant")
        self.assertEqual(self.rpc("tools/list", t["access_token"])[0], 401)

    def test_a_code_needs_its_owner(self):
        cookie, cid = self.person("admin"), self.client()
        other = self.client("https://evil.test/cb", "Claude")
        for wrong in ({"code_verifier": "q" * 50}, {"client_id": other}, {"redirect_uri": "https://evil.test/cb"}, {"code": "x"}, {"code_verifier": ""}):
            code = self.answer(cookie, self.request(cid) | {"allow": True})["code"]
            f = {"grant_type": "authorization_code", "code": code, "client_id": cid, "redirect_uri": BACK, "code_verifier": PROOF} | wrong
            self.assertEqual(self.form("/oauth/token", **f)[1]["error"], "invalid_grant", wrong)
        with mock.patch.object(oauth, "CODE", -1):
            code = self.answer(cookie, self.request(cid) | {"allow": True})["code"]
        self.assertEqual(self.form("/oauth/token", grant_type="authorization_code", code=code, client_id=cid, redirect_uri=BACK, code_verifier=PROOF)[0], 400)

    def test_the_answer_never_goes_to_a_stranger(self):
        cookie, cid = self.person("admin"), self.client()
        for back in ("https://evil.test/cb", BACK + "/x", "https://claude.ai.evil.test/api/mcp/auth_callback", "javascript:alert(1)", "http://claude.ai/api/mcp/auth_callback"):
            self.assertEqual(self.req("POST", "/api/oauth/answer", self.request(cid, redirect_uri=back) | {"allow": True}, cookie=cookie)[0], 400, back)
        for uri in ("javascript:alert(1)", "http://evil.test/", "https://a@b.test/", "https://x.test/#f", "ftp://x.test/", "https://x.test/ y", "https://[bad", "", None, 5):
            self.assertEqual(self.req("POST", "/oauth/register", {"redirect_uris": [uri]})[0], 400, uri)
        for junk in ("x", "", "e30", "bnVsbA", "W10", base64.urlsafe_b64encode(b'{"n":"A","r":["javascript:1"]}').decode()):
            self.assertEqual(self.req("GET", "/api/oauth/ask?" + urlencode(self.request(junk)), cookie=cookie)[0], 400, junk)
        for body in (b"[]", b"x", b"[" * 100_000):
            c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=5)
            c.request("POST", "/oauth/register", body, {"Host": self.host})
            self.assertEqual(c.getresponse().status, 400)
            c.close()

    def test_a_program_on_this_computer_may_use_any_port(self):
        cookie, cid = self.person("admin"), self.client("http://localhost:3118/callback")
        ask = self.req("GET", "/api/oauth/ask?" + urlencode(self.request(cid, redirect_uri="http://127.0.0.1:50001/callback")), cookie=cookie)[1]
        self.assertTrue(ask["here"])
        self.assertEqual(self.req("GET", "/api/oauth/ask?" + urlencode(self.request(cid, redirect_uri="http://127.0.0.1:50001/other")), cookie=cookie)[0], 400)

    def test_refusals_travel_back(self):
        cookie, cid = self.person("admin"), self.client()
        self.assertEqual(self.answer(cookie, self.request(cid) | {"allow": False})["error"], "access_denied")
        self.assertEqual(self.answer(cookie, self.request(cid) | {"allow": "false"})["error"], "access_denied")
        self.assertEqual(self.answer(cookie, self.request(cid, code_challenge_method="plain") | {"allow": True})["error"], "invalid_request")
        self.assertEqual(self.answer(cookie, self.request(cid, resource="https://other.test/mcp") | {"allow": True})["error"], "invalid_target")
        self.assertEqual(self.answer(cookie, self.request(cid, response_type="token") | {"allow": True})["error"], "unsupported_response_type")

    def test_only_a_signed_in_person_can_say_yes(self):
        cookie, cid = self.person("admin"), self.client()
        token = self.req("POST", "/api/tokens/add", {"name": "script"}, cookie=cookie)[1]["token"]
        yes = self.request(cid) | {"allow": True}
        self.assertEqual(self.req("POST", "/api/oauth/answer", yes)[0], 401)
        self.assertEqual(self.req("POST", "/api/oauth/answer", yes, token=token)[0], 400)
        self.assertEqual(self.req("POST", "/api/oauth/answer", yes, cookie=cookie, Origin="https://evil.test")[0], 403)
        self.assertEqual(self.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, cookie=cookie)[0], 401)  # a browser session is not enough

    def test_leaving_ends_it(self):
        cookie = self.person("admin")
        self.person("analyst")
        uid = self.db.one("SELECT id FROM users WHERE role='analyst'")["id"]
        for how in (lambda: self.api.auth.update_user(uid, disabled=True), lambda: self.api.auth.reset_password(uid)):
            self.api.auth.update_user(uid, disabled=False)
            _, _, t = self.connect(self.req("POST", "/api/login", {"email": "analyst@fund.test", "password": PW}) and self.head["Set-Cookie"].split(";")[0])
            self.assertEqual(self.rpc("tools/list", t["access_token"])[0], 200)
            how()
            self.assertEqual(self.rpc("tools/list", t["access_token"])[0], 401)
        cid, _, t = self.connect(cookie)
        self.db.write("UPDATE connections SET until=0")
        self.assertEqual(self.rpc("tools/list", t["access_token"])[0], 401)
        self.db.write("UPDATE connections SET used=?", time.time() - 31 * 86400)
        self.assertEqual(self.form("/oauth/token", grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=cid)[0], 400)

    def test_can_be_turned_off(self):
        self.person("admin")
        self.api.mcp = False
        for m, p in (("POST", "/mcp"), ("GET", "/.well-known/oauth-authorization-server"), ("GET", "/oauth/authorize"), ("POST", "/oauth/register")):
            self.assertEqual(self.req(m, p, {} if m == "POST" else None)[0], 404, p)
        with mock.patch.dict(os.environ, LEVI_MCP="off"):
            from levi.web import Api
            self.assertFalse(Api(self.levi).mcp)


class RightsTests(Remote):
    def test_role_and_consent_both_count(self):
        admin = self.person("admin")
        viewer = self.person("viewer")
        co = self.co("Acme")
        reads = self.names(self.connect(admin)[2]["access_token"])
        self.assertNotIn("levi_set_status", reads)
        everything = self.names(self.connect(admin, write=True, ai=True)[2]["access_token"])
        self.assertLessEqual({"levi_set_status", "levi_enrich", "levi_start_ai_job"}, everything)
        self.assertEqual(self.connect(viewer, write=True, ai=True)[2]["scope"], "levi:read")
        t = self.connect(admin)[2]["access_token"]
        wrong, text = self.tool(t, "levi_set_status", company="Acme", state="passed")
        self.assertTrue(wrong and "may not do that" in text)
        self.assertEqual(self.db.company(co)["status"], "new")
        t = self.connect(admin, write=True)[2]["access_token"]
        self.person("admin", "second@fund.test")
        self.api.auth.update_user(1, role="viewer")  # a changed role counts at once
        self.assertEqual(self.names(t), reads)

    def test_api_tokens_work_without_ai(self):
        cookie = self.person("analyst", "a@fund.test") if self.db.one("SELECT 1 x FROM users") else self.person("admin")
        token = self.req("POST", "/api/tokens/add", {"name": "codex"}, cookie=cookie)[1]["token"]
        names = self.names(token)
        self.assertIn("levi_add_note", names)
        self.assertNotIn("levi_enrich", names)

    def test_nothing_dangerous_is_on_offer(self):
        names = self.names(self.connect(self.person("admin"), write=True, ai=True)[2]["access_token"])
        for word in ("delete", "send", "crm", "hubspot", "user", "token", "email", "export", "backup"):
            self.assertFalse([n for n in names if word in n], word)

    def test_writes_say_who_did_it(self):
        t = self.connect(self.person("admin"), write=True)[2]["access_token"]
        self.co("Acme")
        for name, args in (("levi_add_note", {"text": "Spoke", "kind": "call", "follow_up": "2030-01-31"}), ("levi_set_status", {"state": "passed", "reasons": [next(iter(taste.REASONS))], "note": "tiny"}),
                           ("levi_tag", {"tag": "south"}), ("levi_save_draft", {"subject": "Hello", "body": "Dear founder"})):
            self.assertFalse(self.tool(t, name, company="Acme", **args)[0], name)
        self.assertFalse(self.tool(t, "levi_add_company", name="Zed", state="tx")[0])
        self.assertIn("already tracked", self.tool(t, "levi_add_company", name="Zed")[1])
        self.assertEqual({r["who"] for r in self.db.all("SELECT who FROM touches")}, {"Admin (Claude)"})
        self.assertGreaterEqual({r["who"] for r in self.db.all("SELECT who FROM audit")}, {"Admin (Claude)"})
        self.assertIn("Dear founder", self.db.one("SELECT body FROM messages")["body"])
        self.assertIn("Hello", self.tool(t, "levi_outreach")[1])
        self.db.write("UPDATE companies SET no_contact=1")
        self.assertIn("not to be contacted", self.tool(t, "levi_save_draft", company="Acme", body="x")[1])
        self.assertIn("Admin", self.tool(t, "levi_template", company="Acme")[1])
        self.assertNotIn("Claude", self.tool(t, "levi_template", company="Acme")[1])

    def test_slow_work_becomes_a_job(self):
        t = self.connect(self.person("admin"), write=True)[2]["access_token"]
        self.co("Acme")
        with mock.patch.object(mcp, "WAIT", 0):
            text = self.tool(t, "levi_owner", company="Acme")[1]
        self.assertIn("goes on by itself", text)
        self.assertIn("waiting", self.tool(t, "levi_job", number=1)[1])
        self.assertIn("Admin (Claude)", self.tool(t, "levi_job")[1])
        self.db.write("UPDATE jobs SET status='done', result='All clear'")
        self.assertIn("All clear", self.tool(t, "levi_job", number=1)[1])
        self.assertTrue(self.tool(t, "levi_start_job", kind="backup")[0])

    def test_a_finished_job_answers_in_the_same_call(self):
        t = self.connect(self.person("admin"), write=True)[2]["access_token"]
        self.co("Acme")
        label, ai, who, _, params = jobs.KINDS["read"]
        with mock.patch.dict(jobs.KINDS, read=(label, ai, who, lambda levi, p: f"read {levi.db.company(p['company'])['name']}", params)):
            self.api.jobs.start()
            self.addCleanup(self.api.jobs.close)
            self.assertIn("read Acme", self.tool(t, "levi_read_site", company="Acme")[1])

    def test_arguments_are_checked(self):
        t = self.connect(self.person("admin"), write=True)[2]["access_token"]
        self.co("Acme")
        for name, args in (("levi_top", {"limit": 5000}), ("levi_top", {"limit": True}), ("levi_top", {"by": "luck"}), ("levi_add_from_directory", {"ids": ["1; DROP"], "thesis": "x"}),
                           ("levi_search", {"nope": 1}), ("levi_set_status", {"company": "Acme"}), ("levi_add_note", {"company": "Acme", "text": "x", "follow_up": "soon"}),
                           ("levi_add_note", {"company": "Acme", "text": "x" * 30_000}), ("levi_show", {"company": "Nobody"})):
            self.assertTrue(self.tool(t, name, **args)[0], (name, args))

    def test_a_bug_does_not_leak(self):
        t = self.connect(self.person("admin"))[2]["access_token"]
        with mock.patch("levi.mcp.leaderboard_rows", side_effect=KeyError("secret-path")):
            wrong, text = self.tool(t, "levi_top")
        self.assertTrue(wrong)
        self.assertNotIn("secret-path", text)
        self.assertIn("secret-path", self.log)


class WireTests(Remote):
    def setUp(self):
        super().setUp()
        self.token = self.req("POST", "/api/tokens/add", {"name": "x"}, cookie=self.person("admin"))[1]["token"]

    def modern(self, method, headers=None, version=mcp.NOW, **params):
        h = {"MCP-Protocol-Version": version, "Mcp-Method": method} | ({"Mcp-Name": params["name"]} if "name" in params else {}) | (headers or {})
        return self.rpc(method, self.token, {k: v for k, v in h.items() if v is not None}, _meta={mcp.META + "protocolVersion": version, mcp.META + "clientCapabilities": {}}, **params)

    def test_older_clients_start_with_a_handshake(self):
        code, r = self.rpc("initialize", self.token, protocolVersion="2025-06-18", capabilities={})
        self.assertEqual((code, r["result"]["protocolVersion"]), (200, "2025-06-18"))
        self.assertNotIn("resultType", r["result"])
        self.assertEqual(self.req("POST", "/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"}, token=self.token), (202, b""))
        self.assertEqual(self.rpc("tools/list", self.token, {"MCP-Protocol-Version": "2025-06-18"})[0], 200)
        self.assertEqual(self.rpc("tools/list", self.token, {"MCP-Protocol-Version": "1999-01-01"})[0], 400)
        self.assertEqual(self.rpc("ping", self.token)[1]["result"], {})

    def test_newer_clients_say_it_in_every_request(self):
        code, r = self.modern("server/discover")
        self.assertEqual((code, r["result"]["resultType"]), (200, "complete"))
        self.assertEqual(r["result"]["supportedVersions"][0], mcp.NOW)
        r = self.modern("tools/list")[1]["result"]
        self.assertEqual((r["cacheScope"], r["_meta"][mcp.META + "serverInfo"]["name"]), ("private", "levi"))
        self.assertFalse(self.modern("tools/call", name="levi_top", arguments={})[1]["result"]["isError"])
        self.assertEqual(self.modern("tools/call", {"Mcp-Name": "=?base64?bGV2aV90b3A=?="}, name="levi_top", arguments={})[0], 200)
        for h in ({"Mcp-Name": "levi_show"}, {"Mcp-Name": None}, {"Mcp-Method": "tools/list"}, {"MCP-Protocol-Version": "2025-11-25"}, {"Mcp-Name": "=?base64?!?="}):
            code, r = self.modern("tools/call", h, name="levi_top", arguments={})
            self.assertEqual((code, r["error"]["code"]), (400, -32020), h)
        code, r = self.modern("tools/list", version="2099-01-01")
        self.assertEqual((code, r["error"]["code"], r["error"]["data"]["supported"][0]), (400, -32022, mcp.NOW))
        for m in ("ping", "initialize", "resources/list"):
            self.assertEqual(self.modern(m)[0], 404, m)

    def test_odd_requests(self):
        for m in ("GET", "DELETE"):
            self.assertEqual(self.req(m, "/mcp", token=self.token)[0], 405)
            self.assertEqual(self.head["Allow"], "POST")
        self.assertEqual(self.req("DELETE", "/")[0], 405)
        self.assertEqual(self.req("POST", "/mcp", [1], token=self.token)[0], 400)
        self.assertEqual(self.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": [1]}, token=self.token)[1]["error"]["code"], -32602)
        self.assertEqual(self.req("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": ["x"], "arguments": 4}}, token=self.token)[1]["error"]["code"], -32602)
        self.assertEqual(self.req("POST", "/mcp", "x" * 200_001, token=self.token)[0], 413)
        self.assertEqual(self.rpc("tools/list", self.token, {"Origin": "https://evil.test"})[0], 403)
        self.assertEqual(self.rpc("tools/list", self.token, {"Host": "evil.test"})[0], 403)
        self.assertEqual(self.rpc("tools/list", self.token, {"Content-Type": "text/plain"})[0], 415)

    def test_prompts(self):
        names = [p["name"] for p in self.rpc("prompts/list", self.token)[1]["result"]["prompts"]]
        self.assertIn("call_prep", names)
        r = self.rpc("prompts/get", self.token, name="call_prep", arguments={"company": "Acme {x}"})[1]
        self.assertIn("Acme {x}", r["result"]["messages"][0]["content"]["text"])
        self.assertEqual(self.rpc("prompts/get", self.token, name="call_prep")[1]["error"]["code"], -32602)


class OwnComputerTests(ServerCase):
    def test_no_sign_in_without_accounts(self):
        self.co("Acme")
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "levi_top", "arguments": {}}}
        self.assertIn("Acme", self.req("POST", "/mcp", body)[1]["result"]["content"][0]["text"])
        self.assertEqual(self.req("POST", "/mcp", body, Origin="https://evil.test")[0], 403)
        self.assertEqual(self.req("GET", "/.well-known/oauth-authorization-server")[0], 404)
        self.assertTrue(self.req("GET", "/api/connections")[1]["url"].startswith("http://127.0.0.1:"))
        self.person("admin")  # from the first account on, everyone signs in
        self.assertEqual(self.req("POST", "/mcp", body)[0], 401)


class LocalTests(Case):
    def test_stdio_writes_as_you(self):
        co = self.co("Acme")
        s = mcp.Server(self.levi)
        self.assertNotIn("levi_start_job", s.tools)
        r = s.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "levi_add_note", "arguments": {"company": "Acme", "text": "hi"}}})
        self.assertFalse(r["result"]["isError"], r)
        self.assertIsNone(self.db.touches(co)[0]["who"])
        self.assertEqual(s.handle({"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {"_meta": {mcp.META + "protocolVersion": mcp.NOW}}})["result"]["resultType"], "complete")

    def test_every_tool_is_described(self):
        for t in mcp.Server(self.levi, allow_llm=True).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]:
            self.assertTrue(t["title"] and len(t["description"]) > 20 and len(t["name"]) < 64, t["name"])


if __name__ == "__main__":
    unittest.main()
