"""Replay every REAL case in a throwaway database and report counts. Synthetic fixtures are never loaded.

Run (OPA must be running):  python -m engine.evaluate
"""
import os
import tempfile
from collections import Counter
from pathlib import Path

from .audit import audit_decision
from .decision import list_cases, run_decision
from .importer import case_numbers
from .storage import Store

STATUSES = ["match", "mismatch", "referred_for_review", "not_evaluable"]


def evaluate():
    os.environ.pop("INCLUDE_FIXTURES", None)
    rows, seen = [], set()
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(str(Path(tmp) / "eval.db"))
        for case in list_cases():
            numbers = case_numbers(case.case_number)
            if numbers & seen:  # a joint order is one disposal: count it once
                continue
            seen |= numbers
            trace = run_decision(store, case)
            result = audit_decision(store, trace["id"])
            rows.append((case.split, case.case_id, trace["recommendation"], result["published"]["label"], result["status"]))
    return rows


if __name__ == "__main__":
    rows = evaluate()
    for row in rows:
        print("  ".join(f"{v:<20}" for v in row))
    for split in ("development", "blind", "excluded", "test"):
        counts = Counter(r[4] for r in rows if r[0] == split)
        print(f"{split}: " + ", ".join(f"{counts[s]} {s}" for s in STATUSES))
    print("Counts only. The corpus is far too small for accuracy or probability claims.")
