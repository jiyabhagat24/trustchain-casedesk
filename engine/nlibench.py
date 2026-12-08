"""Compare the small contradiction model (engine/nli.py) with the local conflict note (local.conflict_notes) on case files.

Pairs: two passages in one case tagged with the same topic. The label is whether their tagged values differ, which is
what makes the app call the conflict specialist. It is a proxy: differing values do not always mean a real disagreement.
The report keeps ids, topics and scores, never passage text.

Run:  python -m engine.nlibench           (small model only, seconds)
      python -m engine.nlibench --qwen    (also asks the local Ollama model with the app's own prompt; minutes per pair)
"""
import json
import statistics
import sys
import time
from itertools import combinations

from . import ROOT, decision, local, nli

OUT = ROOT / "data" / "nli-report.json"
THRESHOLD = 0.5


def pairs(cases):
    for case in cases:
        by = {}
        for e in case.evidence:
            if e.claim:
                by.setdefault(e.claim.topic, []).append(e)
        for topic, passages in by.items():
            for a, b in combinations(passages, 2):
                yield case.case_id, topic, a, b, a.claim.value != b.claim.value


def timed(make):
    began = time.perf_counter()
    value = make()
    return value, round((time.perf_counter() - began) * 1000)


def share(rows, key):
    rows = [r for r in rows if r.get(key) is not None]
    return {"right": sum(r[key] == r["values_differ"] for r in rows), "total": len(rows)}


def run(with_qwen: bool) -> dict:
    if not nli.available():
        sys.exit("The small model is not downloaded. Run: python -m engine.nli --download")
    rows = []
    for case_id, topic, a, b, differ in pairs(decision.list_cases()):
        score, ms = timed(lambda: nli.contradiction(a.text[:600], b.text[:600]))
        row = {"case_id": case_id, "topic": topic, "evidence": [a.id, b.id], "values_differ": differ,
               "nli_score": round(score, 3), "nli_says": score >= THRESHOLD, "nli_ms": ms}
        if with_qwen:
            text = f"Field: {topic}\n" + "\n".join(f"Passage {e.id}: {e.text[:600]}" for e in (a, b))
            try:
                verdict, row["qwen_ms"] = timed(lambda: local.ask(local.CONFLICT, text, local.Verdict))
                row["qwen_says"] = verdict.really_disagree
            except Exception as exc:  # Ollama stopped or a bad reply: keep the small-model result
                row["qwen_error"] = type(exc).__name__
        rows.append(row)
        print(case_id, topic, row.get("nli_says"), row.get("qwen_says"), flush=True)
    both = [r for r in rows if r.get("qwen_says") is not None]
    report = {"model": nli.MODEL, "revision": nli.REVISION, "threshold": THRESHOLD, "pairs": len(rows),
              "values_differ": sum(r["values_differ"] for r in rows),
              "nli_matches_label": share(rows, "nli_says"), "qwen_matches_label": share(rows, "qwen_says"),
              "nli_agrees_with_qwen": {"right": sum(r["nli_says"] == r["qwen_says"] for r in both), "total": len(both)},
              "median_ms": {"nli": statistics.median([r["nli_ms"] for r in rows]) if rows else None,
                            "qwen": statistics.median([r["qwen_ms"] for r in both]) if both else None},
              "rows": rows}
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    summary = run("--qwen" in sys.argv)
    print({k: v for k, v in summary.items() if k != "rows"})
