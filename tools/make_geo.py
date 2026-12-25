"""Builds levi/geo.tsv.gz (where every US ZIP area and town is) and levi/static/states.json (state outlines) from public-domain
Census files. Run with a folder holding the unpacked 2024_Gaz_zcta_national.txt, 2024_Gaz_place_national.txt and cb_2023_us_state_20m.*

    python tools/make_geo.py <folder>
"""
import gzip
import json
import re
import struct
import sys
from pathlib import Path

src, out = Path(sys.argv[1]), Path(__file__).parents[1] / "levi"
KIND = re.compile(r" (?:\(balance\)|city and borough|consolidated government|metropolitan government|metro government|unified government|urban county|"
                  r"municipality|corporation|city|town|village|borough|CDP|comunidad|zona urbana)(?: \(balance\))?$")


def table(name):
    lines = (src / name).read_text(encoding="utf-8").splitlines()
    head = [h.strip() for h in lines[0].split("\t")]
    return [dict(zip(head, (v.strip() for v in line.split("\t")))) for line in lines[1:]]


rows = [f"{r['GEOID']}\t{float(r['INTPTLAT']):.2f}\t{float(r['INTPTLONG']):.2f}" for r in table("2024_Gaz_zcta_national.txt")]
towns = {}
for r in table("2024_Gaz_place_national.txt"):
    name = r["NAME"]
    while KIND.search(name):
        name = KIND.sub("", name)
    name = re.sub(r"[-/](?:Davidson|Fayette|Jefferson County|Clarke County|Richmond County|Bibb County).*$", "", name)  # Nashville, Lexington...
    key = (r["USPS"], re.sub(r"[^a-z0-9]+", " ", name.lower().replace("'", "")).strip())
    if key not in towns or float(r["ALAND"]) > towns[key][0]:  # two places of one name: the larger
        towns[key] = (float(r["ALAND"]), f"{key[0]} {key[1]}\t{float(r['INTPTLAT']):.2f}\t{float(r['INTPTLONG']):.2f}")
rows += [t for _, t in towns.values()]
with gzip.GzipFile(out / "geo.tsv.gz", "wb", 9, mtime=0) as f:
    f.write("\n".join(rows).encode())

# ---- outlines: a small shapefile reader, then Douglas-Peucker to about 3 km
dbf = (src / "cb_2023_us_state_20m.dbf").read_bytes()
n, start, size = struct.unpack("<IHH", dbf[4:12])
fields, at = [], 1
for i in range(32, start - 1, 32):
    fields.append((dbf[i:i + 11].split(b"\0")[0].decode(), at, dbf[i + 16]))
    at += dbf[i + 16]
col = {f: (a, w) for f, a, w in fields}
codes = [dbf[start + i * size + col["STUSPS"][0]:][:2].decode() for i in range(n)]


def thin(pts, tol):
    if len(pts) < 3:
        return pts
    (x0, y0), (x1, y1) = pts[0], pts[-1]
    dx, dy = x1 - x0, y1 - y0
    length = (dx * dx + dy * dy) ** .5
    far, k = max(((abs(dy * (x - x0) - dx * (y - y0)) / length if length else ((x - x0) ** 2 + (y - y0) ** 2) ** .5), i) for i, (x, y) in enumerate(pts[1:-1], 1))
    return thin(pts[:k + 1], tol)[:-1] + thin(pts[k:], tol) if far > tol else [pts[0], pts[-1]]


shp, at, shapes = (src / "cb_2023_us_state_20m.shp").read_bytes(), 100, {}
for code in codes:
    length = struct.unpack(">I", shp[at + 4:at + 8])[0] * 2
    rec = shp[at + 8:at + 8 + length]
    at += 8 + length
    parts, points = struct.unpack("<II", rec[36:44])
    starts = [*struct.unpack(f"<{parts}I", rec[44:44 + 4 * parts]), points]
    xy = struct.unpack(f"<{points * 2}d", rec[44 + 4 * parts:44 + 4 * parts + points * 16])
    rings = []
    for a, b in zip(starts, starts[1:]):
        ring = [(xy[2 * i], xy[2 * i + 1]) for i in range(a, b)]
        half = len(ring) // 2  # a ring starts where it ends, so it is thinned in two halves
        ring = thin(ring[:half + 1], .03)[:-1] + thin(ring[half:], .03)
        if len(ring) > 3:
            rings.append([v for x, y in ring for v in (round(x, 2), round(y, 2))])
    shapes[code] = rings
(out / "static" / "states.json").write_text(json.dumps(dict(sorted(shapes.items())), separators=(",", ":")))
