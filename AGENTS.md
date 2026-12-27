# Levi — instructions for Codex

You are running inside the Levi repo. Levi is a deal-sourcing agent for private equity. It finds private,
founder-owned businesses by their **characteristics** (customer love, attention, discoverability,
operating velocity, deal-ability) before they show up on anyone's EBITDA screen.

When the user asks you to find, screen, compare or monitor companies, **use the `levi` CLI as your
tools**. Don't re-implement its logic in chat. It is cheaper (cached, budgeted, zero-token collectors)
and it leaves an audit trail in `~/.levi/levi.db`.

## Workflow

1. Turn the request into a thesis. Pick a built-in one (`levi theses`) or pass free text:
   `levi run "independent veterinary clinics in Texas" --enrich-top 8 --memo-top 3`
2. Read the shortlist with `levi top --thesis <name>`. Open the best ones with `levi show "<Company>" --md`.
3. Go deeper on one company only when asked: `levi enrich "<Company>"`, then `levi memo "<Company>"`.
   For thin evidence across a shortlist, prefer `levi fill --plan`, then `levi fill --top 20 --max-llm-calls <n>`. Never
   present a fact it lists as "not scored" as true; pass on the reason and the link.
4. Track the pipeline with `levi status "<Company>" watching|contacted|passed|pipeline`.
5. To test whether the signals predict deals, fill a deal set (`levi backtest-template deals.csv`) and run
   `levi backtest deals.csv --thesis <name>`. Report the verdict, the AUC with its interval, and the caveats.
6. For monitoring, `levi watch --thesis <name>` re-collects zero-token signals and lists the movers. Then
   `levi digest` gives the week: follow-ups due, first calls, possible sale processes, movers.
7. "Why this score?" is `levi explain`; "A or B?" is `levi compare`; "more like this" is `levi similar`;
   "bolt-ons for X" is `levi addons`. None of these spend tokens. An empty add-on list is a real answer.
8. For franchisors, run `levi filings "<Company>"` (or without a name for all; up to one LLM call each, `--no-ai` for none).
   Pass on its browser list as is: a person must do that step, so never try to get past a registry's bot check yourself.
   Then `levi filings --inbox <folder>`, or `levi fdd "<Company>" <file or URL>` for one document.
   Filed numbers beat estimates. Repeat its warnings about anything it could not read.
   Before presenting a shortlist, run `levi owner --top 20 --no-ai` (free). Tell the user which are already sold, with the link.
   "No sale found" is not "independent": never say it is. If the user knows a flag is wrong, use `--not-sold "<reason>"`.
9. Before suggesting contact, run `levi outreach "<Company>"` and read what it says to check first.
   Log what happened with `levi note`. Levi drafts, a person sends.

10. For health-care groups in a US state, start with `levi register <sector> <state>`: free, official, no AI. It counts registered
   locations, which can be out of date: say so, and never call a group independent because of it. `levi crm <name>` and `levi hubspot` write to the
   firm's CRM: run it only when asked.
   For any other US industry, start with `levi directory <industry> --state <ST>` (free, no AI; `--load` once if it asks). Say that its
   headcount and payroll are from 2020-21, that revenue is an estimate, and that some companies have since closed or been sold. `levi directory --plans` (free, about 460 MB) adds newer head counts from
   staff plan filings, and companies that are not in the loan file (marked *: their people are plan members and their revenue is a rougher guess, so say so). "No website read" on the call list means only that filing is known: say so. "Look first" means that plan stopped, or that the website never mentions the company's trade; its text says which. For a stopped plan, check for a sale, and never say the company was sold because of it.
   "Where should we look?" is `levi markets <industry>` (states) or `levi markets --state <ST>` (industries): free, no AI. Do not make one score of it. Say that growth leaves out companies whose plan ended,
   that small differences are chance, and how many companies each growth figure is based on.
   For a whole search ("HVAC in Texas, $5M to $20M") use `levi hunt <trade> --state <ST> --min-revenue <n> --max-revenue <n>`: `--plan` first, then without it. It adds up to
   200 companies, reads their sites, looks for past sales and prints who to call. Say which are possibly sold, with the link.
   Add only what the user wants with `--add "<thesis>"`, then `levi sites --thesis "<thesis>"` for websites and `levi owner` for sales.
11. If the user wants a browser or a team set-up, use `levi serve` and docs/DEPLOY.md. Do not create accounts or change
   roles (`levi user`) unless asked, and never repeat a printed password anywhere but to the person who asked for it.
   Without an AI key in Levi, research with your own web search: `levi_research`, then `levi_submit_facts` with exact quotes (docs/MCP.md). Never alter a quote.
   Assistants connect to a team server at `/mcp` (docs/MCP.md). Never let one in on the user's behalf: they sign in and choose themselves.
12. "Who should I call first?" is `levi read --thesis <name>` (free, slow and polite), then `levi calls`. Pass on the quote and link of each
   fact. What a site says about its owner is a claim. For something to print, use `levi brief "<Company>"` or `levi brief --calls <n> -o <file>` (free, at most 40): pass on what stands under Check first,
   and do not publish or send the pages, which can hold the team's notes. After the user has called, record what they said with `levi called "<Company>" <result> --note "..."`, or
   `levi results --import <file>` for a filled-in call list: never guess a result, and pass on the lines it could not read. "Already sold" from a call is a claim, so change the status only when asked.
   `levi results` shows whether the list was right: repeat its warning about too few calls, and give the range with every share. "What is near our company?" is `levi near "<Company>"` after `levi own "<Company>"`.
13. When the user passes on a company, record their reason with `levi status "<Company>" passed --why <reason>`; never guess one. `levi taste`
   shows what was learned: it needs at least 30 decisions, usually about 100, and says so when it has no clear pattern.
14. Drafts come from `levi outreach "<Company>" --save`. A person sends them; run `levi sent <no.>` or `--answer` only when the user says it happened.
   Never contact a company marked do not contact, and send email (`levi digest --email`) only to an address the user gave you.

## Rules

- Never invent revenue, EBITDA or ownership. Private-company financials are **estimates**. Always show
  Levi's range, its confidence and the methods behind it, and label the P&L as industry-benchmarked.
- Prefer companies with `founder_owned=true` and low `institutional_awareness`. That is the "Levi Alpha".
- Respect the user's token budget. Use `--max-llm-calls` to cap a run, and don't enrich more companies
  than the user needs.
- Cite sources (URLs) for every factual claim you repeat to the user.
- Behave on the web as a polite, honest visitor. Read only public pages and official APIs; honour
  robots.txt (Levi's HTTP client enforces it) and keep to about one request per second per site.
  Never log in, get past a paywall, CAPTCHA or block, use someone else's account, or ignore a site's terms.
  Collect company-level business facts only: no personal data about employees or customers, and founder
  contact details only where the business itself publishes them. If a site says no, take no for an answer.
