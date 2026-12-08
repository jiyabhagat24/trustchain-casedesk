"""A test on orders that played no part in writing the answer method.

Each file in data/heldout holds only the part of a real order BEFORE its result. labels.json holds the results,
written down before the first run, with a fingerprint of the method. Nothing here is saved to the real history.

Run:  python -m engine.heldout --check   (sends nothing)
      python -m engine.heldout --run     (sends each case's text to the AI service; resumes after a stop)
"""
import hashlib
import json
import sys
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path

from . import ROOT, decision, extraction
from .feedback import score
from .storage import Store

FOLDER = ROOT / "data" / "heldout"
OUT = FOLDER / "report.json"


def fingerprint() -> str:
    text = (ROOT / "engine" / "answer.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def load():
    labels = json.loads((FOLDER / "labels.json").read_text(encoding="utf-8"))
    cases = {name: json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8")) for name, v in labels["results"].items() if v["label"]}
    return labels, cases


def summarise(labels: dict, rows: dict) -> dict:
    truth = {k: v["label"] for k, v in labels["results"].items() if v["label"]}
    done = {k: v for k, v in rows.items() if k in truth}
    answered = [k for k, v in done.items() if v["answer"] != "NEEDS_HUMAN_REVIEW"]
    common = Counter(truth[k] for k in done).most_common(1)
    return {"run_on": date.today().isoformat(), "method": labels["method_fingerprint"], "labelled": len(truth), "run": len(done),
            "all": score(sum(done[k]["answer"] == truth[k] for k in done), len(done)),
            "answered": score(sum(done[k]["answer"] == truth[k] for k in answered), len(answered)),
            "always_guess_common": round(common[0][1] / len(done), 3) if done else None,
            "rows": {k: {**v, "real": truth[k]} for k, v in sorted(done.items())}}


def run():
    from dotenv import load_dotenv  # the web app gets the key the same way, from .env
    load_dotenv(ROOT / ".env")
    labels, cases = load()
    if labels["method_fingerprint"] != fingerprint():
        sys.exit("The answer method changed after these results were written down. This set is no longer a fair test of it.")
    rows = json.loads(OUT.read_text(encoding="utf-8"))["rows"] if OUT.exists() else {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        store = Store(str(Path(folder) / "heldout.db"))
        for name, data in sorted(cases.items()):
            if name in rows:
                continue
            blocks = [{**b, "bbox": [0, 0, 1, 1]} for b in data["blocks"]]
            try:
                found = extraction.openai_extract(extraction.pre_decision(blocks))
                case = extraction.to_case(found, blocks, case_id=name, date="2020-09-01", program_family="disability_complaint",
                                          document={"id": "D1", "title": "Order, pages before the result"})
                answer = decision.run_decision(store, case)["answer"]
            except extraction.LeakRisk as exc:  # the early part reads like a ruling: leave the case out
                print(name, "left out:", exc)
                continue
            except Exception as exc:  # rate limit or network: keep what is done, run again later
                print(name, "stopped:", exc)
                break
            rows[name] = {"answer": answer["label"], "rule": answer["rule_id"]}
            OUT.write_text(json.dumps(summarise(labels, rows), indent=2), encoding="utf-8")
            print(name, answer["label"], flush=True)
    report = summarise(labels, rows)
    print({k: v for k, v in report.items() if k != "rows"})


if __name__ == "__main__":
    if "--run" in sys.argv:
        run()
    else:
        labels, cases = load()
        print(len(cases), "labelled cases;", dict(Counter(labels["results"][k]["label"] for k in cases)))
        print("method unchanged:", labels["method_fingerprint"] == fingerprint())
        for name, data in sorted(cases.items()):
            blocks = [{**b, "bbox": [0, 0, 1, 1]} for b in data["blocks"]]
            try:
                extraction.pre_decision(blocks)
                print(name, "ready,", sum(len(b["text"]) for b in blocks), "characters")
            except extraction.LeakRisk as exc:
                print(name, "would be left out:", exc)
