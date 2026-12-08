"""Public final orders of the Chief Commissioner for Persons with Disabilities (ccpd.nic.in), for training only.

Step 1, index:     python -m engine.ccpd index      (one request per listing page, 2 s apart)
Step 2, download:  python -m engine.ccpd download   (every decided order, 2 s apart, kept in data/ccpd/pdf)
Step 3, text:      python -m engine.ccpd text       (both sides' arguments and the ruling, kept apart)
Step 4, label:     python -m engine.ccpd label      (local Ollama model reads only the ruling; resumes)
Orders already in the held-out test or the real cases are never kept, so those tests stay unseen.
"""
import json
import re
import sys
import time
from typing import Literal

import httpx
from pydantic import BaseModel

from . import ROOT, local
from .extraction import RULING_PHRASES

FOLDER = ROOT / "data" / "ccpd"
INDEX = FOLDER / "index.json"
SITE = "https://ccpd.nic.in/"
YEARS = [f"orders-{y}" for y in (2014, *range(2016, 2025))]
MONTHS = "january february march april may june july august september october november december".split()
CLIENT = httpx.Client(timeout=60, follow_redirects=True, headers={"User-Agent": "assistive-ai research prototype (local, non-commercial)"})
# ponytail: topic keywords; an order about a device described only in its PDF is missed
RELEVANT = re.compile(r"aid|appliance|device|wheel ?chair|tricycle|scooter|hearing|cochlear|implant|prosthe|orthos|callip|"
                      r"artificial limb|braille|spectacle|reimburs|medical|treatment|surgery|hospital|cghs|echs|adip|"
                      r"therapy|rehabilit|assistive|equipment|insurance", re.I)


def listing_pages():
    html = CLIENT.get(SITE + "orders-2024/").text
    found = set(re.findall(r'href="https://ccpd\.nic\.in/([a-z\-]*-20\d\d-orders)/"', html))
    found.add("janyary-2026-orders")  # the site's own spelling
    return YEARS + sorted(found)


def rows(page: str) -> list:
    html = CLIENT.get(SITE + page + "/").text
    if page in YEARS:  # before 2025: a few PDFs per year, several orders each, split later by "Case No"
        return [{"number": None, "cells": [], "pdf": url, "page": page}
                for url in sorted(set(re.findall(r'href="(https://cdnbbsr[^"]+\.pdf)"', html, re.I)))]
    out = []
    for row in re.findall(r"<tr.*?</tr>", html, re.S):
        cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<td.*?</td>", row, re.S)]
        pdf = re.search(r'href="(https://[^"]+\.pdf)"', row, re.I)
        number = next((c for c in cells if re.fullmatch(r"\d+/\d+/\d{4}", c)), None)
        if pdf and number:
            out.append({"number": number, "cells": cells, "pdf": pdf.group(1), "page": page})
    return out


def excluded() -> set:
    """Case numbers of every order the app is already tested on."""
    held = [json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "data" / "heldout").glob("H-*.json")]
    numbers = {h["number"] for h in held}
    for path in (ROOT / "data" / "cases").glob("*.json"):
        numbers.add(json.loads(path.read_text(encoding="utf-8")).get("case_number"))
        numbers |= {f"{m}/" for m in re.findall(r"\d{4,6}", path.stem)}  # e.g. CCPD-10711 -> 10711/...
    # any file opened under the same serial number counts as the same case
    numbers |= {n.split("/")[0] + "/" for n in numbers if n and re.match(r"\d{4,6}/", n)}
    numbers.discard(None)
    return numbers


def is_excluded(number: str, numbers: set) -> bool:
    return number in numbers or any(number.startswith(n) for n in numbers if n.endswith("/"))


def index():
    FOLDER.mkdir(parents=True, exist_ok=True)
    found, skip = {}, excluded()
    for page in listing_pages():
        time.sleep(2)
        try:
            listed = rows(page)
        except httpx.HTTPError as exc:
            print(page, "failed:", exc)
            continue
        for row in listed:
            if not row["number"] or not is_excluded(row["number"], skip):
                found.setdefault(row["pdf"], {**row, "relevant": bool(RELEVANT.search(" ".join(row["cells"])))})
        print(page, len(listed), flush=True)
    INDEX.write_text(json.dumps(list(found.values()), indent=1, ensure_ascii=False), encoding="utf-8")
    print(len(found), "orders,", sum(r["relevant"] for r in found.values()), "relevant")


def decided(row: dict) -> bool:
    """Heard and ruled on. A case "resolved before the hearing" has no winner; the pre-2025 files are mostly scans."""
    return bool(row["number"]) and "resolved" not in row["cells"][5].lower()


def download():
    folder = FOLDER / "pdf"
    folder.mkdir(parents=True, exist_ok=True)
    listed = json.loads(INDEX.read_text(encoding="utf-8"))
    for row in filter(decided, listed):
        path = folder / row["pdf"].rsplit("/", 1)[1]
        if path.exists():
            continue
        time.sleep(2)
        try:
            content = CLIENT.get(row["pdf"]).raise_for_status().content
        except httpx.HTTPError as exc:
            print(row["number"], "failed:", exc, flush=True)
            continue
        if not content.startswith(b"%PDF"):  # an error page is not an order
            print(row["number"], "failed: not a PDF", flush=True)
            continue
        path.write_bytes(content)
        print(row["number"], path.name, flush=True)


# the first heading after the written arguments; from here on the Commissioner is speaking
HEADING = re.compile(r"^[ \t]*(?:\d{1,2}[.)]?|[IVX]+\.)?[ \t]*(?:(?:record|proceedings?|summary|details?)\b[^\n]{0,25}\bhearing|hearing|"
                     r"observations?|recommendations?|findings?|analysis|conclusions?|decision|order|directions?)"
                     r"(?:[ \t]*(?:and|&|/|of the|\(?[ivx\d]+\)?)[^\n]{0,40})?[ \t]*[:\-–.]*[ \t]*$", re.I | re.M)
START = re.compile(r"^[ \t]*(?:1[.)]?[ \t]*)?(?:gist|brief|facts|complaint)\b[^\n]*$", re.I | re.M)
# repeated at every page break, with the office's phone and email
LETTERHEAD = re.compile(r"court of (?:the )?chief commissioner for|/ ?department of empowerment|/ ?ministry of social justice|"
                        r"/ ?government of india|bhawan, g-2|2089(?:2364|2275)|case no. ccpd/|ccpd@nic|please quote the above|\bI/\d+/20\d\d", re.I)
# the court's own earlier views, quoted inside the arguments
EARLIER_VIEW = re.compile(r"\bth(?:e|is) court (?:observed|noted|advised|recommended|directed)\b", re.I)


def split_order(whole: str):
    """(arguments, ruling), or None when the two cannot be told apart safely."""
    whole = whole.replace(chr(0xFFFE), "").replace(chr(0xAD), "")  # line-break hyphens
    whole = "\n".join(line for line in whole.splitlines() if not LETTERHEAD.search(line))
    start = START.search(whole)
    cut = HEADING.search(whole, start.end()) if start else None
    if not cut:
        return None
    before = " ".join(whole[start.end():cut.start()].split())
    if len(before) < 300 or EARLIER_VIEW.search(before) or any(phrase in before.lower() for phrase in RULING_PHRASES):
        return None
    return before, whole[cut.start():].strip()


def text():
    import pypdfium2
    out, skip, seen = [], excluded(), set()
    dropped = {"scan": 0, "no safe split": 0, "test case": 0, "same text": 0}  # a joint order is listed once per complainant
    for row in json.loads(INDEX.read_text(encoding="utf-8")):
        path = FOLDER / "pdf" / row["pdf"].rsplit("/", 1)[1]
        if not decided(row) or not path.exists():  # ponytail: old multi-order scans left out; OCR them if more data is needed
            continue
        pdf = pypdfium2.PdfDocument(path)
        whole = "\n".join(page.get_textpage().get_text_range() for page in pdf)
        parts = split_order(whole)
        reason = ("test case" if is_excluded(row["number"], skip) else "scan" if len(whole) < 800
                  else "no safe split" if not parts else "same text" if parts[0] in seen else None)
        if reason:
            dropped[reason] += 1
            continue
        seen.add(parts[0])
        out.append({"number": row["number"], "relevant": row["relevant"], "before": parts[0], "ruling": parts[1]})
    (FOLDER / "text.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(len(out), "kept, dropped:", dropped)


class Ruling(BaseModel):
    quote: str
    outcome: Literal["APPROVE", "CONSIDER_EXCEPTION", "DENY", "NONE"]


LABEL = """You read the final part of an order by the Commissioner for Persons with Disabilities (India).
First copy the one sentence that decides what the complainant gets. Then choose the outcome:
APPROVE: the relief the complainant asked for is ordered or recommended.
CONSIDER_EXCEPTION: the respondent is only told to consider it, or only part of the relief is given.
DENY: the Commissioner finds no merit, no discrimination or no violation, or gives no relief.
NONE: no decision on the merits: closed because the complainant did not pursue it or withdrew, already resolved, sub judice, or no jurisdiction.
General advice to the respondent, or telling them to file an action taken report, is not relief by itself."""


def label():
    path = FOLDER / "labels.json"
    done = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for row in json.loads((FOLDER / "text.json").read_text(encoding="utf-8")):
        if row["number"] in done:
            continue
        try:
            answer = local.ask(LABEL, row["ruling"][-7000:], Ruling)
        except Exception as exc:  # one bad reply must not stop a run of hours; a rerun retries it
            print(row["number"], "failed:", exc, flush=True)
            continue
        done[row["number"]] = answer.model_dump()
        path.write_text(json.dumps(done, indent=1, ensure_ascii=False), encoding="utf-8")
        print(len(done), row["number"], answer.outcome, flush=True)


if __name__ == "__main__":
    {"index": index, "download": download, "text": text, "label": label}[sys.argv[1]]()
