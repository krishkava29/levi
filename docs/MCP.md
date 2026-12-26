# Levi inside your AI assistant

Levi is an MCP server, so an assistant can search your companies, prepare calls and keep the pipeline up to date from a chat.

## Connect

**On your own computer**, no server needed:

```bash
claude mcp add levi -- levi mcp        # Claude Code
codex mcp add levi -- levi mcp         # Codex
```

**To your team's server** (docs/DEPLOY.md), the address is `https://<your domain>/mcp`. Settings, "AI assistants", shows it ready to copy.

| Assistant | How |
|---|---|
| Claude, on the web, desktop or phone | [Connectors](https://claude.ai/customize/connectors), Add, Add custom connector, paste the address. On Team and Enterprise plans an owner adds it once under Organization settings, Connectors; then each person presses Connect |
| Claude Code | `claude mcp add --transport http levi https://<your domain>/mcp`, then `/mcp` to sign in |
| Codex | `codex mcp add levi --url https://<your domain>/mcp`, then `codex mcp login levi` |
| ChatGPT, on the web | [Plugins](https://chatgpt.com/plugins), the plus button, Add custom MCP server, paste the address, choose OAuth |

You sign in to Levi, see what is asking, and choose what it may do:

- **Look**: companies, notes, scores and the directory.
- **Make changes**: add companies, move them, log notes, save drafts, start free jobs. Needs the analyst role.
- **Spend the AI budget**: off unless you tick it. The assistant can already think for itself, so most people do not need it.

Claude and ChatGPT on the web reach Levi over the internet, so the server needs a public https address on port 443. Claude Code and
Codex also work inside a private network. A script without a browser can use an API token from Settings: `Authorization: Bearer levi_...`.
It has your role but never the AI tools.

## Try

- "What changed in Levi this week, and who should I follow up with?"
- "Find HVAC companies in Texas with 20 to 100 people. Show me before you add any."
- "Prepare me for a call with Acme Heating."
- "Research the five companies in Levi where it would help most."
- "Find the missing websites for my Texas HVAC companies."
- "Find who to call among Texas HVAC companies with $5M to $20M revenue." (`levi_find_targets`; agree on the size first, it adds them)
- "Check whether the first ten on my call list were already sold."
- "Read the hooks for Acme and save a draft email. I will send it."

Assistants that show prompts also offer *The week in Levi*, *Find targets*, *Research a company*, *Check who was already sold* and *Prepare a call*.

## Research with your own assistant

Levi needs no AI key for this: your assistant searches the web and Levi checks its work.

1. `levi_research` gives the assistant the missing facts that would move a score most, as exact questions.
2. It searches, then sends each fact with the page, a word-for-word quote and a date (`levi_submit_facts`).
3. Levi opens the page and looks for the quote, the number in it, the company's name and the date. Only confirmed facts are scored. The
   others are kept apart on the company page, with the reason.

It never replaces a fact Levi has from another source, such as a filing. `levi_suggest_website` keeps an address only if the site names the
company and its place, and `levi_save_memo` stores a memo the assistant wrote, signed with its name. A quote proves that a page says
something, not that it is true: open the link before you rely on it.

Past sales work the same way. The assistant searches the web and sends the buyer, the page and the exact words (`levi_report_sale`). Levi marks the
company sold only when the page proves it: same website, or its town, and not a namesake in another state. Anything less is shown as possibly
sold, for you to look at. An empty report is kept as "searched on this day, found nothing", which does not mean independent.

## What it cannot do

Send email, mark an email as sent, write to your CRM, delete or export companies, or manage people, tokens and backups. There is no tool for it.

## Good to know

- **What the assistant reads goes to the company that runs it** (Anthropic, OpenAI and so on), under your agreement with them.
- **Text from websites can try to give an assistant orders.** Levi tells it to treat such text as information only, but no assistant is
  proof against it. Keep its confirmation questions on, and give "Make changes" only where you use it.
- Everything it changes is signed "Ana (Claude)" in the notes and the history. Reading is not logged tool by tool.
- Disconnect under Settings, "AI assistants"; it works at once. A connection also ends after 30 days unused, when the password is
  changed or reset, and when the account is turned off. A changed role counts at once.
- Slow work (reading a website, checking for a past sale) runs as a job. After 25 seconds the assistant gets the job's number and can ask later.
- `LEVI_MCP=off` on the server turns all of this off.

## For developers

Streamable HTTP, one JSON answer per `POST /mcp`, no sessions and no stream (`GET` and `DELETE` answer 405). Protocol 2026-07-28, and
2024-11-05 to 2025-11-25 for clients that start with `initialize`. OAuth 2.1: authorization code with PKCE (S256), dynamic client registration,
refresh tokens that work once, access tokens for one hour that open `/mcp` and nothing else. Metadata is at
`/.well-known/oauth-protected-resource/mcp` and `/.well-known/oauth-authorization-server`. Redirects must be https, or http on the
person's own computer. Client ID metadata documents are not supported.

Tested with the official Python SDK 2.4 (sign-in, both protocol generations, refresh) and with Claude Code 2.1 (connecting on one
computer). Not yet tried from Claude on the web, ChatGPT or Codex.
