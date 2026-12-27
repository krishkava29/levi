# Running Levi for a team

You need one small Linux server with Docker (1 CPU and 1 GB of memory are plenty) and a domain name pointing at it.
Ports 80 and 443 must be reachable.

```bash
git clone <this repository> levi && cd levi
cp .env.example .env && chmod 600 .env     # set LEVI_DOMAIN, and one AI key if you have one
docker compose up -d --build
docker compose exec levi levi user add you@yourfund.com --name "Your Name" --role admin
```

The last command prints a password once. Open `https://<your domain>`, sign in, choose your own, and add the others
under Settings. To start with the 46 example companies: `docker compose cp data/seeds levi:/data/seeds`, then
`docker compose exec levi sh -c 'levi import /data/seeds/*.json && levi score'`.

## Roles

| Role | Can |
|---|---|
| Viewer | look, search, export, save views |
| Analyst | also edit, import, take notes, and start jobs (which may spend AI calls) |
| Admin | also manage people, schedules and backups, delete companies, read the history |

## Two-factor and single sign-on

**Two-factor.** Each person turns it on under Settings with any authenticator app and gets ten recovery codes. With
`LEVI_REQUIRE_2FA=1`, nobody who uses a password gets further without it. Lost phone and codes: `levi user reset <email>`
clears both the password and the second step. API tokens do not ask for a code; whoever makes one has passed it.

**Single sign-on** works with any OpenID Connect provider:

1. At the provider, register a web application with the redirect address `https://<your domain>/sso/callback`.
2. Put its three values in `.env`. The issuer is `https://accounts.google.com` for Google,
   `https://login.microsoftonline.com/<your tenant id>/v2.0` for Microsoft (never `common`), or `https://<you>.okta.com`.
3. `docker compose up -d`, and sign in with the new button. Then set `LEVI_PASSWORD_LOGIN=off` if you want no passwords at all.

It lets in only people an admin has added in Levi under the same email address, so add them first. Removing someone at the
provider stops new sign-ins; to end a session that is open, and that person's API tokens and assistants, turn the account off in Levi too.
At Microsoft, the app must send the `email` claim, and only your administrators should be able to change it.

## AI assistants

Claude, ChatGPT, Codex and others can connect at `https://<your domain>/mcp`. Each person signs in and decides what theirs may do; it never
gets more than their role allows. What an assistant reads goes to the company that runs it, so decide as a firm whether you want that.
`LEVI_MCP=off` turns it off for everyone. See [MCP.md](MCP.md).

## Your CRM

"Sync with …" under Activity, by hand or on a schedule, marks the companies your firm already has, and adds those you moved to
Contacted or Pipeline. Levi recognises a company by its web domain, so one without its own website is not sent. It only adds:
it never changes or deletes a record. Set the keys of your CRM in `.env`:

| CRM | What to create there | Settings |
|---|---|---|
| HubSpot | A private app with `crm.objects.companies.read` and `.write` | `HUBSPOT_TOKEN` |
| Salesforce | A connected app with the client credentials flow on, run as a user who can read and create Accounts | `SALESFORCE_DOMAIN` (`yourfirm.my.salesforce.com`), `SALESFORCE_CLIENT_ID`, `SALESFORCE_CLIENT_SECRET` |
| Affinity | An API key | `AFFINITY_API_KEY` |
| DealCloud | API credentials with the data scope | `DEALCLOUD_SITE` (`yourfirm.dealcloud.com`), `DEALCLOUD_CLIENT_ID`, `DEALCLOUD_CLIENT_SECRET` |

DealCloud fields have different names at every firm. `DEALCLOUD_ENTRY_TYPE` is your company entry type and `DEALCLOUD_FIELDS`
maps Levi's `name`, `website`, `city`, `state` and `category` to your field names, such as `name=CompanyName,website=Website,city=City`.

These were written from each vendor's documentation and tested against imitations, not against live accounts. Try yours on a
sandbox, or with one company from its ⋯ menu, before you sync everything.

## Weekly email

Set `SMTP_HOST` and `SMTP_FROM`, and usually `SMTP_USER` and `SMTP_PASSWORD`, to the values your mail provider gives you. Then each
person turns the email on under Settings, and can send one now to try it. It goes out on Monday at 7:00 in the server's time zone
(`TZ`), only to people who asked, and not at all in a week when nothing happened. An admin can move it under Activity. Levi refuses
to send a mail password over an unprotected connection.

## Without Docker

Levi needs only Python 3.11 or newer. Run `levi serve --public-url https://levi.example.com` under systemd as its own user,
and put any https proxy in front of `127.0.0.1:8765`. The proxy must pass the `Host` header on unchanged and add the
visitor's address to `X-Forwarded-For`. Levi itself never speaks https, and refuses a public address without it.

## Backups

Levi saves a checked copy of its database once a day in `/data/backups` and keeps the newest 14. **They are on the same
disk**, so also copy them somewhere else. From the server's cron, for example:

```bash
docker compose exec -T levi levi backup /data/backups/offsite.db && docker compose cp levi:/data/backups/offsite.db /mnt/elsewhere/
```

To restore, stop Levi first. What was there before is kept beside it.

```bash
docker compose stop levi
docker compose run --rm levi levi restore /data/backups/levi-20270104-060000.db
docker compose start levi
```

Try a restore once before you need one.

The company directory (`directory.db`, about 130 MB) and the staff plan filings (`plans.db`, about 260 MB) are not in the
backups, because Levi can download them again. The same goes for `markets.db`, which it rebuilds from them. Loading them needs about 1 GB and 1.5 GB of free disk for a while.

## Upgrades

```bash
git pull && docker compose up -d --build
```

Levi updates its own database at the first start and keeps a copy from before as `levi.db.before-v…`. An older Levi
refuses a newer database, so to go back, restore that copy along with the older version.

## Watching it

- `GET /healthz` answers `{"ok": true}` while the database can be read and the background worker is alive; otherwise 503.
  Docker checks it every 30 seconds. Point your uptime monitor at `https://<your domain>/healthz`.
- `docker compose logs levi` has one JSON line per request. Search terms are never logged. When something breaks, the
  person sees a code; `docker compose logs levi | grep <code>` finds the reason.

## If something is wrong

| You see | Do |
|---|---|
| "this address is not the one Levi was set up for" | The address in the browser must equal `LEVI_DOMAIN`, and the proxy must pass `Host` on |
| "too many tries" | Wait, or restart Levi. If the password is lost: `docker compose exec levi levi user reset <email>` |
| No weekly email | Settings says whether it is set up and when the next one goes. The job's log under Activity says why one failed |
| "Background work is off" | Two copies use one data folder. Stop one |
| AI buttons are grey | No key is set. Put one in `.env`, then `docker compose up -d` |

## Limits to know

- One server and one SQLite file. That comfortably serves one firm (measured: 5,000 companies, see the README). It does not
  spread over several servers.
- One job runs at a time, so that sites are never read faster than Levi's one request a second.
- Everyone with an account sees every company. For separate books of business, run separate copies.
- Single sign-on does not create or remove accounts by itself (no SCIM).
