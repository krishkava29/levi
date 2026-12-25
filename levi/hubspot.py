"""Two-way HubSpot sync through its official API: read which companies the firm already has, add the ones in Levi's pipeline.

Needs HUBSPOT_TOKEN: the token of a private app with crm.objects.companies.read and .write. Levi never changes or deletes
a company that HubSpot already has, and never sends one without a website: a domain is what keeps duplicates out.
"""
from __future__ import annotations

import json
import os
import time

from .db import SHARED_HOSTS, domain_of

API, SOURCE = "https://api.hubapi.com/crm/v3/objects/companies", "HubSpot"
PUSH = ("contacted", "pipeline")


def ready() -> bool:
    return bool(os.environ.get("HUBSPOT_TOKEN"))


def _call(levi, path: str, body: dict | None = None) -> dict:
    token = os.environ.get("HUBSPOT_TOKEN")
    if not token:
        raise ValueError("HUBSPOT_TOKEN is not set on the server")
    levi.http.add_secret(token)
    for wait in (2, 10, 0):
        status, text = levi.http.get(API + path, data=json.dumps(body).encode() if body else None, cache_days=0,
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        if status in (200, 201):
            return json.loads(text)
        if status != 429 or not wait:  # only "slow down" is safe to repeat: a create that timed out may have worked
            break
        time.sleep(wait)
    raise RuntimeError({401: "HubSpot does not accept the token", 403: "the HubSpot app lacks a permission: it needs crm.objects.companies.read and .write",
                        429: "HubSpot asks to slow down. Try again later", 0: "HubSpot did not answer"}.get(status, f"HubSpot refused the request ({status})"))


def pull(levi) -> int:
    rows, after = [], ""
    while True:
        r = _call(levi, f"?limit=100&archived=false&properties=name,domain{'&after=' + after if after else ''}")
        rows += [r["properties"] for r in r["results"] if r["properties"].get("name") or r["properties"].get("domain")]
        after = str(((r.get("paging") or {}).get("next") or {}).get("after") or "")
        if not after:
            break
        if len(rows) % 1000 == 0:
            levi.log(f"{len(rows)} companies read")
    levi.db.write("DELETE FROM known WHERE source=?", SOURCE)  # only once the whole list is here
    for p in rows:
        levi.db.add_known(p.get("name") or p["domain"], p.get("domain"), SOURCE)
    return len(rows)


def _portions(values: list[str], chars: int = 2000):
    """HubSpot refuses a search longer than 3,000 characters."""
    part, size = [], 0
    for v in values:
        if part and (size + len(v) + 4 > chars or len(part) == 100):
            yield part
            part, size = [], 0
        part.append(v)
        size += len(v) + 4
    if part:
        yield part


def _search(levi, prop: str, values: list[str]) -> set:
    found, after = set(), None
    while True:
        r = _call(levi, "/search", {"filterGroups": [{"filters": [{"propertyName": prop, "operator": "IN", "values": values}]}],
                                    "properties": ["domain", "website"], "limit": 200} | ({"after": after} if after else {}))
        found |= {domain_of(x["properties"].get(k)) for x in r["results"] for k in ("domain", "website")}
        after = ((r.get("paging") or {}).get("next") or {}).get("after")
        if not after:
            return found


def push(levi, companies: list[dict]) -> dict:
    out = {"created": [], "there": [], "no_website": []}
    todo = {}
    for c in companies:
        d = domain_of(c["website"])
        if not d or d in SHARED_HOSTS:
            out["no_website"].append(c["name"])
        else:
            todo.setdefault(d.lower(), c)
    domains = list(todo)
    sent = {k["domain"] for k in levi.db.known() if k["source"] == SOURCE}  # a new record takes a moment to appear in HubSpot's search
    for i in range(0, len(domains), 100):
        part = domains[i:i + 100]
        there = {d for d in part if d in sent}
        for prop in ("domain", "website"):  # some records have only a website
            values = part if prop == "domain" else [x for d in part for x in (d, "www." + d, "https://" + d, "https://www." + d)]
            for values in _portions(values):
                there |= _search(levi, prop, values)
        new = [d for d in part if d not in there]
        out["there"] += [todo[d]["name"] for d in part if d in there]
        if new:
            _call(levi, "/batch/create", {"inputs": [{"properties": {k: v for k, v in {
                "name": todo[d]["name"], "domain": d, "city": todo[d]["city"], "state": todo[d]["state"],
                "description": f"Added by Levi. {todo[d]['category'] or ''}".strip()}.items() if v}} for d in new]})
            out["created"] += [todo[d]["name"] for d in new]
        for d in part:
            levi.db.add_known(todo[d]["name"], d, SOURCE)
    return out


def sync(levi, company: int | None = None) -> str:
    if company:
        rows = [dict(levi.db.company(company))]
        said = ""
    else:
        said = f"{pull(levi):,} companies read from HubSpot. "
        rows = [dict(c) for c in levi.db.companies() if c["status"] in PUSH]
    r = push(levi, rows)
    said += f"{len(r['created'])} added there" + (": " + ", ".join(r["created"][:20]) if r["created"] else "") + f". {len(r['there'])} were already there."
    if r["no_website"]:
        said += " Not sent, no website of their own: " + ", ".join(r["no_website"][:20]) + "."
    return said
