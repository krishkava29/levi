# Levi: momentum-first deal sourcing for private equity

Levi finds private, founder-owned businesses by their **characteristics** (customer love, social heat,
Google and ChatGPT visibility, operating velocity, deal-ability), so a fund can reach them *before* they
show up on an EBITDA screen or in a banker's process.

- **Runs on your Codex subscription.** Levi drives the `codex` CLI you're already logged into. There is no separate API bill. OpenAI and Anthropic API keys also work.
- **Token-frugal by design.** Zero-token collectors run first. LLM calls are structured JSON only, cached, and capped per run.
- **Honest financials.** Revenue is triangulated from several methods, each with a range, a confidence and sources. Benchmark P&Ls are labelled as estimates.

## Quick start

```bash
npm i -g @openai/codex && codex login        # use your ChatGPT/Codex plan
pip install -e .                             # stdlib only, no dependencies
levi doctor                                  # checks backend and optional keys
levi import data/seeds/*.json                # 46 researched targets to start from
levi top                                     # leaderboard by Levi Alpha
levi show "Branch Basics" --md               # full dossier
levi run multi-site-services                 # discover -> AI probe -> collect -> score -> enrich -> memo
levi run "independent veterinary clinics in Texas" --max-llm-calls 25
levi backtest data/backtest/verified/multi_site_home_trades.csv   # would Levi have flagged past PE deals early?
levi serve                                   # the web app, on this computer
```

Or just open `codex` in this repo and ask, for example "find me founder-owned HVAC companies in Florida
that are blowing up on Google reviews". `AGENTS.md` teaches Codex to use Levi as its toolset.

Optional keys that unlock more signals: `GOOGLE_PLACES_API_KEY` (ratings and review velocity across
locations) and `SERPAPI_API_KEY` (Google rank, map pack, Google Trends). `SLACK_WEBHOOK_URL` lets
`levi digest --slack` post to a channel.

## Working a deal list

| You want to | Command |
|---|---|
| Do all of this in a browser, alone or as a team | `levi serve`, see below |
| Know why a company scores as it does, and which missing fact matters most | `levi explain "Branch Basics"` |
| Look up the missing facts that matter most | `levi fill --plan` to see the questions, then `levi fill --top 20` (about one LLM call per company) |
| Search about 700,000 US companies by industry, state and size, free and without AI | `levi directory --load` once, then `levi directory hvac --state TX --min-people 30`, add `--add "hvac texas"` to track them |
| See which state or industry to hunt in | `levi markets hvac --min-revenue 5000000 --max-revenue 20000000`, or `levi markets --state TX`. The first use after loading takes about a minute |
| Print one page to read before a call | `levi brief "Bright Air"`, or `levi brief --calls 10 -o pack.html` for the first ten on your call list. Open it in a browser and print it or save it as PDF |
| Record how calls went and see whether the call list was right | `levi called "Bright Air" not interested`, or fill in the file from `levi calls --csv calls.csv` and run `levi results --import calls.csv`; then `levi results` |
| Find missing websites, free | `levi sites --thesis "hvac texas"` |
| Do the whole search in one step: right-sized companies, their websites, past sales, who to call. Free, without AI | `levi hunt hvac --state TX --min-revenue 5e6 --max-revenue 20e6` (add `--plan` to only count, `--csv calls.csv` for a spreadsheet) |
| Read companies' own websites and get a ranked call list, free and without AI | `levi read --thesis "hvac texas"`, then `levi calls` |
| Find smaller companies near one you own | `levi own "Anchor Heating & Air"`, then `levi near "Anchor Heating & Air" --miles 100` |
| Tell Levi why you passed, and see what it learned | `levi status "Ziggi's Coffee" passed --why too_big`, then `levi taste` |
| Draft from your own template, and track what was sent and answered | `levi outreach "Branch Basics" --save`, then `levi sent` |
| Get the week by email | `levi digest --email you@yourfund.com` (needs `SMTP_HOST` and `SMTP_FROM`), or turn it on in Settings |
| Find health-care groups with several locations, free and without AI | `levi register dental TX --least 4` |
| Keep your CRM in step | `levi crm salesforce`, `affinity`, `dealcloud` or `hubspot` ([set-up](docs/DEPLOY.md#your-crm)) |
| Put companies side by side | `levi compare "Summer Moon Coffee" "Ziggi's Coffee"` |
| Find lookalikes, already tracked or new | `levi similar "Branch Basics"`, add `--discover 10` to search the web (one LLM call) |
| Find bolt-ons for a platform | `levi addons "Anchor Heating & Air"` |
| See which companies were already sold | `levi owner --top 20 --no-ai` (free), or without `--no-ai` for one AI search each |
| Find franchise filings, and sort the ones you save onto the right companies | `levi filings`, then `levi filings --inbox ~/Downloads` |
| Replace a franchisor's estimates with filed numbers | `levi fdd "Perspire Sauna Studio" filing.pdf` |
| Attach a published ranking | `levi ingest list.csv --source "Inc. 5000 2026"` |
| Stop rediscovering companies already in your CRM | `levi known crm.csv` |
| Get sourced reasons to call, or a draft email | `levi outreach "Branch Basics"`, add `--draft` (one LLM call) |
| Log a call and a follow-up date | `levi note "Branch Basics" "Spoke to the founder" --kind call --follow-up 2027-01-15` |
| Load the shortlist into a CRM | `levi export --csv out.csv --format hubspot` (or `affinity`) |
| Fit pillar weights to a backtest | `levi calibrate backtest_results.json` |

**Filling the gaps.** `levi fill` asks only for the missing facts that would move each score most, starting with the
companies where they matter most. The model must give a page and a word-for-word quote. Levi then opens the page itself,
and scores the fact only if the quote is there, contains the number and is recent enough. Anything else is listed under
"not scored" with the reason and link, for you to check. This proves the page says it, not that the page is right.

**The company directory.** `levi directory --load`, or the Directory page in the browser, downloads the US government's public
list of pandemic payroll loans over $150,000 (about 450 MB, once) and turns it into about 690,000 searchable companies with
their industry, place, headcount and payroll. What to know before you rely on it:

- It is from 2020-21. Some companies have since closed or been sold, and firms without a loan over $150,000 are missing until you load the staff plan filings below.
- **223,000 more companies**: the same filings add firms of 10 to 500 people that are not in the loan file, as of 2024 or 2025. Some may be in it under another name. They are marked `*`, and their revenue
  is a rougher guess from the number of people in the plan.
- **Newer head counts**: `levi directory --plans`, or "Add newer head counts" on that page, adds the yearly staff plan filings (Form 5500) from the
  [Department of Labor](https://www.dol.gov/agencies/ebsa/about-ebsa/our-activities/public-disclosure/foia/form-5500-datasets): about 460 MB to
  download, 260 MB on disk, no AI. In twelve test searches it gave about a third of the companies a count from 2024 or 2025. It counts plan members,
  not always everybody, so the revenue range gets wider towards the new size instead of jumping to it.
- The filing also gives the company's **phone number**. A company whose website Levi could not find or read is then still on the call list, after the
  others. Where both were known, the number was the same as on the company's website for 196 of 271. Nothing on its own site was checked, so look it up first.
- **A plan that stopped** marks a company "Look first" and moves it down the call list. In those searches this was so for 19 of 23 companies known
  to be sold, and for 100 of 574 others. Of eight newly marked ones looked up by hand, five had been sold. It is a hint, never proof: plans also end when a company closes or changes its plan.
- Revenue is estimated from payroll and what Census says that industry takes in per payroll dollar. Against 197 listed
  companies with $5M to $100M in revenue, the true figure was inside Levi's range for 70%. The width of the range was set on
  these same companies, so expect somewhat worse on private firms (`tools/check_revenue.py` repeats the check).
- The industry is what the borrower wrote on the form, and a few headcounts are typing errors. Levi marks the obvious ones.
- It holds no contacts. Sole proprietors, and the owners' race, sex and veteran status that the file includes, are never stored.

`levi sites` then looks for missing websites in open map data and by trying addresses the name suggests. It accepts one only if the site
names the company and its place, or names the company while the map lists it at the same ZIP code. In our test it found 174 of 420, and 107 without the
map data. The map part needs DuckDB, which Docker has: elsewhere run `pip install "levi[maps]"`. It fetches up to a few hundred MB per state, only where
at least five websites are missing, and keeps them 90 days. For the rest, ask your own assistant (docs/MCP.md) or a person.
Places data: [Overture Maps Foundation](https://docs.overturemaps.org/attribution/), from Meta, Microsoft, Foursquare (Copyright 2024 Foursquare Labs, Inc.,
transformed to the Overture schema) and others.

**Already sold?** Many companies still call themselves family-owned after a sale. `levi owner` checks the brand lists and
press releases of 68 buyers (`levi/buyers.toml`: home services, vets, dentists, roofing, body shops, some paving, car repair and manufacturing), then the company's homepage, then does one AI search
whose quote it verifies on the page. Every flag comes with its link, and a shown sale overrides a "family-owned" claim.
A name match alone is marked "possible" and changes no score. "No sale found" never means independent. Add buyers in
`~/.levi/buyers.toml`; undo a wrong flag with `levi owner "<Company>" --not-sold "<reason>"`. `levi run` and `levi watch`
do the free buyer-list check for you.

**Finding franchise filings.** `levi filings` looks for each tracked franchisor's newest filing on its own site,
then by web search (with a SerpAPI key), then with one AI search per company (`--no-ai` skips it). It uses a filing only
if the cover names the company and it is recent. State registries refuse programs: Wisconsin, Indiana and NASAA put
their searches behind bot checks, and Levi does not work around them. For what it can't find, Levi gives you the legal
name to search in Wisconsin, taken from the state's open list of about 1,800 registrations. Save the PDFs in a folder and
`levi filings --inbox <folder>` reads each one onto the right company. `levi filings --new` lists franchisors that joined
Wisconsin's list since Levi first read it, and a renewal shows up in the digest, because it means new numbers are out.

**Reading franchise filings.** `levi fdd` reads a franchise disclosure document from a file or URL: outlet counts,
openings and closures (Item 20) and the franchisor's income statement (Item 21). PDFs need `pdftotext`
(`apt install poppler-utils` or `brew install poppler`). Layouts vary: what it can't read, it says it can't read.

**Weekly routine.** Run these from cron. `watch` re-collects the free signals and looks for news;
`digest` lists follow-ups due, first calls, possible sale processes, finance hires and movers.

```cron
0 6 * * 1  levi watch && levi digest --slack
```

**Inside Claude, ChatGPT or Codex (MCP).** On your own computer: `claude mcp add levi -- levi mcp`, or `codex mcp add levi -- levi mcp`.
Tools that spend your AI budget stay hidden unless you start it with `levi mcp --allow-llm`. For a team, assistants connect to
your Levi server and each person signs in as themselves: see [docs/MCP.md](docs/MCP.md).

## The web app

`levi serve` opens Levi in a browser. Say what you want in plain words ("HVAC companies in Austin, TX"), or press Ctrl K (⌘K on a
Mac) to reach any company, page or action. It has search and filters, saved views that count new matches, tags, a pipeline, notes with
follow-ups, and a page per company with its evidence and sources. Finding companies, research, ownership checks and memos
start from a button, run in the background with a log and a Stop button, and can run on a schedule.

**Alone**, it answers only your computer and needs no password. **As a team**, `docker compose up -d` runs it on your own
server with https, accounts, three roles, a history of who changed what, and daily backups:

- [docs/DEPLOY.md](docs/DEPLOY.md): setting it up, backups, upgrades, troubleshooting, limits
- [docs/API.md](docs/API.md): the same data for your scripts
- [SECURITY.md](SECURITY.md): what is protected, and what is not

Everything is stored in one SQLite file. Measured with 5,000 companies on a 4-core machine: the list answers in about 10 ms, a company page
in about 50 ms, and with 12 people clicking at once the slowest request took 0.3 s.

**Privacy.** Your data stays in `~/.levi/levi.db`, or on your own server. Questions and evidence go to the AI provider you choose.

## How it works

```
discover (LLM + web, 6 angles)  ──┐
AI share-of-voice probe          ─┤   ~10 LLM calls per thesis
free collectors (0 tokens):       │   website, socials, ATS job boards, Wayback,
  every company                   │   Hacker News, Wikipedia, GDELT news, Places, SerpAPI,
                                  │   Reddit (only if its robots.txt allows)
score (0 tokens)                 ─┤
deep enrich top-K (LLM + web)    ─┤   1 call per shortlisted company
revenue triangulation (0 tokens) ─┤
memo top-N (LLM)                 ─┘   1 call per finalist
```

**Levi Score** blends 8 pillars (love, heat, discover, velocity, moat, dealability, financial, risk).
Each thesis sets its own weights.
**Levi Alpha** = Levi Score × how *unknown* the company is to institutional buyers. This is the
proprietary-deal number.
**Trajectory fit**: a $4M company doubling every year scores as if it is in a $10–100M band, because in
24 months it will be.

## Why it's cheap to run

| Lever | Effect |
|---|---|
| Funnel: free collectors for all, LLM for the shortlist | ~90% of companies never cost a token |
| JSON Schema outputs (`codex exec --output-schema`) | No prose, short outputs |
| Compacted evidence (HTML stripped, capped) | 10–30x fewer input tokens than raw pages |
| Low reasoning effort for extraction, medium only for discovery and memos | Fewer reasoning tokens |
| Content-addressed cache (14-day TTL) | The same question is never paid for twice |
| Hard budget (`LEVI_MAX_LLM_CALLS`, `--max-llm-calls`) | Fails closed |
| Codex runs in an empty temp directory | It doesn't ingest repo files on every call |
| `levi usage` | Shows calls, cache hits and characters in/out by purpose |

## Docs

- [`docs/PLAYBOOK.md`](docs/PLAYBOOK.md): the characteristics Levi hunts for, and where real financials can be found
- [`docs/SIGNALS_TABLE.md`](docs/SIGNALS_TABLE.md): every signal, its weight and how it's measured
- [`docs/BACKTEST.md`](docs/BACKTEST.md): how the backtest replays past deals to prove the signals work
- [`docs/ROADMAP.md`](docs/ROADMAP.md): the feature roadmap to becoming the #1 sourcing agent
- [`data/target_list.csv`](data/target_list.csv): the current scored target list

## Tests

```bash
python -m unittest discover -s tests
```
