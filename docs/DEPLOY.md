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
| "Background work is off" | Two copies use one data folder. Stop one |
| AI buttons are grey | No key is set. Put one in `.env`, then `docker compose up -d` |

## Limits to know

- One server and one SQLite file. That comfortably serves one firm (measured: 5,000 companies, see the README). It does not
  spread over several servers.
- One job runs at a time, so that sites are never read faster than Levi's one request a second.
- Everyone with an account sees every company. For separate books of business, run separate copies.
- Sign-in is by password. There is no single sign-on or two-factor. If your firm requires them, put an identity-aware
  proxy (Cloudflare Access, Tailscale, oauth2-proxy) in front.
