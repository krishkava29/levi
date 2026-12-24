"""Franchise Disclosure Document reader. Zero tokens.

A US franchisor must publish an FDD every year, and it is the one place a small private company's real numbers
are public: outlet counts and closures (Item 20) and the franchisor's own financial statements (Item 21).
Levi reads both with rules, not an AI model, cross-checks them, and says what it could not read.

Item 19 (what a franchisee's unit sells) has no standard layout and no safe automatic reading, so Levi
quotes its lines for a person to read and takes the unit figure only from --auv.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

NUM = r"\(?[+\-–−]?\s?\d[\d,]*\)?"
MONEY = r"\$?\s*(\(?-?\d{1,3}(?:,\d{3})+(?:\.\d\d)?\)?|\(?-?\d{4,}(?:\.\d\d)?\)?)"
STATEMENT = re.compile(r"^\s*(?:consolidated\s+|combined\s+)?statements?\s+of\s+(?:consolidated\s+)?"
                       r"(?:operations|income|comprehensive\s+income|earnings|profit)\b", re.I)


class FDDError(ValueError):
    pass


def read_document(path: str | Path) -> str:
    p = Path(path)
    head = p.read_bytes()[:5]
    if head != b"%PDF-":
        if p.suffix.lower() == ".txt":
            return p.read_text(errors="replace")
        raise FDDError(f"{p.name} is not a PDF or a .txt file")
    if not shutil.which("pdftotext"):
        raise FDDError("reading PDFs needs pdftotext: `brew install poppler` or `apt install poppler-utils` "
                       "(or convert the file to .txt yourself)")
    r = subprocess.run(["pdftotext", "-layout", str(p), "-"], capture_output=True, timeout=180)
    text = r.stdout.decode("utf-8", "replace")
    if len(text.strip()) < 2000:
        raise FDDError(f"{p.name} has no readable text; it is probably a scan and needs OCR first")
    return text


def fetch(http, url: str) -> str:
    with tempfile.TemporaryDirectory(prefix="levi-fdd-") as td:
        dest = Path(td, "fdd.pdf")
        if not http.download(url, dest):
            raise FDDError(f"could not download {url} (blocked by the site, too large, or offline); "
                           "save the file yourself and pass its path")
        return read_document(dest)


def _int(s: str) -> int:
    neg = s.strip().startswith("(") or bool(re.search(r"[-–−]", s))
    n = int(re.sub(r"\D", "", s))
    return -n if neg else n


def _money(s: str) -> float:
    neg = "(" in s or "-" in s
    n = float(re.sub(r"[^\d.]", "", s))
    return -n if neg else n


def _year_rows(lines: list[str], n: int) -> list[tuple]:
    """Rows shaped 'anything 2024 <n integers>'."""
    pat = re.compile(r"\b(20\d\d)((?:\s+" + NUM + r"){" + str(n) + r"})\s*\*?\s*$")
    out = []
    for ln in lines:
        m = pat.search(ln)
        if m:
            out.append((int(m.group(1)), *(_int(x) for x in re.findall(NUM, m.group(2)))))
    return out


def outlets(text: str) -> tuple[dict, list[str]]:
    """Item 20, tables 1 and 3."""
    lines, warn = text.splitlines(), []
    out: dict = {}
    for i in (i for i, ln in enumerate(lines) if re.search(r"system[\s-]?wide\s+outlet\s+summary", ln, re.I)):
        end = next((j for j in range(i + 1, min(i + 70, len(lines)))
                    if re.search(r"\btable\s*(?:no\.?)?\s*2\b|transfers?\s+of\s+", lines[j], re.I)), i + 70)
        rows = _year_rows(lines[i:end], 3)
        years = sorted({r[0] for r in rows})
        # The labels wrap and drift between rows, but the order is fixed by regulation:
        # franchised, company-owned, total - each listing the same years.
        if len(years) >= 2 and [r[0] for r in rows] == years * 3:
            k = len(years)
            for name, block in zip(("franchised", "company", "total"), (rows[:k], rows[k:2 * k], rows[2 * k:])):
                out[name] = {y: {"start": s, "end": e} for y, s, e, _ in block}
            y = years[-1]
            if out["franchised"][y]["end"] + out["company"][y]["end"] != out["total"][y]["end"]:
                warn.append(f"Item 20: franchised plus company outlets do not add up to the stated {y} total")
            for a, b in zip(years, years[1:]):
                if out["total"][a]["end"] != out["total"][b]["start"]:
                    warn.append(f"Item 20: the {a} closing count does not match the {b} opening count")
            break
    if not out:
        return {}, ["Item 20: could not read the outlet summary table"]

    heads = [i for i, ln in enumerate(lines) if re.search(r"status\s+of\s+franchised?\w*\s+(?:outlets|hotels|\w+)", ln, re.I)]
    for i in heads:
        end = next((j for j in range(i + 1, len(lines))
                    if re.search(r"status\s+of\s+company|\btable\s*(?:no\.?)?\s*4\b|^\s*item\s+21\b", lines[j], re.I)), len(lines))
        rows = _year_rows(lines[i:end], 7)
        k = len(out["franchised"])
        if len(rows) >= k and [r[0] for r in rows[-k:]] == sorted(out["franchised"]):
            y, start, opened, term, nonren, reacq, ceased, last = rows[-1]
            if last == out["franchised"][y]["end"]:
                out["latest_year"] = {"year": y, "opened": opened, "terminated": term, "not_renewed": nonren,
                                      "reacquired": reacq, "ceased_other": ceased,
                                      "closure_rate": round((term + nonren + ceased) / start, 3) if start else None}
            else:
                warn.append("Item 20: the franchised-outlet status table does not match the summary table; openings skipped")
            break
    if "latest_year" not in out and not any("status table" in w for w in warn):
        warn.append("Item 20: could not read openings and closures by year")
    return out, warn


def statements(text: str) -> tuple[dict, list[str]]:
    """Item 21: the franchisor's own annual income statement."""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if not STATEMENT.match(ln):
            continue
        block = lines[i:i + 70]
        head = " ".join(block[:12])
        if not re.search(r"\byears?\s+ended\b|\bfiscal\s+years?\b", head, re.I):
            continue  # a quarter, or a line in the table of contents
        scale = 1000 if re.search(r"in\s+thousands", head, re.I) else 1_000_000 if re.search(r"in\s+millions", head, re.I) else 1
        got: dict = {}
        for key, pat in (("revenue", r"^\s*(?:total\s+(?:net\s+|operating\s+)?revenues?|(?:net\s+)?revenues?,?\s+(?:total|net))\b"),
                         ("net_income", r"^\s*net\s+(?:income|loss|\(loss\)|earnings)[^\d$(]*(?:\(loss\)|\(income\))?")):
            for b in block:
                m = re.match(pat, b, re.I)
                nums = re.findall(r"\(?-?\d[\d,]*(?:\.\d\d)?\)?", b[m.end():]) if m else []
                if nums:
                    got[key] = [_money(x) * scale for x in nums[:3]]
                    if re.match(r"^\s*net\s+loss\b", b, re.I):  # 'NET LOSS 1,960,544' is a loss with or without brackets
                        got[key][0] = -abs(got[key][0])
                    break
        if "revenue" not in got:
            continue
        year = re.search(r"\b(20\d\d)\b", head)
        before = " ".join(lines[max(0, i - 80):i])
        rev, net = got["revenue"], got.get("net_income")
        return ({"revenue": rev[0], "prior_revenue": rev[1] if len(rev) > 1 else None,
                 "net_income": net[0] if net else None, "year": int(year.group(1)) if year else None,
                 # claimed only when an auditor's report sits in front of the statement
                 "audited": bool(re.search(r"independent\s+auditor|we\s+have\s+audited", " ".join(lines[max(0, i - 260):i]), re.I))
                 and not re.search(r"unaudited|without\s+an\s+audit", before + head, re.I),
                 "where": "Item 21 income statement"}, [])
    m = re.search(r"total\s+revenues?\s+(?:during|for|in)\s+our\s+(?:last|most\s+recent)[^$.]{0,80}(?:was|were|of)\s+" + MONEY,
                  text, re.I)
    if m:
        return ({"revenue": _money(m.group(1)), "prior_revenue": None, "net_income": None, "year": None,
                 "audited": False, "where": "Item 8 sentence"}, ["Item 21: no readable income statement; revenue taken from Item 8"])
    return {}, ["Item 21: no readable income statement (often a scanned page): open the exhibit"]


def item19_lines(text: str, limit: int = 8) -> list[str]:
    starts = [m.start() for m in re.finditer(r"(?im)^\s*item\s+19\b", text)]
    for s in reversed(starts):  # the last match is the item itself, earlier ones are the contents page
        e = re.search(r"(?im)^\s*item\s+20\b", text[s + 50:])
        body = text[s:s + 50 + e.start()] if e else ""
        hits = [re.sub(r"\s+", " ", ln).strip() for ln in body.splitlines()
                if re.search(MONEY.replace(r"\$?", r"\$"), ln)]
        if hits:
            return hits[:limit]
    return []


def parse(text: str) -> dict:
    if len(re.findall(r"disclosure\s+document", text, re.I)) < 3:
        raise FDDError("this does not look like a franchise disclosure document")
    iss = re.search(r"issuance\s+date(?:\s+of\s+this\s+(?:franchise\s+)?disclosure\s+document)?\s*(?:is)?\s*:?\s*([A-Z][a-z]+\s+\d{1,2},\s+20\d\d)",
                    text, re.I)
    out, w1 = outlets(text)
    fin, w2 = statements(text)
    warn = w1 + w2
    issued = iss.group(1).title() if iss else None
    if issued and fin.get("year") and int(issued[-4:]) - fin["year"] > 1:
        warn.append(f"statements cover {fin['year']} but the document was issued in {issued[-4:]}: look for a newer filing")
    return {"issued": issued, "outlets": out, "financials": fin, "item19_lines": item19_lines(text), "warnings": warn}


def apply(levi, cid: int, doc: dict, source: str, auv: float | None = None) -> None:
    """Put the filing's figures on record. They outrank every estimate because they are the company's own."""
    row, fin, out = levi.db.company(cid), doc["financials"], doc["outlets"]
    f: dict = {}
    if fin.get("revenue"):
        f |= {"revenue_reported_usd": fin["revenue"], "revenue_source_url": source}
        if fin.get("prior_revenue"):
            f["growth_rate_estimate"] = round(fin["revenue"] / fin["prior_revenue"] - 1, 3)
    if out.get("total"):
        y = max(out["total"])
        f["units_or_locations"] = out["total"][y]["end"]
    if out.get("latest_year"):
        f["new_locations_or_doors_12m"] = out["latest_year"]["opened"]
    if auv:
        f["auv_usd"] = auv
    levi.db.upsert_company({"name": row["name"], "model": "franchisor"})
    levi._apply_facts(cid, f, source="fdd")
    levi.db.snap(cid, "_fdd", None, raw=doc | {"source": source}, source="fdd")
    levi.db.add_event(cid, "fdd", f"Franchise disclosure document issued {doc['issued'] or 'date not found'}",
                      source if source.startswith("http") else None, key=source)
    levi.score_company(cid)
