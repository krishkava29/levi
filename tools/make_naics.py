"""Builds levi/naics.tsv from two public Census files (needed only when Census publishes new ones). See the end for where they are.

    python tools/make_naics.py <2-6 digit_2017_Codes.xlsx> <us_state_6digitnaics_2017.txt> levi/naics.tsv
"""
import csv
import sys
import xml.etree.ElementTree as ET
import zipfile

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def titles(path):
    z = zipfile.ZipFile(path)
    texts = ["".join(t.text or "" for t in si.iter(NS + "t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
    for row in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(NS + "row"):
        cells = {c.get("r").rstrip("0123456789"): (c.find(NS + "v").text if c.find(NS + "v") is not None else "") if c.get("t") != "s"
                 else texts[int(c.find(NS + "v").text)] for c in row}
        code, title = (cells.get("B") or "").strip(), " ".join((cells.get("C") or "").split())
        if code[:2].isdigit() and title:
            yield code, title


def ratios(path):
    out = {}
    with open(path, encoding="latin-1", newline="") as f:
        for r in csv.DictReader(f):
            if r["STATE"] == "00" and r["ENTRSIZE"] in ("05", "06", "07"):  # firms under 20, 20-99 and 100-499 people
                pay, got = float(r["PAYR"] or 0), float(r["RCPT"] or 0)
                hidden = "D" in (r["PAYRFL_N"], r["RCPTFL_N"]) or "S" in (r["PAYRFL_N"], r["RCPTFL_N"])
                out.setdefault(r["NAICS"], {})[r["ENTRSIZE"]] = (f"{got / pay:.2f}" if pay and got and not hidden else "", r["FIRM"])
    return out


if __name__ == "__main__":
    book, stats, dest = sys.argv[1:]
    known = ratios(stats)
    with open(dest, "w", encoding="utf-8") as f:
        f.write("code\ttitle\tunder20\tto99\tto499\tfirms20to499\n")
        for code, title in titles(book):
            r = known.get(code, {})
            f.write("\t".join([code, title.rstrip("T").strip() if title.endswith("T") else title] + [r.get(s, ("", 0))[0] for s in ("05", "06", "07")]
                              + [str(sum(int(r[s][1] or 0) for s in ("06", "07") if s in r) or "")]) + "\n")

# https://www.census.gov/naics/2017NAICS/2-6%20digit_2017_Codes.xlsx
# https://www2.census.gov/programs-surveys/susb/datasets/2017/us_state_6digitnaics_2017.txt  (Statistics of U.S. Businesses)
