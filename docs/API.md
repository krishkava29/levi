# API

Everything the web app does goes through this API. Create a token under Settings, "API tokens". It acts as you, with your
role, until you delete it or your account is turned off.

```bash
curl -H "Authorization: Bearer $LEVI_TOKEN" "https://levi.example.com/api/board?state=TX&min_alpha=50&hide_sold=1"
curl -H "Authorization: Bearer $LEVI_TOKEN" -H "Content-Type: application/json" \
     -d '{"id": 12, "kind": "call", "text": "Spoke to the founder", "follow_up": "2027-01-15"}' https://levi.example.com/api/note
```

Writes are `POST` with a JSON body. Errors come as `{"error": "<what to do>"}`: 400 the request, 401 no valid token,
403 your role, 413 too big, 429 too many sign-in tries, 500 with a code to find in the server's log.

## Read

| `GET` | Parameters | Gives |
|---|---|---|
| `/api/board` | filters below, `sort`, `dir`, `page` | 100 companies a page, the total, and counts per filter |
| `/api/company` | `id` | everything about one company, with sources |
| `/api/export` | filters, `format` (`levi`, `hubspot`, `affinity`) | CSV |
| `/api/report` | `id` | the dossier as Markdown |
| `/api/brief`, `/api/brief/pack` | `id`; or `calls` (1 to 40) and `thesis` | a printable page for one company, or a pack for the first ones on the call list (HTML) |
| `/api/digest` | `days`, `thesis` | follow-ups, first calls, news, movers |
| `/api/views` | | saved views, each with its number of new matches |
| `/api/jobs`, `/api/job` | `id` | jobs, schedules; one job with its log |
| `/api/people`, `/api/me` | | who can be assigned; who you are |
| `/api/calls` | `thesis`, `called` | who to call first, with the facts read on their websites; with `called=1`, the companies with a call result and the report on them |
| `/api/calls/export` | `thesis` | the call list as CSV, with an empty `result` and `result note` column to fill in |
| `/api/taste` | | what Levi learned from your decisions |
| `/api/near` | `id`, `miles` (1 to 500), `naics`, `bigger` | companies in the same trade around one of yours; without `id`, the ones you own |
| `/api/outreach`, `/api/outreach/fill` | `id`, or `message` | drafts, sent and answered; your template filled in for one company |
| `/api/users`, `/api/audit` | `before` | admins only |

**Filters:** `q`, `min_alpha`, `min_score`, `min_evidence` (percent), `min_revenue`, `max_revenue` (dollars), `assignee` (an id, or `none`),
`hide_crm`, `hide_sold`, `has_memo`, `owned` (set to 1; companies you own are left out otherwise). `status`, `state`, `thesis`, `tag` and `ownership` take several values separated by `|`.
`sort` is `alpha`, `fit` (alpha adjusted by what Levi learned), `score`, `coverage`, `revenue`, `name` or `added`; `dir` is `asc` or `desc`.

Revenue is always an **estimate** with a range and a confidence. Keep them together when you pass the numbers on.

`/api/directory` searches the US company directory, tracked or not: `naics` (codes separated by `|`), `state`, `city`, `name`,
`min_jobs`, `max_jobs`, `min_revenue`, `max_revenue`, `franchise` (`only` or `none`), `sort` (`revenue`, `jobs`, `payroll`, `name`)
and `page`. `loaded` is null until someone loads it. `plans` is null until the staff plan filings are loaded; then a row can have a `plan` with `then`, `now`, their years and `status` (`filed`, `ended`, `new`). `/api/directory/industries?q=hvac` turns words into codes; its `meant`
reads a whole phrase, such as "hvac in Austin, TX", as `industry`, `state`, `city` and `name`.

`/api/markets` compares markets in the directory: `compare=state` with `naics`, or `compare=industry` with `state`. It takes the same size filters and `franchise`, `sort` (`companies`, `newer`, `size`, `top10`, `growth`, `name`)
and `reverse=1`. A company counts when the middle of its revenue estimate is in the range; `middle=1` does the same in `/api/directory`. `working` is true while newer head counts are still being matched (about a minute, once per load). Show `limits` with the numbers.

## Write

| `POST` | Body |
|---|---|
| `/api/status` | `id`, `state`; optional `reasons` (`too_small`, `too_big`, `trade`, `place`, `owned`, `reputation`, `not_for_sale`, `timing`, `other`) and `note` |
| `/api/note` | `id`, `kind` (`note`, `call`, `email`, `meeting`), `text`, `follow_up` |
| `/api/bulk` | `ids`, and one of `status` (with `reasons` and `note`), `tag`, `untag`, `assignee` |
| `/api/company/add` | `name`, `website`, `city`, `state`, `category`, `thesis` |
| `/api/company/edit` | `id` and the fields to change |
| `/api/company/not-sold` | `id`, `reason` |
| `/api/company/delete` | `id` (admins) |
| `/api/company/mark` | `id`, `what` (`owned` or `no_contact`), `on` |
| `/api/outreach/save` | `id` or `message`, `kind` (`email`, `letter`, `call`), `subject`, `body` |
| `/api/outreach/sent`, `/answered`, `/discard` | `message` and `follow_days`; `message`, `answer` (`interested`, `later`, `no`, `stop`) and `note`; `message` |
| `/api/outreach/template` | `subject`, `body`, `follow_up` |
| `/api/calls/result` | `id`, `outcome` (`good`, `not_interested`, `sold`, `wrong_trade`, `closed`, `no_answer`, `wrong_number`) and `note`; or `id` and `undo` to take back the newest |
| `/api/calls/import` | `csv`: the text of a filled-in call list. Answers with what it could not match or understand |
| `/api/taste` | `on` |
| `/api/weekly` | `on` (your own weekly email) |
| `/api/directory/add` | `ids` (up to 500, from `/api/directory`), `thesis` |
| `/api/import` | `csv` (the text), `source`, `url`, `thesis`; `crm: true` for companies you already have |
| `/api/views/save`, `/seen`, `/delete` | `name`, `filters`; `id`; `id` |
| `/api/jobs/add` | `kind` and `params`: `run` (`thesis`, `enrich_top`, `memo_top`, `max_calls`), `watch` (`thesis`), `enrich` and `memo` (`company`), `fill` (`company` or `top`), `owner` (`company` or `top`, `ai`), `register` (`sector`, `state`, `least`, `top`), `directory` and `plans` (nothing), `sites` and `read` (`company`, or `thesis` and `top`), `crm` (`system`: `hubspot`, `salesforce`, `affinity` or `dealcloud`; `company`, or none for all), `draft` (`company`, one AI call), `email` (admins), `backup` (admins) |
| `/api/jobs/stop` | `id` |

AI assistants use `/mcp` instead, with their own sign-in: see [MCP.md](MCP.md). An API token works there too.

There is no webhook out. Poll `/api/views` or `/api/digest`, or use the CSV formats.
