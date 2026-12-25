"""MCP server (stdio), so any assistant that speaks the Model Context Protocol can use Levi as its tools.

Standard library only: the transport is one JSON-RPC message per line. Tools that spend the user's LLM budget
are left out unless the server is started with --allow-llm.
"""
from __future__ import annotations

import json
import sys

from . import analysis as A
from . import digest as D
from . import directory as DR
from . import fill as F
from . import outreach as O
from . import geo, reader, taste
from . import owner as OW
from .db import STATUSES
from .report import dossier_md, leaderboard_rows

VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
CO = {"company": {"type": "string", "description": "Company name or id"}}
TH = {"thesis": {"type": "string", "description": "Limit to one thesis (optional)"}}
LIM = {"limit": {"type": "integer", "minimum": 1, "maximum": 100}}
SMALL = ("id", "name", "location", "category", "ownership", "levi_alpha", "levi_score", "coverage", "rev_low", "rev_high",
         "rev_confidence", "reasons", "concerns", "status", "in_crm")


class ToolError(ValueError):
    pass


def _tools(levi):
    def cid(a):
        row = levi.db.company(str(a.get("company", "")))
        if not row:
            near = [r["name"] for r in levi.db.search(str(a.get("company", ""))[:40], 5)]
            raise ToolError(f"unknown company: {a.get('company')!r}" + (f". Did you mean: {', '.join(near)}?" if near else ""))
        return row["id"]

    def thesis(a):
        return levi.thesis(a["thesis"])["name"] if a.get("thesis") else None

    def top(a):
        rows = leaderboard_rows(levi, thesis(a), by=a.get("by", "alpha"), limit=a.get("limit", 15), include_passed=False)
        return [{k: r.get(k) for k in SMALL} for r in rows]

    def status(a):
        if a.get("state") not in STATUSES:
            raise ToolError(f"state must be one of {', '.join(STATUSES)}")
        levi.db.set_status(cid(a), a["state"], [r for r in a.get("reasons") or [] if r in taste.REASONS])
        return "ok"

    def note(a):
        if not str(a.get("text", "")).strip():
            raise ToolError("text is empty")
        levi.db.add_touch(cid(a), a.get("kind", "note"), a["text"])
        return "ok"

    def enrich(a):
        c = cid(a)
        levi.enrich(c)
        levi.score_company(c)
        return dossier_md(levi.dossier(c))

    def collect(a):
        c = cid(a)
        found = levi.collect_free(c)
        card = levi.score_company(c)
        return {"signals_found": found, "alpha": card.alpha, "score": card.score}

    def fill_gaps(a):
        c = cid(a)
        return F.to_md(F.fill(levi, levi.db.leaderboard(cid=c), probe=False))

    def owner_check(a):
        return OW.to_md(OW.run(levi, [{"id": cid(a)}], ai=False))

    def market(a):
        if not DR.about(levi.s.home):
            return "The company directory is not loaded. The user can load it with `levi directory --load` (free, about 450 MB)."
        codes = DR.industries(a.get("industry") or "")
        if a.get("industry") and not codes:
            raise ValueError("no industry of that name")
        f = DR.clean({"naics": codes[0]["code"] if codes else "", "state": a.get("state"), "name": a.get("name"),
                      "min_jobs": a.get("min_people"), "max_jobs": a.get("max_people")})
        said = f"Industry: {codes[0]['title']} ({codes[0]['code']})\n" if codes else ""
        return said + DR.to_text(DR.search(levi.s.home, f, per_page=a.get("limit", 10)), DR.sizes(levi.s.home, f))

    # name -> (description, input properties, required, function, kind: read | write | llm)
    return {
        "levi_top": ("Ranked acquisition targets. Alpha = quality discounted by how known the company already is to buyers. "
                     "Revenue figures are estimates; always repeat the range and confidence.",
                     TH | LIM | {"by": {"type": "string", "enum": ["alpha", "score"]}}, [], top, "read"),
        "levi_search": ("Find tracked companies by name, category or website.", {"query": {"type": "string"}} | LIM, ["query"],
                        lambda a: levi.db.search(a["query"], a.get("limit", 10)), "read"),
        "levi_show": ("Full dossier with sources for one company.", CO, ["company"], lambda a: dossier_md(levi.dossier(cid(a))), "read"),
        "levi_explain": ("Why a company scores as it does, and which missing fact would move the score most.", CO, ["company"],
                         lambda a: A.explain_md(A.explain(levi, cid(a))), "read"),
        "levi_compare": ("Side-by-side comparison of two to six companies.",
                         {"companies": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 6}}, ["companies"],
                         lambda a: A.compare_md(A.compare(levi, [cid({"company": c}) for c in a["companies"]])), "read"),
        "levi_similar": ("Tracked companies most like a given one.", CO | LIM, ["company"],
                         lambda a: A.similar(levi, cid(a), a.get("limit", 10)), "read"),
        "levi_addons": ("Tracked companies that could bolt on to a platform company. May be empty.", CO | LIM, ["company"],
                        lambda a: A.addons(levi, cid(a), a.get("limit", 10)), "read"),
        "levi_digest": ("What changed recently: follow-ups due, first calls, tells, movers.",
                        TH | {"days": {"type": "integer", "minimum": 1, "maximum": 365}}, [],
                        lambda a: D.to_md(D.build(levi, thesis(a), a.get("days", 7))), "read"),
        "levi_directory": ("Search about 700,000 US companies by industry, state, people and name (not only tracked ones). Headcount and payroll are "
                           "from 2020-21 loan records and revenue is an estimate: always say so. Some have since closed or been sold.",
                           {"industry": {"type": "string"}, "state": {"type": "string"}, "name": {"type": "string"}, "min_people": {"type": "integer"},
                            "max_people": {"type": "integer"}} | LIM, [], market, "read"),
        "levi_hooks": ("Sourced reasons to contact a founder now, and anything to read first.", CO, ["company"],
                       lambda a: O.to_md(O.hooks(levi, cid(a))), "read"),
        "levi_collect": ("Refresh free public signals for one company (no LLM budget).", CO, ["company"], collect, "write"),
        "levi_owner": ("Check known buyers' own pages for signs that a company was already sold (no LLM budget). 'No sale found' is not "
                       "proof of independence; say so.", CO, ["company"], owner_check, "write"),
        "levi_set_status": ("Move a company through the pipeline.", CO | {"state": {"type": "string", "enum": STATUSES}, "reasons": {"type": "array", "items": {"type": "string", "enum": list(taste.REASONS)},
                                 "description": "Why the user passed. Only what the user said."}},
                            ["company", "state"], status, "write"),
        "levi_call_list": ("Who to call first, from facts read on companies' own websites, each with its words and link. What a site says about its "
                           "owner is a claim.", TH | LIM, [], lambda a: reader.calls_text(reader.call_list(levi, thesis(a))[:a.get("limit", 10)]), "read"),
        "levi_read_site": ("Read one company's own website for facts (no LLM budget).", CO, ["company"],
                           lambda a: reader.to_text(reader.run(levi, [levi.db.company(cid(a))])), "write"),
        "levi_nearby": ("Smaller companies in the same trade near one the user owns, tracked or not. Headcounts are from 2020-21 and revenue is estimated.",
                        CO | LIM | {"miles": {"type": "integer", "minimum": 1, "maximum": 500}}, ["company"],
                        lambda a: geo.to_text(geo.near(levi, cid(a), a.get("miles", 50), limit=a.get("limit", 25))), "read"),
        "levi_taste": ("What Levi learned from the companies the user contacted or passed on, or why it has not learned yet.", {}, [],
                       lambda a: taste.to_text(taste.summary(levi)), "read"),
        "levi_add_note": ("Log a note, call, email or meeting.",
                          CO | {"text": {"type": "string"}, "kind": {"type": "string", "enum": ["note", "call", "email", "meeting"]}},
                          ["company", "text"], note, "write"),
        "levi_fill": ("Look up the missing facts that would move one company's score most. Only facts confirmed on the cited page are "
                      "scored. Spends one LLM call from the user's budget.", CO, ["company"], fill_gaps, "llm"),
        "levi_enrich": ("Deep web research on one company. Spends one LLM call from the user's budget.", CO, ["company"], enrich, "llm"),
    }


class Server:
    def __init__(self, levi, allow_llm: bool = False):
        self.tools = {k: v for k, v in _tools(levi).items() if allow_llm or v[4] != "llm"}

    def handle(self, msg) -> dict | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return _err(msg.get("id") if isinstance(msg, dict) else None, -32600, "invalid request")
        if "id" not in msg:
            return None  # notifications get no answer
        i, method, params = msg["id"], msg["method"], msg.get("params") or {}
        if method == "initialize":
            want = params.get("protocolVersion")
            return _ok(i, {"protocolVersion": want if want in VERSIONS else VERSIONS[0], "capabilities": {"tools": {}},
                           "serverInfo": {"name": "levi", "version": _version()},
                           "instructions": "Levi tracks private, founder-owned acquisition targets. Revenue and EBITDA are "
                                           "estimates: always give the range, confidence and method. Cite source URLs."})
        if method == "ping":
            return _ok(i, {})
        if method == "tools/list":
            return _ok(i, {"tools": [{
                "name": n, "description": d,
                "inputSchema": {"type": "object", "properties": props, "required": req, "additionalProperties": False},
                "annotations": {"readOnlyHint": kind == "read", "destructiveHint": False}}
                for n, (d, props, req, _, kind) in self.tools.items()]})
        if method == "tools/call":
            return self._call(i, params)
        return _err(i, -32601, f"unknown method {method}")

    def _call(self, i, params):
        tool, args = self.tools.get(params.get("name")), params.get("arguments") or {}
        if not tool:
            return _err(i, -32602, f"unknown tool {params.get('name')}")
        _, props, req, fn, _ = tool
        try:
            bad = [k for k in req if k not in args] or [k for k in args if k not in props]
            if bad:
                raise ToolError(f"missing or unknown argument: {', '.join(bad)}")
            for k, v in args.items():
                want = {"integer": int, "string": (str, int), "array": list}[props[k]["type"]]
                if not isinstance(v, want) or isinstance(v, bool):
                    raise ToolError(f"{k} must be a {props[k]['type']}")
            out = fn(args)
            text = out if isinstance(out, str) else json.dumps(out, indent=1, default=str)
            return _ok(i, {"content": [{"type": "text", "text": text}], "isError": False})
        except Exception as e:  # the assistant can read the reason and correct itself
            return _ok(i, {"content": [{"type": "text", "text": f"{e or type(e).__name__}"}], "isError": True})


def _version() -> str:
    from . import __version__
    return __version__


def _ok(i, result):
    return {"jsonrpc": "2.0", "id": i, "result": result}


def _err(i, code, message):
    return {"jsonrpc": "2.0", "id": i, "error": {"code": code, "message": message}}


def serve(levi, allow_llm: bool = False, stdin=None, stdout=None) -> None:
    server, stdin, stdout = Server(levi, allow_llm), stdin or sys.stdin, stdout or sys.stdout
    for line in stdin:
        if not line.strip():
            continue
        try:
            reply = server.handle(json.loads(line))
        except json.JSONDecodeError:
            reply = _err(None, -32700, "parse error")
        if reply is not None:
            stdout.write(json.dumps(reply, default=str) + "\n")
            stdout.flush()
