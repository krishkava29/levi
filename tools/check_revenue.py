"""How far off are the directory's revenue ranges? Compares them with what small listed companies reported to the SEC for 2019.

    python tools/check_revenue.py <LEVI_HOME with a loaded directory>

Listed companies are not founder-owned plumbers, so read the result as a rough guide.
"""
import gzip
import json
import math
import statistics
import sys
import urllib.request
from pathlib import Path

from levi import directory
from levi.register import _key

real: dict = {}
for tag in ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"):
    req = urllib.request.Request(f"https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY2019.json", headers={"User-Agent": "LeviSourcingBot/0.1", "Accept-Encoding": "gzip"})
    body = urllib.request.urlopen(req, timeout=60).read()
    for x in json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)["data"]:
        who = _key(x["entityName"]), (x.get("loc") or "")[-2:]
        real[who] = max(real.get(who, 0), x["val"])
db, pairs = directory._open(Path(sys.argv[1])), []
for (key, state), revenue in real.items():
    hits = db.execute("SELECT low, high FROM firms WHERE key=? AND state=? AND low IS NOT NULL", (key, state)).fetchall()
    if len(hits) == 1 and revenue > 200_000:
        pairs.append((revenue, hits[0]["low"], hits[0]["high"]))
for label, some in (("all", pairs), ("$5M to $100M", [p for p in pairs if 5e6 <= p[0] <= 1e8])):
    off = [math.log(math.sqrt(lo * hi) / r) for r, lo, hi in some]
    print(f"{label}: {len(some)} companies, true revenue inside the range for {sum(lo <= r <= hi for r, lo, hi in some) / len(some):.0%}, "
          f"middle of the range is {math.exp(statistics.median(off)):.2f}x the true figure at the median, off by {math.exp(statistics.median(map(abs, off))):.1f}x either way")
