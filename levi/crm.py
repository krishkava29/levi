"""Salesforce, Affinity and DealCloud: the same modest sync as HubSpot (hubspot.py). Levi reads which companies the firm has and adds the
ones it contacted or has in its pipeline. It never changes or deletes a record, and never sends a company without a website: a domain
is what keeps duplicates out. Every sync reads the whole list first, so what a colleague added this morning is not added again."""
from __future__ import annotations

import base64
import json
import os
import re
import time
from urllib.parse import urlencode, urlparse

from . import hubspot
from .db import SHARED_HOSTS, domain_of

E = os.environ.get
SF_VERSION = "v62.0"


def _host(value: str, *ends: str) -> str:
    """The person running Levi typed this. It must be the CRM's own address, because the password goes there."""
    host = (urlparse(value if "//" in value else "//" + value).hostname or "").lower()
    if not any(host.endswith("." + e) for e in ends):
        raise ValueError(f"{value!r} is not an address of this CRM: it should end in {' or '.join(ends)}")
    return host


class Crm:
    name, needs = "", ()

    def __init__(self, levi):
        missing = [k for k in self.needs if not E(k)]
        if missing:
            raise ValueError(f"{' and '.join(missing)} {'is' if len(missing) == 1 else 'are'} not set on the server")
        self.levi, self.http = levi, levi.http
        for k in self.needs:
            if re.search("SECRET|KEY", k):
                self.http.add_secret(E(k))
        self.setup()

    def setup(self) -> None: ...

    def head(self) -> dict:
        return {}

    def call(self, url: str, body=None, head: dict | None = None):
        """JSON in, JSON out. Only "slow down" is repeated: a create that timed out may have worked."""
        data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
        for wait in (2, 10, 0):
            status, text = self.http.get(url, data=data, cache_days=0, timeout=60, headers={"Accept": "application/json", "Content-Type": "application/json"} | (head or self.head()))
            if status in (200, 201):
                try:
                    return json.loads(text)
                except ValueError:
                    raise RuntimeError(f"{self.name} sent something that is not an answer") from None
            if status != 429 or not wait:
                break
            time.sleep(wait)
        raise RuntimeError({400: f"{self.name} did not understand the request. Check the settings in docs/DEPLOY.md", 401: f"{self.name} does not accept the key",
                            403: f"the {self.name} key lacks a permission", 429: f"{self.name} asks to slow down. Try again later",
                            0: f"{self.name} did not answer"}.get(status, f"{self.name} refused the request ({status})"))

    def pull(self) -> list[tuple[str, str | None]]:
        raise NotImplementedError

    def add(self, rows: list[dict]) -> list[str | None]:
        """One entry for each row: None when it was added, "there" when the CRM says it has it, else why not."""
        raise NotImplementedError


class Affinity(Crm):
    name, needs, batch = "Affinity", ("AFFINITY_API_KEY",), 1
    api = "https://api.affinity.co/organizations"

    def setup(self):
        self.http.trust("api.affinity.co")

    def head(self):
        return {"Authorization": "Basic " + base64.b64encode((":" + E("AFFINITY_API_KEY")).encode()).decode()}

    def pull(self):
        out, token = [], None
        while True:
            r = self.call(self.api + "?" + urlencode({"page_size": 500} | ({"page_token": token} if token else {})))
            out += [(o.get("name") or "", d) for o in r["organizations"] for d in (o.get("domains") or [o.get("domain")])]
            token = r.get("next_page_token")
            if not token:
                return out

    def add(self, rows):
        r = self.call(self.api, {"name": rows[0]["name"], "domain": rows[0]["domain"]})
        return [None if r.get("id") else "it did not confirm"]


class DealCloud(Crm):
    name, needs, batch = "DealCloud", ("DEALCLOUD_SITE", "DEALCLOUD_CLIENT_ID", "DEALCLOUD_CLIENT_SECRET"), 100

    def setup(self):
        self.base = "https://" + _host(E("DEALCLOUD_SITE"), "dealcloud.com", "dealcloud.eu", "dealcloud.com.au")
        self.http.trust(urlparse(self.base).hostname)
        self.kind = E("DEALCLOUD_ENTRY_TYPE") or "Company"
        if not re.fullmatch(r"[\w -]{1,80}", self.kind):
            raise ValueError("DEALCLOUD_ENTRY_TYPE must be the name or number of an entry type")
        pairs = (p.split("=", 1) for p in (E("DEALCLOUD_FIELDS") or "name=CompanyName,website=Website").split(",") if "=" in p)
        self.fields = {k.strip(): v.strip() for k, v in pairs}  # every firm names its own fields
        if not {"name", "website"} <= set(self.fields):
            raise ValueError("DEALCLOUD_FIELDS needs at least name=... and website=...")
        self.rows = f"{self.base}/api/rest/v4/data/entrydata/rows/{self.kind.replace(' ', '%20')}"
        self.token, self.until = "", 0.0

    def head(self):
        if time.time() > self.until:
            form = urlencode({"scope": "data", "grant_type": "client_credentials", "client_id": E("DEALCLOUD_CLIENT_ID"), "client_secret": E("DEALCLOUD_CLIENT_SECRET")})
            r = self.call(self.base + "/api/rest/v1/oauth/token", form.encode(), {"Content-Type": "application/x-www-form-urlencoded"})
            self.token, self.until = r["access_token"], time.time() + int(r.get("expires_in") or 900) - 60
        return {"Authorization": "Bearer " + self.token}

    def pull(self):
        out, seen = [], 0
        name, site = self.fields["name"], self.fields["website"]
        while True:
            r = self.call(self.rows + "?" + urlencode({"fields": f"{name},{site}", "limit": 1000, "skip": seen, "wrapIntoArrays": "true"}))
            for x in r["rows"]:
                n, w = (v[0] if isinstance(v, list) and v else v or None for v in (x.get(name), x.get(site)))
                w = w.get("url") if isinstance(w, dict) else w
                out.append((str(n or ""), w))
            seen += len(r["rows"])
            if not r["rows"] or seen >= r.get("totalRecords", 0):
                return out

    def add(self, rows):
        put = [{"EntryId": -1} | {self.fields[k]: c[k] for k in ("name", "website", "city", "state", "category") if k in self.fields and c[k]} for c in rows]
        r = self.call(self.rows, put)
        said = r if isinstance(r, list) else r.get("rows") or []
        return [None if i < len(said) and isinstance(said[i], dict) and (said[i].get("EntryId") or 0) > 0 else "it did not confirm" for i in range(len(rows))]


class Salesforce(Crm):
    name, needs, batch = "Salesforce", ("SALESFORCE_DOMAIN", "SALESFORCE_CLIENT_ID", "SALESFORCE_CLIENT_SECRET"), 200

    def setup(self):
        host = _host(E("SALESFORCE_DOMAIN"), "my.salesforce.com")
        self.http.trust(host)
        form = urlencode({"grant_type": "client_credentials", "client_id": E("SALESFORCE_CLIENT_ID"), "client_secret": E("SALESFORCE_CLIENT_SECRET")})
        r = self.call(f"https://{host}/services/oauth2/token", form.encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        self.token = r["access_token"]
        self.base = "https://" + _host(r.get("instance_url") or host, "salesforce.com")
        self.http.trust(urlparse(self.base).hostname)

    def head(self):
        return {"Authorization": "Bearer " + self.token}

    def pull(self):
        out, path = [], f"/services/data/{SF_VERSION}/query?" + urlencode({"q": "SELECT Id, Name, Website FROM Account"})
        while path:
            r = self.call(self.base + path)
            out += [(x.get("Name") or "", x.get("Website")) for x in r["records"]]
            path = r.get("nextRecordsUrl")
            if path and not path.startswith("/services/"):
                raise RuntimeError("Salesforce sent an address Levi does not expect")
        return out

    def add(self, rows):
        made = [{"attributes": {"type": "Account"}} | {k: v for k, v in {"Name": c["name"][:255], "Website": c["website"], "BillingCity": c["city"], "BillingState": c["state"],
                "Description": f"Added by Levi. {c['category'] or ''}".strip()}.items() if v} for c in rows]
        out: list[str | None] = []
        for x in self.call(f"{self.base}/services/data/{SF_VERSION}/composite/sobjects", {"allOrNone": False, "records": made}):
            bad = (x.get("errors") or [{}])[0]
            out.append(None if x.get("success") else "there" if bad.get("statusCode") == "DUPLICATES_DETECTED" else str(bad.get("message") or "refused")[:200])
        return out


SYSTEMS = {"salesforce": Salesforce, "affinity": Affinity, "dealcloud": DealCloud}
NAMES = {"hubspot": "HubSpot"} | {k: v.name for k, v in SYSTEMS.items()}


def ready() -> dict:
    """The CRMs this server has keys for: {"salesforce": "Salesforce"}."""
    return ({"hubspot": "HubSpot"} if hubspot.ready() else {}) | {k: c.name for k, c in SYSTEMS.items() if all(E(x) for x in c.needs)}


def sync(levi, system: str, company: int | None = None) -> str:
    if system == "hubspot":
        return hubspot.sync(levi, company)
    if system not in SYSTEMS:
        raise ValueError(f"Levi knows {', '.join(NAMES.values())}")
    crm = SYSTEMS[system](levi)
    have = crm.pull()
    db = levi.db
    before = {k["domain"] for k in db.known() if k["source"] == crm.name}  # an earlier sync's additions, in case the CRM lists them late
    db.write("DELETE FROM known WHERE source=?", crm.name)  # only once the whole list is here
    for name, site in have:
        if name or site:
            db.add_known(name or site, site, crm.name)
    there = {domain_of(site) for _, site in have} | before
    out: dict = {"created": [], "there": [], "no_website": [], "refused": []}
    todo: dict = {}
    for c in [db.company(company)] if company else [c for c in db.companies() if c["status"] in hubspot.PUSH]:
        d = domain_of(c["website"])
        if not d or d in SHARED_HOSTS:
            out["no_website"].append(c["name"])
        elif d in there:
            out["there"].append(c["name"])
            db.add_known(c["name"], d, crm.name)
        else:
            todo.setdefault(d, dict(c) | {"domain": d, "website": f"https://{d}"})
    new = list(todo.values())
    for i in range(0, len(new), crm.batch):
        part = new[i:i + crm.batch]
        for c, why in zip(part, crm.add(part), strict=True):
            out["created" if why is None else "there" if why == "there" else "refused"].append(c["name"] if why in (None, "there") else f"{c['name']} ({why})")
            if why in (None, "there"):
                db.add_known(c["name"], c["domain"], crm.name)
    said = f"{len(have):,} companies read from {crm.name}. {len(out['created'])} added there" + (": " + ", ".join(out["created"][:20]) if out["created"] else "")
    said += f". {len(out['there'])} were already there."
    said += f" Not sent, no website of their own: {', '.join(out['no_website'][:20])}." if out["no_website"] else ""
    return said + (f" {crm.name} did not take: {'; '.join(out['refused'][:10])}." if out["refused"] else "")
