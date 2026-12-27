"""levi - momentum-first PE sourcing agent.

  levi doctor                         check backend (Codex login / API keys) and optional data keys
  levi theses                         list built-in theses
  levi signals                        print the signal taxonomy
  levi run <thesis|"free text">       full funnel: discover -> AI probe -> collect -> score -> enrich -> memo
  levi discover <thesis>              LLM+web discovery only
  levi import <file.json> [--thesis]  import researched targets
  levi ingest <list.csv> --source S   attach a ranking (Inc. 5000...) to tracked companies, add the rest as leads
  levi fdd <company> <file|url>       read a franchise disclosure document: real revenue, outlets, closures
  levi collect [--thesis T]           free (zero-token) signal collection
  levi enrich <company>               deep LLM+web research on one company
  levi score [--thesis T]             recompute scores (zero tokens)
  levi top [--thesis T] [--by alpha]  leaderboard
  levi show <company> [--md]          full dossier
  levi explain <company>              why this score, and what to find out next
  levi compare <company> <company>... side by side
  levi similar <company>              lookalikes among tracked companies (--discover N finds new ones, LLM)
  levi addons <company>               bolt-ons for a platform company
  levi fill [company] [--top 20]      look up the missing facts that matter most, scored only if confirmed on the page (LLM)
  levi memo <company>                 screening memo (LLM)
  levi brief <company> [-o FILE]      one printed page to read before a call (--calls 10: a pack for the call list)
  levi outreach <company> [--draft]   sourced reasons to call now, optionally a short email draft (LLM)
  levi export --csv FILE              export leaderboard (--format hubspot|affinity for a CRM import)
  levi watch [--thesis T]             re-collect signals and report movers (run on a schedule)
  levi digest [--days 7] [--slack]    what changed, what to do, whom to leave alone
  levi status <company> <state>       pipeline state: new|watching|contacted|pipeline|passed
  levi note <company> <text>          log a note, call, email or meeting, with an optional follow-up date
  levi known <crm.csv>                load your CRM export so known companies stop showing up as discoveries
  levi filings [company]              find franchise filings, read the ones you save (--inbox DIR), list new franchisors (--new)
  levi owner [company] [--top 20]     already sold? asks known buyers' own pages, then one checked AI search each (--no-ai: free)
  levi calibrate <results.json>       fit pillar weights to a backtest, and test whether they generalise
  levi serve                          the web app, on this computer (--public-url for a team: docs/DEPLOY.md)
  levi user add <email> --role admin  accounts for the web app (also: list, reset, off, on)
  levi register dental TX             multi-location groups from the US health-provider register (free, no AI)
  levi directory --load               download the US company directory, about 700,000 firms (free, once)
  levi directory --plans              add newer head counts from staff plan filings (free, about 460 MB, once a year)
  levi directory hvac --state TX --min-people 30 --max-people 150 [--add "hvac texas"]
  levi markets hvac                   where to hunt: one industry across the states (--state TX: its industries)
  levi sites --thesis "hvac texas"    find the missing websites (free, no AI)
  levi hubspot                        read HubSpot's companies, add the ones in your pipeline (HUBSPOT_TOKEN)
  levi backup <file>                  a safe copy of the database, even while Levi runs (restore puts one back)
  levi mcp                            MCP server, so Claude, Codex or any assistant can use Levi
  levi usage                          LLM calls, cache hits, chars in/out
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from .config import Settings
from .db import STATUSES
from .taste import REASONS
from .intel import KINDS
from .llm import BudgetExceeded, LLMError
from .pipeline import Levi, list_theses
from .report import CRM_FORMATS, dossier_md, leaderboard_rows, table, to_crm_csv, to_csv
from .signals import PILLARS, by_pillar


def _levi(a) -> Levi:
    s = Settings()
    if getattr(a, "backend", None):
        s.backend = a.backend
    if getattr(a, "max_llm_calls", None) is not None:  # 0 means "spend nothing"
        s.max_llm_calls = a.max_llm_calls
    return Levi(s, log=lambda m: print(m, file=sys.stderr))


def _company(levi: Levi, ident: str):
    row = levi.db.company(ident)
    if not row:
        near = [r["name"] for r in levi.db.search(ident, 5)]
        sys.exit(f"unknown company: {ident}" + (f"\ndid you mean: {', '.join(near)}?" if near else ""))
    return row


def _thesis(levi: Levi, a) -> str | None:
    """Let people repeat the words they typed in `levi run`, not the shortened name Levi stored."""
    return levi.thesis(a.thesis)["name"] if a.thesis else None


def _quiet(levi: Levi) -> None:
    if levi.http.quiet_sources():
        print(levi.http.quiet_sources(), file=sys.stderr)


def _write(text: str, out: str | None) -> None:
    if out:
        Path(out).write_text(text)
        print(f"wrote {out}")
    else:
        print(text)


def cmd_doctor(a):
    s = Settings()
    print(f"LEVI_HOME        {s.home}")
    print(f"backend          {s.resolved_backend()}  (LEVI_BACKEND={s.backend})")
    print(f"codex on PATH    {'yes' if shutil.which('codex') else 'no  -> npm i -g @openai/codex && codex login'}")
    print(f"GOOGLE_PLACES    {'set' if s.google_places_key else 'not set (review rating/count signals off)'}")
    print(f"accounts         {_accounts(s)}")
    print(f"SERPAPI          {'set' if s.serpapi_key else 'not set (Google rank + Trends signals off)'}")
    print(f"pdftotext        {'yes' if shutil.which('pdftotext') else 'no (needed only by `levi fdd` for PDFs: install poppler)'}")
    print(f"SLACK_WEBHOOK    {'set' if os.environ.get('SLACK_WEBHOOK_URL') else 'not set (needed only by `levi digest --slack`)'}")
    print(f"LLM call budget  {s.max_llm_calls} per run")


def _accounts(s) -> str:
    from .auth import Auth
    n = len([u for u in Auth(Levi(s).db).users() if not u["disabled"]])
    return f"{n} (the web app asks everyone to sign in)" if n else "none (the web app answers this computer only, without a password)"


def cmd_signals(a):
    for p, sigs in by_pillar().items():
        print(f"\n## {PILLARS[p]}")
        for s in sigs:
            print(f"  [{s.tier:4}] {s.name:<42} w={s.weight:<4} {s.why}")


def cmd_run(a):
    levi = _levi(a)
    levi.run(a.thesis, discover=not a.no_discover, enrich_top=a.enrich_top, memo_top=a.memo_top,
             per_angle=a.per_angle)
    print(table(leaderboard_rows(levi, _thesis(levi, a), limit=a.limit, include_passed=False)))
    print(f"\n{levi.llm.calls} LLM calls this run (budget {levi.s.max_llm_calls}).", file=sys.stderr)
    _quiet(levi)


def cmd_discover(a):
    levi = _levi(a)
    ids = levi.discover(levi.thesis(a.thesis), per_angle=a.per_angle)
    print(f"{len(ids)} new companies")


def cmd_import(a):
    levi = _levi(a)
    n = 0
    for f in a.files:
        n += levi.import_seeds(f, a.thesis)
    for r in levi.db.companies():
        levi.score_company(r["id"])
    print(f"imported {n} companies")


def cmd_collect(a):
    levi = _levi(a)
    rows = levi.db.companies(_thesis(levi, a))
    for r in rows:
        found = levi.collect_free(r["id"])
        print(f"{r['name']:<36} {len(found)} signals", file=sys.stderr)
        levi.score_company(r["id"])
    _quiet(levi)


def cmd_enrich(a):
    levi = _levi(a)
    row = _company(levi, a.company)
    try:
        out = levi.enrich(row["id"])
    except (LLMError, BudgetExceeded) as e:
        sys.exit(str(e))
    levi.score_company(row["id"])
    print(json.dumps(out, indent=2))


def cmd_fill(a):
    from . import fill as F
    levi = _levi(a)
    if a.company:
        cid = _company(levi, a.company)["id"]
        levi.score_company(cid)
        rows = levi.db.leaderboard(cid=cid)
    else:
        rows = levi.db.leaderboard(_thesis(levi, a), limit=a.top, include_passed=False)
    if not rows:
        sys.exit("no companies yet: levi import data/seeds/*.json")
    retry = 0 if a.again else F.RETRY_DAYS
    probe = not a.no_probe and not a.company
    if a.plan:
        todo = F.plan(levi, rows, a.facts, retry)
        calls = [(t["name"], n) for t, n in F.probe_theses(levi, rows)] if probe else []
        for name, n in calls:
            print(f"AI recommendation check for {name}: {n} calls")
        for p in todo:
            print(f"{p['name']:<34} coverage {p['coverage']:.0%}  {', '.join(p['asks'])}")
        need = len(todo) + sum(n for _, n in calls)
        print(f"\nup to {need} LLM calls (budget {levi.s.max_llm_calls}). Nothing spent yet.")
        return
    if levi.llm.backend == "none":
        sys.exit("levi fill needs an LLM: `codex login`, or set OPENAI_API_KEY / ANTHROPIC_API_KEY. See the plan with --plan.")
    r = F.fill(levi, rows, a.facts, probe=probe, retry_days=retry)
    _write(json.dumps(r, indent=2) if a.json else F.to_md(r), a.out)
    _quiet(levi)


def cmd_score(a):
    levi = _levi(a)
    t = _thesis(levi, a)
    for r in levi.db.companies(t):
        levi.score_company(r["id"])
    print(table(leaderboard_rows(levi, t, by=a.by, limit=a.limit, include_passed=False)))


def cmd_top(a):
    levi = _levi(a)
    rows = leaderboard_rows(levi, _thesis(levi, a), by=a.by, limit=a.limit, include_passed=a.include_passed,
                            hide_known=a.hide_known)
    print(json.dumps(rows, indent=2, default=str) if a.json else table(rows))


def cmd_show(a):
    levi = _levi(a)
    d = levi.dossier(_company(levi, a.company)["id"])
    print(dossier_md(d) if a.md else json.dumps(d, indent=2, default=str))


def cmd_memo(a):
    levi = _levi(a)
    cid = _company(levi, a.company)["id"]
    try:
        levi.memo(cid)
    except (LLMError, BudgetExceeded) as e:
        sys.exit(str(e))
    print(dossier_md(levi.dossier(cid)))


def cmd_export(a):
    levi = _levi(a)
    rows = leaderboard_rows(levi, _thesis(levi, a), by=a.by, limit=a.limit, include_passed=a.include_passed,
                            hide_known=a.hide_known)
    Path(a.csv).write_text(to_csv(rows) if a.format == "levi" else to_crm_csv(rows, a.format))
    print(f"wrote {len(rows)} rows -> {a.csv}")


def cmd_watch(a):
    """Re-collect zero-token signals; print movers and new tells. Schedule with cron."""
    levi = _levi(a)
    out = levi.watch(_thesis(levi, a))
    for m in out["movers"][:15]:
        if abs(m["delta"]) >= a.min_delta:
            print(f"{'UP  ' if m['delta'] > 0 else 'DOWN'} {m['delta']:+5.1f}  {m['name']}  (alpha {m['alpha']})")
    for e in out["events"]:
        print(f"{KINDS[e['kind']][0].upper()}  {e['name']}: {e['title']}" + (f"  {e['url']}" if e["url"] else ""))
    print(f"checked {out['collected']} companies", file=sys.stderr)
    _quiet(levi)


def cmd_digest(a):
    from . import digest as D
    levi = _levi(a)
    md = D.to_md(D.build(levi, _thesis(levi, a), a.days))
    _write(md, a.out)
    if a.email:
        from . import mail
        try:
            week = mail.build(levi, {"id": None, "name": "there", "email": a.email}, a.days)
            if week:
                mail.send(a.email, week["subject"], *mail.render(week, "there", levi.s.public_url))
            print("sent" if week else "nothing new, so no email", file=sys.stderr)
        except (ValueError, RuntimeError) as e:
            sys.exit(str(e))
    if a.slack:
        hook = os.environ.get("SLACK_WEBHOOK_URL")
        if not hook:
            sys.exit("set SLACK_WEBHOOK_URL to an incoming webhook first")
        D.post_slack(hook, md)
        print("posted to Slack", file=sys.stderr)


def cmd_explain(a):
    from . import analysis as A
    levi = _levi(a)
    e = A.explain(levi, _company(levi, a.company)["id"])
    print(json.dumps(e, indent=2) if a.json else A.explain_md(e))


def cmd_compare(a):
    from . import analysis as A
    levi = _levi(a)
    print(A.compare_md(A.compare(levi, [_company(levi, c)["id"] for c in a.companies])))


def cmd_similar(a):
    from . import analysis as A
    levi = _levi(a)
    row = _company(levi, a.company)
    if a.discover:
        t = levi._thesis_for(row)
        ids = levi.discover(t, per_angle=a.discover, angles=[
            f"lookalikes: companies that closely resemble {row['name']} ({row['website'] or 'no website'}; {row['category'] or ''}): "
            "same kind of customer, product and business model, different owner"])
        for i in ids:
            levi.score_company(i)
        print(f"{len(ids)} new lookalikes: {', '.join(levi.db.company(i)['name'] for i in ids) or 'none'}\n")
    for x in A.similar(levi, row["id"], a.limit):
        print(f"{x['similarity']:.2f}  {x['name']:<34} alpha {x['alpha'] or 0:>5}  {x['category'] or ''}")


def cmd_addons(a):
    from . import analysis as A
    levi = _levi(a)
    row = _company(levi, a.company)
    found = A.addons(levi, row["id"], a.limit)
    for x in found:
        print(f"{x['fit']:>5}  {x['name']:<34} {x['state'] or '--'}  {x['why']}")
    if not found:
        print(f"no tracked company is in the same trade as {row['name']}. Find some: levi similar \"{row['name']}\" --discover 10")


def cmd_outreach(a):
    from . import outreach as O
    levi = _levi(a)
    cid = _company(levi, a.company)["id"]
    if a.save:
        t = O.fill(levi, cid, a.sender or "")
        try:
            print(f"draft no. {O.save_message(levi, t | {'company': cid})} saved. Edit it in the web app, send it yourself, then: levi sent <no.>", file=sys.stderr)
        except ValueError as e:
            sys.exit(str(e))
        print(f"Subject: {t['subject']}\n\n{t['body']}")
        return
    d = None
    if a.draft:
        try:
            d = O.draft(levi, cid, a.sender or "", a.angle or "")
        except (ValueError, LLMError, BudgetExceeded) as e:
            sys.exit(str(e))
    _write(O.to_md(O.hooks(levi, cid), d), a.out)


def cmd_note(a):
    from .web import parse_day
    levi = _levi(a)
    try:
        due = parse_day(a.follow_up) if a.follow_up else None
    except ValueError as e:
        sys.exit(str(e))
    levi.db.add_touch(_company(levi, a.company)["id"], a.kind, a.text, due)
    print("ok")


def cmd_ingest(a):
    from . import lists
    levi = _levi(a)
    try:
        r = lists.ingest(levi, a.file, a.source, a.url, _thesis(levi, a), a.growth_years, a.verified, a.only_known)
    except (ValueError, OSError) as e:
        sys.exit(str(e))
    print(f"{r['rows']} rows: {r['matched']} matched tracked companies, {r['added']} added as leads")
    print("columns used: " + ", ".join(f"{k} = '{v}'" for k, v in r["columns"].items()))
    if "growth" in r["columns"]:
        print(f"growth read as {r['growth_years']}-year growth" + (" and converted to a yearly rate" if r["growth_years"] > 1 else ""))


def cmd_known(a):
    from . import lists
    levi = _levi(a)
    try:
        r = lists.import_known(levi, a.file, a.source)
    except (ValueError, OSError) as e:
        sys.exit(str(e))
    print(f"{r['rows']} known companies loaded; {len(r['already_tracked'])} of them were already tracked by Levi")
    if r["already_tracked"]:
        print("  " + ", ".join(r["already_tracked"][:20]))


def cmd_fdd(a):
    from . import fdd
    levi = _levi(a)
    row = _company(levi, a.company)
    is_url = a.document.startswith(("http://", "https://"))
    try:
        doc = fdd.parse(fdd.fetch(levi.http, a.document) if is_url else fdd.read_document(a.document))
    except (ValueError, OSError) as e:
        sys.exit(str(e))
    fdd.apply(levi, row["id"], doc, a.document if is_url else Path(a.document).name, a.auv)
    print(dossier_md({"company": dict(row), "fdd": doc}))


def cmd_filings(a):
    from . import filings as F
    levi = _levi(a)
    if a.inbox:
        try:
            print(F.inbox_md(F.read_inbox(levi, a.inbox)))
        except ValueError as e:
            sys.exit(str(e))
        return
    if a.new:
        if not F.registry(levi):
            sys.exit("Wisconsin's list of registrations did not answer. Try again later.")
        names = F.newly_listed(levi)
        print("\n".join(names) if names else "nothing new in the last 30 days. Levi compares with the first time it read the list, so run this weekly.")
        return
    if a.company:
        cid = _company(levi, a.company)["id"]
        levi.score_company(cid)
        rows = levi.db.leaderboard(cid=cid)
    else:
        rows = F.franchisors(levi, _thesis(levi, a))[:a.top]
    if not rows:
        sys.exit("no franchisors tracked yet")
    print(F.to_md(F.run(levi, rows, ai=not a.no_ai and levi.llm.backend != "none", again=a.again)))


def cmd_owner(a):
    from . import owner as OW
    levi = _levi(a)
    if a.company:
        cid = _company(levi, a.company)["id"]
        if a.not_sold:
            try:
                OW.dismiss(levi, cid, a.not_sold)
            except ValueError as e:
                sys.exit(str(e))
            print("ok: Levi will not raise those pages for this company again")
            return
        rows = [{"id": cid}]
    elif a.not_sold:
        sys.exit("--not-sold needs a company")
    else:
        rows = levi.db.leaderboard(_thesis(levi, a), limit=a.top, include_passed=False)
    if not rows:
        sys.exit("no scored companies yet: run `levi score`")
    r = OW.run(levi, rows, ai=not a.no_ai and levi.llm.backend != "none", again=a.again)
    print(json.dumps(r, indent=2, default=str) if a.json else OW.to_md(r))


def cmd_calibrate(a):
    from . import analysis as A
    try:
        r = A.calibrate(json.loads(Path(a.results).read_text()))
    except (OSError, KeyError, json.JSONDecodeError) as e:
        sys.exit(f"could not read backtest results: {e}")
    if "auc_default" in r:
        print(f"{r['n_acquired']} bought companies, {r['n_control']} controls")
        print(f"AUC with default weights {r['auc_default']}; with fitted weights, on companies not used to fit them, {r['auc_held_out']}")
    if not r["ok"]:
        print(f"no change recommended: {r['reason']}")
        return
    print("\nFitted weights beat the defaults out of sample. Paste into your thesis file:\n\n[pillar_weights]")
    print("\n".join(f"{k} = {v}" for k, v in r["weights"].items()))
    if r["not_fitted"]:
        print(f"# left at default, too little evidence: {', '.join(r['not_fitted'])}")


def cmd_serve(a):
    import signal
    import threading

    from .web import make_server
    levi = _levi(a)
    try:
        srv = make_server(levi, a.port, a.host, a.public_url)
    except ValueError as e:
        sys.exit(str(e))
    except OSError as e:
        sys.exit(f"could not open port {a.port}: {e.strerror}. Try --port {a.port + 1}")
    if not srv.api.jobs.start():
        print("another Levi is already doing the background work on this folder, so this one only shows pages", file=sys.stderr)

    def end(*_):  # serve_forever must be stopped from another thread
        threading.Thread(target=srv.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGINT, end)
    print(f"Levi is at {a.public_url or f'http://127.0.0.1:{srv.server_port}  (this computer only; Ctrl+C to stop)'}", flush=True)
    if a.public_url and not srv.api.auth.any_users():
        print("Nobody has an account yet. Run: levi user add you@example.com --role admin", flush=True)
    srv.serve_forever()
    srv.server_close()
    srv.api.jobs.close()  # lets the running job save where it was


def cmd_user(a):
    from .auth import Auth, AuthError
    db = _levi(a).db
    auth, me = Auth(db), {"id": None, "name": "command line"}
    if a.action == "list":
        for u in auth.users():
            print(f"{u['email']:<36} {u['role']:<8} {'turned off' if u['disabled'] else ''}")
        return
    if not a.email:
        sys.exit("which email?")
    try:
        if a.action == "add":
            pw = auth.add_user(a.email, a.name or a.email.split("@")[0], a.role)
        else:
            u = db.one("SELECT id FROM users WHERE email=?", a.email.strip().lower())
            if not u:
                sys.exit(f"nobody has an account for {a.email}")
            if a.action == "reset":
                pw = auth.reset_password(u["id"])
            else:
                auth.update_user(u["id"], disabled=a.action == "off")
                pw = None
    except AuthError as e:
        sys.exit(str(e))
    db.log_action(me, f"account: {a.action}", a.email)
    print(f"password: {pw}\nIt is shown once. They choose their own at the first sign-in." if pw else "ok")


def cmd_register(a):
    from . import register
    try:
        print(register.to_text(register.add(_levi(a), a.sector, a.state, a.least, a.top, a.thesis)))
    except (ValueError, RuntimeError) as e:
        sys.exit(str(e))


def cmd_directory(a):
    from . import directory as DR
    from . import plans
    levi = _levi(a)
    try:
        if a.load is not None:
            print(f"{DR.load(levi, a.load or None)['firms']:,} companies are ready to search.")
            known = DR.match(levi)
            plans.attach(levi)
            print(f"{len(known)} you already track got their payroll record." if known else "None of the companies you track is in it under the same name and state.")
            return
        if a.plans:
            print(plans.to_text(plans.load(levi), plans.attach(levi)))
            return
        codes = []
        if a.industry:
            found = DR.industries(a.industry)
            if not found:
                sys.exit("No industry of that name. Try another word, or a NAICS code.")
            codes = [found[0]["code"]]
            print(f"Industry: {found[0]['title']} ({codes[0]})" + (". Others: " + "; ".join(f"{i['title']} ({i['code']})" for i in found[1:6]) if found[1:] else ""))
        f = DR.clean({"naics": "|".join(codes), "state": a.state, "name": a.name, "city": a.city, "min_jobs": a.min_people, "max_jobs": a.max_people,
                      "min_revenue": a.min_revenue, "max_revenue": a.max_revenue, "franchise": "none" if a.no_franchise else None})
        r = DR.search(levi.s.home, f, a.sort, 1, a.top)
        plans.add_to(levi.s.home, r["rows"])
        print(DR.to_text(r, DR.sizes(levi.s.home, f)))
        if a.add:
            got = DR.add(levi, [x["id"] for x in r["rows"]], a.add)
            print(f"{len(got['added'])} added to '{a.add}', {len(got['tracked'])} already tracked.")
    except (ValueError, RuntimeError, OSError) as e:
        sys.exit(str(e))


def cmd_markets(a):
    from . import directory as DR
    from . import markets
    levi = _levi(a)
    if bool(a.industry) == bool(a.state):
        sys.exit("Give an industry to compare the states, or --state TX to compare its industries.")
    codes = DR.industries(a.industry) if a.industry else []
    if a.industry and not codes:
        sys.exit("No industry of that name. Try another word, or a NAICS code.")
    q = {"naics": codes[0]["code"] if codes else None, "state": a.state, "min_jobs": a.min_people, "max_jobs": a.max_people, "min_revenue": a.min_revenue, "max_revenue": a.max_revenue}
    try:
        r = markets.compare(levi.s.home, "state" if codes else "industry", q, a.sort, a.reverse, wait=True, log=levi.log)
        if a.csv:
            Path(a.csv).write_text(markets.to_csv(r), newline="")
            print(f"wrote {len(r['rows'])} markets -> {a.csv}")
            return
        if codes:
            print(f"Industry: {codes[0]['title']} ({codes[0]['code']})" + (". Others: " + "; ".join(f"{i['title']} ({i['code']})" for i in codes[1:6]) if codes[1:] else ""))
        print(markets.to_text(r, a.limit))
    except (ValueError, RuntimeError, OSError) as e:
        sys.exit(str(e))


def cmd_sites(a):
    from . import sites
    levi = _levi(a)
    print(sites.to_text(sites.run(levi, [levi.db.company(r["id"]) for r in levi.db.leaderboard(a.thesis, limit=a.top, include_passed=False)], a.search)))


def cmd_read(a):
    from . import reader
    levi = _levi(a)
    rows = [levi.db.company(_company(levi, a.company)["id"])] if a.company else \
        [levi.db.company(r["id"]) for r in levi.db.leaderboard(_thesis(levi, a), limit=a.top, include_passed=False)]
    print(reader.to_text(reader.run(levi, rows, a.search)))


def cmd_calls(a):
    from . import reader
    levi = _levi(a)
    hits = reader.call_list(levi, _thesis(levi, a))
    if a.csv:
        Path(a.csv).write_text(reader.calls_csv(hits), newline="")
        print(f"wrote {len(hits)} companies -> {a.csv}")
        return
    print(reader.calls_text(hits[:a.limit]))


def cmd_called(a):
    from . import results
    levi = _levi(a)
    c = _company(levi, a.company)
    try:
        if a.undo:
            print(f"{c['name']}: took back \"{results.undo(levi, c['id']).lower()}\"")
            return
        outcome, more = results.understand(" ".join(a.outcome))
        note = ". ".join(x for x in (" ".join(a.outcome) if more else "", a.note or "") if x)
        print(f"{c['name']}: {results.record(levi, c['id'], outcome, note).lower()}. Its status is still {c['status']}.")
    except ValueError as e:
        sys.exit(str(e))


def cmd_results(a):
    from . import results
    levi = _levi(a)
    if a.file:
        try:
            print(results.import_text(results.read_file(levi, a.file)))
        except (ValueError, OSError) as e:
            sys.exit(str(e))
        return
    print(results.to_text(results.report(levi, _thesis(levi, a))))


def cmd_brief(a):
    from . import brief
    if bool(a.company) == (a.calls is not None):
        sys.exit("name one company, or use --calls 10 for the first ten on the call list")
    levi = _levi(a)
    if a.company:
        c = _company(levi, a.company)
        text, n, out = brief.one(levi, c["id"]), 1, a.out or f"{c['slug']}-brief.html"
    else:
        try:
            (text, n), out = brief.pack(levi, a.calls, _thesis(levi, a)), a.out or "call-pack.html"
        except ValueError as e:
            sys.exit(str(e))
    Path(out).write_text(text, encoding="utf-8")
    print(f"wrote {out}: {n} {'company' if n == 1 else 'companies'}. Open it in a browser and print it, or save it as PDF there")


def cmd_hunt(a):
    from . import hunt, reader
    levi = _levi(a)
    p = {k: getattr(a, k) for k in ("industry", "state", "city", "only", "min_revenue", "max_revenue", "min_people", "max_people", "top", "thesis", "franchisees")}
    try:
        if a.plan:
            r = hunt.choose(levi, p)
            print(f"{r['industry']}: {r['match']:,} companies match, {r['other_trade']} left out by name, {len(r['rows'])} would be added as '{r['thesis']}'. Nothing was saved.")
            return
        r = hunt.run(levi, p)
    except (ValueError, RuntimeError, OSError) as e:
        sys.exit(str(e))
    print(hunt.to_text(r, a.limit))
    if a.csv:
        Path(a.csv).write_text(reader.calls_csv(r["calls"]), newline="")
        print(f"wrote {len(r['calls'])} companies -> {a.csv}")


def cmd_near(a):
    from . import directory as DR
    from . import geo
    levi = _levi(a)
    codes = [i["code"] for i in DR.industries(a.industry)[:1]] if a.industry else None
    if a.industry and not codes:
        sys.exit("No industry of that name. Try another word, or a NAICS code.")
    try:
        print(geo.to_text(geo.near(levi, _company(levi, a.company)["id"], a.miles, codes, a.bigger, a.limit)))
    except ValueError as e:
        sys.exit(str(e))


def cmd_own(a):
    levi = _levi(a)
    levi.db.write("UPDATE companies SET owned=? WHERE id=?", int(not a.off), _company(levi, a.company)["id"])
    print("ok")


def cmd_taste(a):
    from . import taste
    levi = _levi(a)
    if a.turn:
        levi.db.set_pref("taste", a.turn == "on")
    print(taste.to_text(taste.summary(levi)))


def cmd_sent(a):
    from . import outreach as O
    levi = _levi(a)
    try:
        if a.message is None:
            print(O.board_text(O.board(levi)))
        elif a.answer:
            O.answered(levi, a.message, a.answer, a.note or "")
            print("ok")
        else:
            O.sent(levi, a.message, a.follow_days)
            print("ok")
    except ValueError as e:
        sys.exit(str(e))


def cmd_crm(a):
    from . import crm
    try:
        print(crm.sync(_levi(a), a.system))
    except (ValueError, RuntimeError) as e:
        sys.exit(str(e))


def cmd_hubspot(a):
    from . import hubspot
    try:
        print(hubspot.sync(_levi(a)))
    except (ValueError, RuntimeError) as e:
        sys.exit(str(e))


def cmd_backup(a):
    print(f"saved {_levi(a).db.backup(Path(a.file))}")


def cmd_restore(a):
    from .jobs import restore
    try:
        kept = restore(Settings().home, Path(a.file))
    except ValueError as e:
        sys.exit(str(e))
    print("restored" + (f". What was there before is kept in {kept}" if kept else ""))


def cmd_mcp(a):
    from .mcp import serve
    serve(_levi(a), a.allow_llm)


def cmd_status(a):
    levi = _levi(a)
    levi.db.set_status(_company(levi, a.company)["id"], a.state, a.why or [], a.note or "")
    print("ok")


def cmd_usage(a):
    levi = _levi(a)
    for r in levi.db.usage_summary():
        print(r)


def cmd_backtest(a):
    from . import backtest as B
    from .pipeline import load_thesis
    try:
        deals = B.load_deals(a.deals)
    except ValueError as e:
        sys.exit(str(e))
    thesis = load_thesis(a.thesis) if a.thesis else {}
    levi = _levi(a)
    pit = B.PointInTime(levi.http, levi.s.serpapi_key, max_review_pages=a.max_review_pages, offline=a.offline,
                        max_serpapi_calls=a.max_serpapi_calls, skip_trends=a.skip_trends)
    results = B.run(deals, pit, lookback=a.lookback_months, pillar_weights=thesis.get("pillar_weights"),
                    allow_ai_signals=a.allow_ai_signals, log=lambda m: print(m, file=sys.stderr))
    summary = B.summarise(results)
    md, js = B.save(results, summary, a.out, lookback=a.lookback_months, thesis=a.thesis)
    print(B.verdict(summary))
    if summary["auc_score"] is not None:
        print(f"AUC {summary['auc_score']}  ·  {summary['acquired_flagged']} of {summary['n_acquired']} bought companies scored above 3 in 4 controls")
    if pit.key and not a.offline:
        print(f"SerpAPI searches used: {pit.serpapi_calls} (cap {a.max_serpapi_calls})")
    for w in summary["warnings"]:
        print("caveat:", w)
    print(f"report: {md}\nresults: {js}")


def cmd_backtest_template(a):
    from . import backtest as B
    B.write_template(a.path)
    print(f"wrote {a.path}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="levi", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--backend", choices=["auto", "codex", "openai", "anthropic"])
    p.add_argument("--max-llm-calls", type=int)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, *args):
        sp = sub.add_parser(name)
        sp.set_defaults(fn=fn)
        for spec in args:
            flags, kw = spec
            sp.add_argument(*flags, **kw)
        return sp

    T = ([" --thesis".strip()], {"default": None})
    BY = (["--by"], {"default": "alpha", "choices": ["alpha", "score"]})
    LIM = (["--limit"], {"type": int, "default": 25})
    PASSED = (["--include-passed"], {"action": "store_true", "help": "also list companies you passed on"})
    KNOWN = (["--hide-known"], {"action": "store_true", "help": "leave out companies already in your CRM (see `levi known`)"})
    CO = (["company"], {})
    OUT = (["--out"], {"default": None, "help": "write to a file"})
    add("digest", cmd_digest, T, (["--days"], {"type": int, "default": 7}), OUT,
        (["--email"], {"metavar": "ADDRESS", "help": "also send it to this address (needs SMTP_HOST and SMTP_FROM)"}),
        (["--slack"], {"action": "store_true", "help": "also post to SLACK_WEBHOOK_URL"}))
    add("explain", cmd_explain, CO, (["--json"], {"action": "store_true"}))
    add("compare", cmd_compare, (["companies"], {"nargs": "+"}))
    add("similar", cmd_similar, CO, LIM, (["--discover"], {"type": int, "default": 0, "help": "also search the web for N new ones (one LLM call)"}))
    add("addons", cmd_addons, CO, LIM)
    add("outreach", cmd_outreach, CO, OUT, (["--draft"], {"action": "store_true", "help": "one AI call"}),
        (["--save"], {"action": "store_true", "help": "save a draft from your firm's template, no AI"}), (["--sender"], {}), (["--angle"], {}))
    add("note", cmd_note, CO, (["text"], {}), (["--kind"], {"default": "note", "choices": ["note", "call", "email", "meeting"]}),
        (["--follow-up"], {"help": "YYYY-MM-DD"}))
    add("ingest", cmd_ingest, (["file"], {}), (["--source"], {"required": True, "help": 'e.g. "Inc. 5000 2026"'}),
        (["--url"], {"help": "where the list was published"}), T,
        (["--growth-years"], {"type": int, "help": "years the growth column covers (default: 3 for Inc. 5000 and Fast 500, else 1)"}),
        (["--verified"], {"action": "store_true", "help": "the list checks revenue, so treat it as reported"}),
        (["--only-known"], {"action": "store_true", "help": "do not add new companies"}))
    add("known", cmd_known, (["file"], {}), (["--source"], {"default": "CRM"}))
    add("fdd", cmd_fdd, CO, (["document"], {"help": "PDF, .txt or URL"}),
        (["--auv"], {"type": float, "help": "average unit revenue you read in Item 19"}))
    add("filings", cmd_filings, (["company"], {"nargs": "?"}), T, (["--top"], {"type": int, "default": 20}),
        (["--inbox"], {"metavar": "DIR", "help": "read the filings you saved in this folder"}),
        (["--new"], {"action": "store_true", "help": "franchisors that newly appeared on Wisconsin's list"}),
        (["--no-ai"], {"action": "store_true", "help": "free steps only (otherwise at most one LLM call per company)"}),
        (["--again"], {"action": "store_true", "help": "also retry companies searched in the last 30 days"}))
    add("owner", cmd_owner, (["company"], {"nargs": "?"}), T, (["--top"], {"type": int, "default": 20}),
        (["--no-ai"], {"action": "store_true", "help": "free steps only (otherwise at most one LLM call per company)"}),
        (["--again"], {"action": "store_true", "help": "also repeat AI searches from the last 60 days"}),
        (["--not-sold"], {"metavar": "REASON", "help": "you checked: the flagged sale is not this company"}),
        (["--json"], {"action": "store_true"}))
    add("calibrate", cmd_calibrate, (["results"], {"help": "backtest_results.json"}))
    add("serve", cmd_serve, (["--port"], {"type": int, "default": 8765}), (["--host"], {"default": "127.0.0.1"}),
        (["--public-url"], {"default": os.environ.get("LEVI_PUBLIC_URL") or None, "help": "https address your team uses; turns on accounts (docs/DEPLOY.md)"}))
    add("user", cmd_user, (["action"], {"choices": ["add", "list", "reset", "off", "on"]}), (["email"], {"nargs": "?"}),
        (["--name"], {}), (["--role"], {"default": "analyst", "choices": ["viewer", "analyst", "admin"]}))
    add("backup", cmd_backup, (["file"], {}))
    add("register", cmd_register, (["sector"], {}), (["state"], {}), (["--least"], {"type": int, "default": 2}),
        (["--top"], {"type": int, "default": 200}), (["--thesis"], {}))
    add("directory", cmd_directory, (["industry"], {"nargs": "?"}), (["--load"], {"nargs": "?", "const": "", "metavar": "FILE"}), (["--plans"], {"action": "store_true"}), (["--state"], {}),
        (["--city"], {}), (["--name"], {}), (["--min-people"], {"type": int}), (["--max-people"], {"type": int}), (["--min-revenue"], {"type": float}),
        (["--max-revenue"], {"type": float}), (["--no-franchise"], {"action": "store_true"}), (["--sort"], {"choices": ["revenue", "jobs", "payroll", "name"], "default": "revenue"}),
        (["--top"], {"type": int, "default": 25}), (["--add"], {"metavar": "THESIS"}))
    add("markets", cmd_markets, (["industry"], {"nargs": "?"}), (["--state"], {}), (["--min-revenue"], {"type": float}), (["--max-revenue"], {"type": float}), (["--min-people"], {"type": int}),
        (["--max-people"], {"type": int}), (["--sort"], {"choices": ["companies", "newer", "size", "top10", "growth", "name"], "default": "companies"}), (["--reverse"], {"action": "store_true"}),
        (["--limit"], {"type": int, "default": 25}), (["--csv"], {"metavar": "FILE", "help": "write all of them to a spreadsheet file"}))
    SEARCH = (["--search"], {"action": "store_true", "help": "also spend one SerpAPI search on each company no guess found"})
    add("sites", cmd_sites, (["--thesis"], {}), (["--top"], {"type": int, "default": 200}), SEARCH)
    add("read", cmd_read, (["company"], {"nargs": "?"}), T, (["--top"], {"type": int, "default": 200}), SEARCH)
    add("calls", cmd_calls, T, LIM, (["--csv"], {"metavar": "FILE", "help": "write the whole list to a spreadsheet file"}))
    add("called", cmd_called, CO, (["outcome"], {"nargs": "*", "help": "good target, not interested, already sold, wrong trade, closed, no answer or wrong number"}),
        (["--note"], {}), (["--undo"], {"action": "store_true", "help": "take back the newest result, if it was a mistake"}))
    add("results", cmd_results, T, (["--import"], {"dest": "file", "metavar": "FILE", "help": "read the results you typed into the file of `levi calls --csv`"}))
    add("brief", cmd_brief, (["company"], {"nargs": "?"}), T, (["--calls"], {"type": int, "metavar": "N", "help": "a pack for the first N on the call list"}), (["-o", "--out"], {"metavar": "FILE"}))
    add("hunt", cmd_hunt, (["industry"], {}), (["--state"], {"required": True}), (["--city"], {}), (["--min-revenue"], {"type": float}), (["--max-revenue"], {"type": float}),
        (["--min-people"], {"type": int}), (["--max-people"], {"type": int}), (["--top"], {"type": int, "default": 200, "help": "at most 500"}), (["--thesis"], {}),
        (["--only"], {"choices": ["hvac", "plumbing"], "help": "these share one industry code; leave out names that show the other"}),
        (["--franchisees"], {"action": "store_true", "help": "keep franchisees"}), (["--plan"], {"action": "store_true", "help": "only count, save nothing"}),
        (["--csv"], {"metavar": "FILE"}), LIM)
    add("near", cmd_near, CO, (["--miles"], {"type": float, "default": 50}), (["--industry"], {}), (["--bigger"], {"action": "store_true", "help": "larger ones too"}), LIM)
    add("own", cmd_own, CO, (["--off"], {"action": "store_true"}))
    add("taste", cmd_taste, (["turn"], {"nargs": "?", "choices": ["on", "off"]}))
    add("sent", cmd_sent, (["message"], {"nargs": "?", "type": int, "help": "the draft's number; without one, list everything"}), (["--follow-days"], {"type": int, "default": 7}),
        (["--answer"], {"choices": ["interested", "later", "no", "stop"]}), (["--note"], {}))
    add("crm", cmd_crm, (["system"], {"choices": ["salesforce", "affinity", "dealcloud", "hubspot"]}))
    add("hubspot", cmd_hubspot)
    add("restore", cmd_restore, (["file"], {}))
    add("mcp", cmd_mcp, (["--allow-llm"], {"action": "store_true", "help": "expose tools that spend your LLM budget"}))
    add("doctor", cmd_doctor)
    add("theses", lambda a: print("\n".join(list_theses())))
    add("signals", cmd_signals)
    add("run", cmd_run, (["thesis"], {}), (["--no-discover"], {"action": "store_true"}),
        (["--enrich-top"], {"type": int, "default": 10}), (["--memo-top"], {"type": int, "default": 3}),
        (["--per-angle"], {"type": int, "default": 8}), LIM)
    add("discover", cmd_discover, (["thesis"], {}), (["--per-angle"], {"type": int, "default": 8}))
    add("import", cmd_import, (["files"], {"nargs": "+"}), T)
    add("collect", cmd_collect, T)
    add("enrich", cmd_enrich, (["company"], {}))
    add("fill", cmd_fill, (["company"], {"nargs": "?"}), T, OUT, (["--top"], {"type": int, "default": 20}),
        (["--facts"], {"type": int, "default": 6, "help": "questions per company"}),
        (["--plan"], {"action": "store_true", "help": "show the questions and the calls needed, spend nothing"}),
        (["--no-probe"], {"action": "store_true", "help": "skip the AI recommendation check"}),
        (["--again"], {"action": "store_true", "help": "also repeat questions that found nothing in the last 60 days"}),
        (["--json"], {"action": "store_true"}))
    add("score", cmd_score, T, BY, LIM)
    add("top", cmd_top, T, BY, LIM, (["--json"], {"action": "store_true"}), PASSED, KNOWN)
    add("show", cmd_show, (["company"], {}), (["--md"], {"action": "store_true"}))
    add("memo", cmd_memo, (["company"], {}))
    add("export", cmd_export, (["--csv"], {"required": True}), T, BY, PASSED, KNOWN, (["--limit"], {"type": int, "default": 10_000}),
        (["--format"], {"default": "levi", "choices": ["levi", *CRM_FORMATS]}))
    add("watch", cmd_watch, T, (["--min-delta"], {"type": float, "default": 2.0}))
    add("status", cmd_status, (["company"], {}),
        (["state"], {"choices": STATUSES}), (["--why"], {"action": "append", "choices": list(REASONS), "help": "teaches Levi what you like; may be repeated"}), (["--note"], {}))
    add("usage", cmd_usage)
    add("backtest", cmd_backtest, (["deals"], {"help": "CSV or JSON deal set (see backtest-template)"}),
        (["--thesis"], {"default": None}), (["--lookback-months"], {"type": int, "default": 18}),
        (["--out"], {"default": "backtest_out"}), (["--max-review-pages"], {"type": int, "default": 15}),
        (["--offline"], {"action": "store_true", "help": "use only hand-entered sig_ columns, no network"}),
        (["--allow-ai-signals"], {"action": "store_true"}),
        (["--max-serpapi-calls"], {"type": int, "default": 100, "help": "hard cap on paid SerpAPI searches"}),
        (["--skip-trends"], {"action": "store_true", "help": "skip Google Trends (saves one search per company)"}))
    add("backtest-template", cmd_backtest_template, (["path"], {}))
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
