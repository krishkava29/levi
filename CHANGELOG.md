# Changelog

## 1.8.0

- **Call results.** Record how each call went: good target, not interested, already sold, wrong trade, closed, no answer or wrong number. Use the Call list
  page, `levi called`, or the spreadsheet from `levi calls --csv` (`levi results --import FILE`). `levi results` shows how many calls reached somebody and how
  many were good targets, split by what Levi knew beforehand. With too few calls it says so.
- Companies with a result leave the call list and are under "Called". A result never changes a company's status or ownership.
- **Compare markets.** `levi markets hvac` compares the states for one industry, and `levi markets --state TX` the industries of one state: companies in your
  size range, middle size, share of the ten largest, and growth of staff plans since 2020. Also on the Directory page. There is no overall score.
- **One-page brief.** `levi brief "<Company>"` makes one printed page to read before a call: what to check first, why it is listed, size, ownership, what is not
  known, and what to ask, each fact with its source. `levi brief --calls 10` makes a pack for the call list. Also in the web app.
- All three are free and use no AI.

## 1.7.0

- **223,000 more companies in the directory.** It held only companies that took a pandemic loan over $150,000. `levi directory --plans` now also adds those that file a staff
  plan and are not among them, with at least 10 people, as they were in 2024 or 2025. They carry their industry and phone number. Searches, hunts and add-on lists find them.
  If you loaded head counts with 1.6, run it once more.
- **Their revenue is a rougher guess**: people in the plan, times the usual pay in the industry, times sales per payroll dollar. Tested on 170,000 companies
  whose payroll is known, the plain range held the middle of the payroll-based estimate nine times in ten. The confidence is lower and the method is named.
- **Some trades are wider there**: the filings know machine shops only together with screw makers, so such a company shows the wider industry.
- **No more doubles** for names written once with "&" and once with "and".
- **Fewer false alarms**: a web address that opens the company's own second website is no longer shown as a possible sale.
- **Buyers are no longer on call lists**, by their website or their name, for example "Friendly Home Services Group".

## 1.6.0

Made after a real search, "HVAC in Texas, $5M to $20M", whose results were checked by hand.

- **The whole search in one step**: `levi hunt hvac --state TX --min-revenue 5e6 --max-revenue 20e6`, or **Find who to call** on the Directory
  page. It takes the companies from the directory, finds and reads their websites, looks for past sales and ranks who to call. Free, no AI.
  The middle of the revenue estimate must be in your range, and names that clearly show another trade (plumbers, when you asked for HVAC) are left out.
- **More past sales found**: 51 more buyers, now also in roofing, paving, car repair, dental, veterinary and manufacturing, among them Service Logic, Modigent, PremiStar, CoolSys and Fidelity Building Services Group.
  Levi now also reads "A ... Group Company" on a company's own homepage and accepts a town that its own homepage names. In that search it found
  8 companies already sold, where 1.5 found 1.
- **Newer head counts.** `levi directory --plans` loads the yearly staff plan filings of the Department of Labor, free and without AI. About a third of the
  companies in twelve test searches got a count from 2024 or 2025, and their revenue range takes the change into account.
- **Buyers' announcements are read in full**, up to 30 per page, so "acquires two machine shops" now yields the two names. The first check takes about
  a minute longer; an assistant that checks one company does not wait for it, and says what was left out.
- **Fixed: the first dozen requests of every run came back empty**, a fault since 1.0. The web client was shared between threads before it was complete, so some
  buyers' lists and company websites were missed. Websites recorded as not found are looked for once more.
- **Companies without a website can be called too.** Those filings carry the company's phone number. Across the twelve searches the call lists grew
  from 643 to 844 companies. They come after those whose website was read, and say where the number is from.
- **"Look first"** marks a company whose staff plan stopped being filed, which often follows a sale. 19 of 23 companies known to be sold show it, against
  100 of 574 others. Of eight newly marked ones looked up by hand, five had been sold. It is a hint, never a verdict.
- **Another trade, or another company's website**: a company whose website never mentions the trade it is registered in is marked "Look first" too. That was 11 of
  654 in the twelve searches, among them a roofer linked to its county's tourism site. Websites read before this version need reading again (`levi read`).
- **"Proud to be part of ..."** and "part of the ... network of companies" on a company's own site now flag a possible owner.
- **Old web addresses are followed.** When a company's address now opens another company's website, Levi flags a possible sale, with the link, or a
  sale when the new owner is a known buyer. A company that only changed its own name keeps its new address. Addresses that are for sale or
  switched off are listed, because those companies may have closed.
- **The small print is read.** Whoever runs a website has to say so in its privacy policy. Levi reads that page, the terms and the careers page, and
  flags a company whose own site names an owner. Of 54 veterinary clinics in Georgia whose sites it read, this raised those found sold from 2 to 30,
  among them clinics that call themselves family-owned. Known groups count as proof; an unknown name is flagged for you to check.
- **Fewer false alarms**: a company of the same name in another state is no longer flagged.
- **Possibly sold is shown** on the board and the call list, with its link, and those companies come last.
- **Your assistant can look for past sales** (`levi_report_sale`, and the prompt "Check who was already sold"). A sale counts only when the
  page proves it word for word; otherwise it is flagged for a person. "Looked and found nothing" is kept too, with who and when.
- **Right phone numbers**: the number may stand in plain text, and the state regulator's phone and address are no longer taken for the company's.
- **Fewer wrong facts**: headcounts from decades ago, founding years of other organisations and mailing addresses no longer count.
- **Checked on two more markets** (plumbing in Florida, machine shops in Ohio): two records with one website are now one line, and when either was
  contacted, sold or asked not to be contacted, neither is listed. A phone number is also looked for on the contact page.
- **More websites found.** Doctors, dentists and vets are often registered under a person's name; Levi now finds the practice when its site names that
  doctor by title at the same place, or when Overture Maps lists the site under the registered name and the site shows the company's ZIP code and trade.
  Sites that answer only with `www` or only without a certificate are read too. A site that asks programs not to read it is listed for you to open.
- **Call list as a spreadsheet**: `levi calls --csv calls.csv`, or Download on the page.

## 1.5.0

- **Your own assistant does the research.** Connected over MCP, Claude or ChatGPT asks Levi what is missing about a company, searches the web
  itself, and sends back facts with a page and an exact quote. Levi opens each page and scores only what it finds there word for word. It
  needs no AI key in Levi. It can also suggest a missing website and save a screening memo. All of it is signed, such as "Ana (Claude)".
- **More websites found, still free and without AI**: Levi now also looks companies up in Overture Maps, open data kept on your own disk.
  On 420 companies in Ohio, Florida and Texas it found 41%, where 1.4 found 25%; for HVAC firms 50%, up from 33%. Docker has it built in;
  elsewhere run `pip install "levi[maps]"`. A state is up to a few hundred MB, fetched once every 90 days. `LEVI_MAPS=off` turns it off.
- **Fewer wrong matches**: a name that starts with a state or another common word, such as "Texas", no longer counts as proof on its own.

## 1.4.0

- **Levi inside your AI assistant**: a server that runs `levi serve` now has an MCP address, `/mcp`. Claude, ChatGPT, Codex and others
  connect to it, each person signs in as themselves, and chooses whether the assistant may only look, also make changes, or also spend
  the AI budget (off unless ticked). Everyone sees and ends their own connections under Settings. See docs/MCP.md.
- **More tools for assistants**, also in `levi mcp`: filtered search, add companies (also from the directory), tags, follow-up dates, the
  outreach board, the firm's template, saving a draft, and three ready-made prompts. On a server, slow work runs as a job.
- **What assistants change is signed**, such as "Ana (Claude)", in notes and in the history. They cannot send email, write to a CRM,
  delete companies or manage people.
- **For administrators**: `LEVI_MCP=off` turns it off. Changing or resetting a password also ends that person's connections.
  The database moves to data version 4 at the first start.

## 1.3.0

- **Call list**: Levi reads each company's own website, politely and without AI, for what matters to a buyer (family owned, age,
  locations, team, hiring, service plans, part of a group) and ranks who to call first. Every fact keeps its words and link.
- **Better website finder**: tries more likely addresses, checks the contact page, and can use one SerpAPI search per company. On 210
  companies from three trades it found 26%, where 1.2 found 22%; machine shops got slightly worse. Expect most to stay unfound.
- **Levi learns what you like**: passing on a company asks why. With enough decisions that show a clear pattern, a "For us" column
  moves companies up or down by at most 15 points and says why. Alpha never changes. Settings shows what was learned.
- **Add-ons**: a map and list of smaller companies in the same trade around one you own, tracked or from the directory.
- **Outreach**: drafts from your firm's template and one sourced fact, what was sent, who answered, what is due, and companies that
  asked not to be contacted. You send; Levi never does.
- **Weekly email** on Monday: follow-ups due, new matches in your views, possible sales, big movers. Only if you turn it on.
- **Salesforce, Affinity and DealCloud**, beside HubSpot. Written from the vendors' documentation and not yet tried on live accounts.
- **Changed**: companies you own are no longer listed among the targets. The database moves to data version 3 at the first start.

## 1.2.0

- **New look**: a sidebar with your views and tags, quieter tables, a clearer company panel, and light, dark or system colours.
- **Home** replaces "This week": say what you want in plain words ("HVAC companies in Austin, TX") and Levi searches the
  directory. Below it, your numbers, running jobs and the last 7 days.
- **Search from anywhere** with Ctrl K (⌘K on a Mac): companies, pages and actions. Press ? for all shortcuts.
- **Pipeline**: drag a company to another stage. The status menu still works, also by keyboard.

## 1.1.0

- **Company directory**: search about 690,000 US companies by industry, state, city, people, revenue and name, see how a market
  is made up, and add companies to your targets. From public 2020-21 loan records; free, no AI. In the browser, as
  `levi directory`, through the API and for AI assistants (`levi_directory`).
- **Payroll** is a new way to estimate revenue, also for companies you already track that are in the directory.
- **Missing websites** can be found without AI: `levi sites`, or from Activity, also on a schedule.
- **Changed**: names from public registers keep initials and numerals in capitals.

## 1.0.0

The web app is now the whole product, for a team.

- **Accounts**: viewer, analyst and admin roles, API tokens, and a history of who changed what.
- **From the browser**: find companies, research, fill facts, check ownership, write memos, import, export. Jobs run in the
  background with a log and a Stop button, and can be scheduled.
- **Working together**: search and filters, saved views that count new matches, tags, owners, bulk changes, notes with names.
- **Signing in**: two-factor with an authenticator app, and single sign-on with Google, Microsoft, Okta and others.
- **HubSpot**: live sync, both ways, through its API.
- **Finding companies without AI**: multi-location groups from the official US register of health-care providers.
- **Operations**: `compose.yml` with https, health check, daily checked backups, `levi backup` and `levi restore`, automatic
  database upgrades that keep a copy from before, structured logs.
- `levi serve` without accounts works as before: this computer only, no password.
- **Changed**: `levi/dashboard.html` is now `levi/static/`. The database moves to data version 2 at the first start, and
  Levi 0.2 should not be used on it afterwards.
- **Fixed**: a thesis phrase that happened to be a folder name was read as a file.

## 0.2.0 and later

Evidence filler, franchise filings, honest backtest, ownership checker, digest, CRM files, outreach, MCP server. See docs/ROADMAP.md.
