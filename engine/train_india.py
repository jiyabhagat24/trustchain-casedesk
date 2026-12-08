"""Continue training the US appeals model on Indian data, and test whether that helps.

Data: the Indian Ombudsman awards (train_appeals) plus Indian cases in data/ whose real outcome is
source-verified and mapped. Rules are not here: a rule has no outcome to learn from; OPA applies them.
Those cases are only ever trained on, never tested on, so afterwards they are no longer unseen for this model.
Run:  python -m engine.train_india          (CPU, under an hour)
      python -m engine.train_india --check  (data rules only)
"""
import json
import sys
from datetime import date

from transformers import AutoModelForSequenceClassification, AutoTokenizer

from . import ROOT
from .train_appeals import FOLDS, TOKENS, folds, load_rows, predict, score, train
from .train_us import OUT as US

OUT = ROOT / ".hf" / "india-model"
RELIEF = {"APPROVE": 1, "CONSIDER_EXCEPTION": 1, "DENY": 0}
EPOCHS = 2


def load_cases():
    """(case_id, text, label). Text comes from the case input only; the answer file gives just the label."""
    out = []
    for path in sorted((ROOT / "data" / "answer_key").glob("*.json")):
        key = json.loads(path.read_text(encoding="utf-8"))
        if key["verification"] != "source_verified" or key["label_status"] != "MAPPED" or key["synthetic"]:
            continue
        case = json.loads((ROOT / "data" / "cases" / path.name).read_text(encoding="utf-8"))
        text = " ".join(e["text"] for e in case["evidence"])
        out.append((key["case_id"], text, RELIEF[key["normalized_label"]]))
    return out


def main():
    rows, cases = load_rows(), load_cases()
    fold = folds(rows)
    extra_x, extra_y = [c[1] for c in cases], [c[2] for c in cases]
    print(len(rows), "Indian awards plus", len(cases), "verified Indian case(s):", [c[0] for c in cases])
    if "--check" in sys.argv:
        assert cases and all(c[1] and c[2] in (0, 1) for c in cases)
        assert not set(extra_x) & set(rows.ground_span)
        print("data checks passed")
        return
    tok = AutoTokenizer.from_pretrained(US)
    y = rows.label.tolist()
    us = AutoModelForSequenceClassification.from_pretrained(US).eval()
    before = score(y, predict(us, tok, rows.ground_span.tolist(), tokens=TOKENS))
    print("US model on Indian awards, no Indian training:", before, flush=True)
    del us
    prob = [0.0] * len(rows)
    for k in range(FOLDS):
        tr, te = rows[fold != k], rows[fold == k]
        print(f"round {k + 1}/{FOLDS}: train {len(tr) + len(cases)}, test {len(te)}", flush=True)
        model = train(tok, tr.ground_span.tolist() + extra_x, tr.label.tolist() + extra_y, epochs=EPOCHS, base=US)
        for i, v in zip(te.index, predict(model, tok, te.ground_span.tolist())):
            prob[i] = v
        print("  round result", score(te.label.tolist(), [prob[i] for i in te.index]), flush=True)
    report = {
        "trained_on": date.today().isoformat(),
        "base_model": "the US appeals model (InLegalBERT, MIT)",
        "data": "US appeals, then Indian Ombudsman awards (Kaggle ash1706rai) and verified Indian cases",
        "cases_used_for_training": [c[0] for c in cases],
        "us_model_on_indian_awards_before": before,
        "test": score(y, prob),
        "always_guess_commoner": round(max(sum(y), len(y) - sum(y)) / len(y), 3),
    }
    print(json.dumps(report, indent=2), flush=True)
    final = train(tok, rows.ground_span.tolist() + extra_x, y + extra_y, epochs=EPOCHS, base=US)
    final.save_pretrained(OUT); tok.save_pretrained(OUT)
    (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("saved", OUT)


if __name__ == "__main__":
    main()
