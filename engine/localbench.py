"""Measure local models on field accuracy, citation accuracy and time.

    python -m engine.localbench qwen3:4b qwen3:1.7b

Documents: the four MADE-UP demonstration papers, plus papers whose facts a reviewer has confirmed on the review
screen. "cold" is the first reading with an empty cache; "cached" is the same call again.
"""
import json
import sys
import tempfile
from pathlib import Path

from . import ROOT, demo, extraction, local
from .storage import Store

DEMO_TRUTH = [  # (paper, field, value, line the quote should come from)
    (0, "prescription", "yes", 1), (1, "prior_permission", "yes", 1), (1, "approval_date", "2025-02-20", 1),
    (2, "prior_permission", "no", 1), (3, "purchase_date", "2025-03-05", 0), (3, "invoice_amount", "28500", 1)]


def plain(field: str, value: str) -> str:
    if field in local.YES_NO:
        return "no" if value in ("no", "not_met") else "yes"
    return value


def documents(folder: Path) -> list:
    """(source, pdf path, pages, {(field, value): (quote, page)})"""
    found = []
    for i, (_, lines) in enumerate(demo.PAPERS):
        path = folder / f"demo{i}.pdf"
        path.write_bytes(demo.make_pdf([demo.BANNER, *lines]))
        found.append(("made-up", path, [1], {(f, v): (lines[n], 1) for paper, f, v, n in DEMO_TRUTH if paper == i}))
    confirmed: dict = {}
    for e in Store().find("example"):
        if not e["synthetic"] and e["claim"] and e["document_sha256"] and e["claim"]["topic"] in local.KINDS["reimbursement"]:
            key = (e["claim"]["topic"], plain(e["claim"]["topic"], e["claim"]["value"]))
            confirmed.setdefault(e["document_sha256"], {})[key] = (e["quote"], e["page"])
    for sha, facts in confirmed.items():
        path = ROOT / "data" / "documents" / f"{sha}.pdf"
        if path.exists():
            found.append(("confirmed", path, sorted({p for _, p in facts.values()}), facts))
    return found


def measure(model: str, folder: Path) -> dict:
    store = Store(str(folder / f"{model.replace(':', '_')}.db"))
    totals: dict = {}
    for source, path, pages, truth in documents(folder):
        t = totals.setdefault(source, {"documents": 0, "expected": 0, "fields_right": 0, "returned": 0, "citations_right": 0,
                                       "read_ms": 0, "model_ms": 0, "cached_ms": 0, "failed": 0})
        sha = f"{path.stem}-{path.stat().st_size}"
        began = local.clock()
        read = local.read_pages(store, path, sha, pages)
        middle = local.clock()
        try:
            facts, _ = local.specialist(store, sha, pages, "", read["blocks"], model)
        except (extraction.Unavailable, extraction.LeakRisk) as exc:
            print(f"  {path.name}: {exc}")
            t["failed"] += 1
            t["expected"] += len(truth)
            t["documents"] += 1
            continue
        end = local.clock()
        local.read_pages(store, path, sha, pages)
        local.specialist(store, sha, pages, "", read["blocks"], model)
        got = {}
        for fact in facts:
            got.setdefault((fact["field"], plain(fact["field"], fact["value"])), []).append(fact)
        right = [k for k in truth if k in got]
        cited = [k for k in right if any(f["verified"] and f["page"] == truth[k][1]
                 and extraction.normalise(truth[k][0]) in extraction.normalise(f["quote"]) for f in got[k])]
        for key, value in (("documents", 1), ("expected", len(truth)), ("fields_right", len(right)), ("returned", len(got)),
                           ("citations_right", len(cited)), ("read_ms", round((middle - began) * 1000)),
                           ("model_ms", round((end - middle) * 1000)), ("cached_ms", round((local.clock() - end) * 1000))):
            t[key] += value
    return totals


if __name__ == "__main__":
    report = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name in sys.argv[1:] or [local.model_name()]:
            print(name)
            report[name] = measure(name, Path(tmp))
            print(json.dumps(report[name], indent=2))
    (ROOT / "data" / "localbench.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
