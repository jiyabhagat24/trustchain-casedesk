"""Fine-tune InLegalBERT on US external health-insurance appeals and test on appeals it never saw.

Input: the case background. Output: was the insurer's refusal overturned?
Data: huggingface.co/datasets/Persius/imr-appeals (CC BY-SA 4.0). The reviewer's reasoning column is never read.
Run:  python -m engine.train_us          (CPU, about an hour)
      python -m engine.train_us --check  (data rules only)
"""
import json
import sys
from datetime import date

import pandas as pd
from transformers import AutoTokenizer

from .train_appeals import BASE, ROOT, predict, score, train

DATA = ROOT / ".hf" / "imr-appeals" / "data"
OUT = ROOT / ".hf" / "us-appeals-model"
# sentences left in the background that already announce the result
LEAK = r"(?i)overturn|upheld|uphold|should be reversed|the reviewer (?:found|determined|concluded)"
# ponytail: a sample sized for a laptop CPU; raise N_TRAIN if a GPU appears
N_TRAIN, N_TEST, EPOCHS, TOKENS = 4000, 2000, 2, 192


def load_split(name):
    f = pd.read_parquet(DATA / f"{name}-00000-of-00001.parquet", columns=["text", "decision", "sufficiency_id"])
    f = f[(f.sufficiency_id == 1) & f.decision.isin(["Upheld", "Overturned"]) & ~f.text.str.contains(LEAK)]
    f = f.drop_duplicates("text")
    return f.assign(label=(f.decision == "Overturned").astype(int))


def main():
    tr, te = load_split("train"), load_split("test")
    tr = tr[~tr.text.isin(te.text)]
    print(len(tr), "usable training cases,", len(te), "usable test cases")
    tr, te = tr.sample(N_TRAIN, random_state=7), te.sample(N_TEST, random_state=7)
    if "--check" in sys.argv:
        assert not set(tr.text) & set(te.text) and set(tr.label) == set(te.label) == {0, 1}
        assert not tr.text.str.contains(LEAK).any()
        print("data checks passed; share overturned: train", round(tr.label.mean(), 3), "test", round(te.label.mean(), 3))
        return
    tok = AutoTokenizer.from_pretrained(BASE)
    model = train(tok, tr.text.tolist(), tr.label.tolist(), epochs=EPOCHS, tokens=TOKENS)
    model.save_pretrained(OUT); tok.save_pretrained(OUT)
    y = te.label.tolist()
    report = {
        "trained_on": date.today().isoformat(),
        "base_model": "law-ai/InLegalBERT (MIT)",
        "data": "US external health-insurance appeals, Persius/imr-appeals (CC BY-SA 4.0)",
        "train_n": len(tr),
        "test": score(y, predict(model, tok, te.text.tolist(), tokens=TOKENS)),
        "always_guess_majority": round(sum(t == int(tr.label.mean() >= 0.5) for t in y) / len(y), 3),
    }
    print(json.dumps(report, indent=2), flush=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("saved", OUT)


if __name__ == "__main__":
    main()
