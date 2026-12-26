# Levi roadmap: what makes it the #1 sourcing agent

Think of this as an investment-committee memo on the product. The test for every feature: **does it get a
partner in front of a great founder-owned business earlier, with better information, than anyone else?**

## Shipped in v0.1 (this repo)

- **Characteristic-based scoring.** 40 signals in 8 pillars produce a Levi Score and a **Levi Alpha** (score discounted by how shopped the company already is).
- **Trajectory fit.** A company under the revenue floor still scores if its growth puts it in the band within 24 months.
- **AI share-of-voice probe.** Measures whether ChatGPT and other assistants recommend the company. Names the AI recommends that Levi isn't tracking yet become new leads.
- **Revenue triangulation** with an audit trail and an indicative, benchmark-labelled P&L.
- **Codex-native.** Runs on the user's Codex (ChatGPT) subscription via `codex exec`, or on a bring-your-own OpenAI or Anthropic key. An `AGENTS.md` lets users simply talk to Codex in this repo.
- **Token discipline.** A funnel (zero-token collectors first), structured-output-only calls, a cache, a per-run budget, and an empty working directory for each Codex call.
- **Time-series snapshots**, so a second run measures *velocity*, not just levels. `levi watch` reports the movers.
- **Pipeline states** (new, watching, contacted, passed, pipeline) and CSV export.

## Shipped in v0.2

- **FDD reader** (`levi fdd`). Outlets, openings and closures (Item 20) and the franchisor's income statement (Item 21) replace estimates. Tried on five public filings: outlet tables read in all five, income statements in three, and it reported the two it could not read. Item 19 unit revenue is passed by hand with `--auv`.
- **Honest velocity.** Review and follower growth compares readings from the same source over a sensible window.
- **Hiring intelligence.** Greenhouse, Lever, Ashby and Workable boards found from the careers page, a role mix, and an alert on a first finance hire.
- **List ingestion** (`levi ingest`) for any published ranking saved as CSV, matched by domain and name.
- **Digest** (`levi digest`), with Slack. **News tells**: possible sale process, funding, acquisition, expansion, from free GDELT headlines.
- **Calibration** (`levi calibrate`). Fits pillar weights to a backtest and recommends them only if they hold on held-out deals.
- **Lookalikes** (`levi similar`), **add-on mapper** (`levi addons`), `levi explain` and `levi compare`.
- **CRM files**: `levi known` reads an export so known companies aren't rediscovered; HubSpot and Affinity import files.
- **Outreach** (`levi outreach`): sourced reasons to call and an optional draft. **Notes and follow-ups** (`levi note`).
- **Dashboard** (`levi serve`) and **MCP server** (`levi mcp`, and `/mcp` on a team server).

## Shipped since v0.2

- **Evidence filler** (`levi fill`). Asks for the missing facts that would move a score most, within the call budget, and scores only what Levi finds word for word on the cited page.
- **Franchise filings** (`levi filings`). Finds openly hosted filings, matches companies to their legal names on Wisconsin's list, reads a folder of saved PDFs, and spots new franchisors and renewals. The registries checked in December 2026 (Wisconsin, Minnesota, California, Indiana, NASAA) don't let programs download, so that step stays with a person.

- **Ownership checker** (`levi owner`). Compares companies with 17 buyers' own brand lists and press releases, then their homepage, then one checked AI search. A sale shown there overrides a "family-owned" claim. Next: more buyers outside home services, and following what each buyer does next.

## Shipped in v1.0

- **A web app for a team.** Accounts and roles, saved views with new-match counts, tags, owners, bulk changes, imports and exports, background jobs, schedules, API tokens and a history. Deployment with https, backups and upgrades: [DEPLOY.md](DEPLOY.md).

## Shipped in v1.1

- **Company directory** (`levi directory`). About 690,000 US companies from public loan records, with headcount, payroll and an estimated revenue range, and the shape of each market.
- **Website finder** (`levi sites`), without AI.

## Shipped in v1.3

- **Website reader and call list** (`levi read`, `levi calls`), without AI, each fact with its words and link.
- **Learning from decisions** (`levi taste`), used only when it beats chance clearly on your own past decisions.
- **Weekly email**, **add-on map** (`levi near`), **outreach tracking** (`levi sent`), and **Salesforce, Affinity and DealCloud**.

## Shipped in v1.4 and v1.5

- **Levi inside Claude, ChatGPT and Codex** ([MCP.md](MCP.md)), and research by the assistant itself, checked word for word by Levi.
- **Websites from open map data** (Overture Maps).

## Shipped in v1.6

- **The whole search in one step** (`levi hunt`), more buyers and fewer false alarms in the past-sale check, and past sales reported by an assistant and proven by Levi.

**Where the paid products are ahead** (Grata, Sourcescrub, Inven), and code alone will not close it: a licensed, current database of
millions of companies with contacts (Levi's directory is from 2020-21 and has none), contact people, and security audits. Levi finds companies per thesis
instead, and shows the evidence behind every number.

## Next: highest ROI

1. **Deeper FDD reading.** Parse Item 19 and more statement layouts.
2. **Per-location review velocity.** Snapshots per site, rating drift and integrity anomalies. Levi already stores the place ids it needs.
3. **Multi-model AI share of voice.** Track ChatGPT, Claude, Perplexity and Gemini by city and category over time.
4. **Category radar.** Detect emerging *categories* before companies, from search trends, AI answers and opening velocity. Then sweep each one for the leaders.
5. **Try the CRM syncs on live accounts**, and send notes and status across too.

## Later: own the category

6. **Warm-path finder.** Shortest warm intro to each founder from the CRM, portfolio CEOs and LPs.
7. **Reply detection** from the mailbox. Today a person tells Levi who answered.
8. **Alternative-data connectors** (bring your own license): Similarweb traffic, bill-of-lading import volumes (CPG), card-spend panels, app rankings, Placer.ai foot traffic, Meta Ad Library.
9. **Government data spine.** UCC liens, trademark filings, building and liquor permits, health inspections and court records. Payroll baselines and the register of health-care providers are done.
10. **Private lists** inside one team.
11. **Opt-in network effect.** Anonymized signal snapshots pooled across Levi users make velocity data denser over time.

## Guardrails (part of the product, not an afterthought)

- Respect robots.txt and rate limits, and use official APIs where they exist. No scraping behind logins. (Enforced in `levi/http.py`: robots.txt is checked before every web page and each site gets at most one request per second.)
- Never present estimates as reported numbers. Every figure carries a type, a confidence and a source URL.
- Collect as little personal data as possible: company-level signals only, and founder contact data only from public business sources.
