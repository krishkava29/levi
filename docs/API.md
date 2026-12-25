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
| `/api/digest` | `days`, `thesis` | follow-ups, first calls, news, movers |
| `/api/views` | | saved views, each with its number of new matches |
| `/api/jobs`, `/api/job` | `id` | jobs, schedules; one job with its log |
| `/api/people`, `/api/me` | | who can be assigned; who you are |
| `/api/users`, `/api/audit` | `before` | admins only |

**Filters:** `q`, `min_alpha`, `min_score`, `min_evidence` (percent), `min_revenue`, `max_revenue` (dollars), `assignee` (an id, or `none`),
`hide_crm`, `hide_sold`, `has_memo` (set to 1). `status`, `state`, `thesis`, `tag` and `ownership` take several values separated by `|`.
`sort` is `alpha`, `score`, `coverage`, `revenue`, `name` or `added`; `dir` is `asc` or `desc`.

Revenue is always an **estimate** with a range and a confidence. Keep them together when you pass the numbers on.

`/api/directory` searches the US company directory, tracked or not: `naics` (codes separated by `|`), `state`, `city`, `name`,
`min_jobs`, `max_jobs`, `min_revenue`, `max_revenue`, `franchise` (`only` or `none`), `sort` (`revenue`, `jobs`, `payroll`, `name`)
and `page`. `loaded` is null until someone loads it. `/api/directory/industries?q=hvac` turns words into codes; its `meant`
reads a whole phrase, such as "hvac in Austin, TX", as `industry`, `state`, `city` and `name`.

## Write

| `POST` | Body |
|---|---|
| `/api/status` | `id`, `state` |
| `/api/note` | `id`, `kind` (`note`, `call`, `email`, `meeting`), `text`, `follow_up` |
| `/api/bulk` | `ids`, and one of `status`, `tag`, `untag`, `assignee` |
| `/api/company/add` | `name`, `website`, `city`, `state`, `category`, `thesis` |
| `/api/company/edit` | `id` and the fields to change |
| `/api/company/not-sold` | `id`, `reason` |
| `/api/company/delete` | `id` (admins) |
| `/api/directory/add` | `ids` (up to 500, from `/api/directory`), `thesis` |
| `/api/import` | `csv` (the text), `source`, `url`, `thesis`; `crm: true` for companies you already have |
| `/api/views/save`, `/seen`, `/delete` | `name`, `filters`; `id`; `id` |
| `/api/jobs/add` | `kind` and `params`: `run` (`thesis`, `enrich_top`, `memo_top`, `max_calls`), `watch` (`thesis`), `enrich` and `memo` (`company`), `fill` (`company` or `top`), `owner` (`company` or `top`, `ai`), `register` (`sector`, `state`, `least`, `top`), `directory` (nothing), `sites` (`company`, or `thesis` and `top`), `hubspot` (`company`, or none for all), `backup` (admins) |
| `/api/jobs/stop` | `id` |

There is no webhook out. Poll `/api/views` or `/api/digest`, or use the CSV formats.
