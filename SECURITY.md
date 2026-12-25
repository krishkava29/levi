# Security

Please report a problem privately through GitHub: the repository's Security tab, "Report a vulnerability".

## What Levi does

- **Passwords** are stored with scrypt; sessions and API tokens only as hashes. A session ends after a day unused, or a week.
- **Two-factor** with an authenticator app, optional or required for everyone. A code works once; recovery codes are stored as hashes.
- **Single sign-on** (OpenID Connect, code flow with PKCE, state and nonce) lets in only people who already have an account.
- **Guessing** is slowed per account and address. A wrong password and an unknown account look and take the same.
- **Other websites** cannot act for you: strict same-site cookie, a check of `Origin` and `Host` on every request, JSON-only writes.
- **Text from the web** is shown as text, never as HTML, and the content security policy allows no inline or foreign script.
  Links open only if they are http(s). Exported cells that a spreadsheet would run as a formula are defused.
- **AI assistants** get in only after a signed-in person says yes and chooses what they may do. Their tokens are stored as hashes, last an
  hour, open `/mcp` and nothing else, and renew with a token that works once; a second use of it ends the connection.
- **Roles** are checked on the server for every call. Every change is recorded with who and when.
- **The firm's own network** is out of reach: Levi fetches only public http(s) addresses, also after redirects, and limits
  how much it reads. (Behind an outgoing proxy, the proxy decides where a public-looking name leads.)
- **Files**: the database and backups are readable only by the account Levi runs as. The container has no root and a read-only system.
- **Not on the open network by accident**: without a public https address, Levi answers only its own computer.
- **Little personal data**: from the public loan file Levi stores company facts only, never sole proprietors or the owners' race, sex or veteran status.
- **No dependencies** besides Python itself.

## What it does not do

- The key behind each person's two-factor codes is in the database, so a stolen backup needs new ones.
- The database is not encrypted by Levi. Use an encrypted disk.
- Anyone who can run commands as Levi's user can read everything.
- API keys come from environment variables; whoever administers the server can read them.
- What you ask the AI, and the evidence it needs, goes to the AI provider you chose.
- What an AI assistant reads through `/mcp` goes to the company that runs it. Text on a website can try to mislead an assistant; Levi warns it but cannot prevent that.
- Nobody outside the project has audited this. There has been no penetration test and there is no SOC 2 report.
