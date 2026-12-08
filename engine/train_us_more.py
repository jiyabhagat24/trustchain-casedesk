"""Keep training the US appeals model on cases it has not used yet, in saved steps of 4,000.

Run:  python -m engine.train_us_more          (CPU, about 40 minutes per step; safe to stop between steps)
      python -m engine.train_us_more --check  (data rules only)
Each step saves the model and scores it on the same 2,000 test cases as train_us.
"""
import json
import sys
from datetime import date

from transformers import AutoTokenizer

from .train_appeals import predict, score, train
from .train_us import N_TEST, N_TRAIN, OUT as FIRST, ROOT, TOKENS, load_split

OUT = ROOT / ".hf" / "us-appeals-model-more"
STEPS, STEP = 4, 4000


def main():
    tr, te = load_split("train"), load_split("test")
    tr = tr[~tr.text.isin(te.text)]
    used = tr.sample(N_TRAIN, random_state=7)  # exactly what train_us learned from
    more = tr.drop(used.index).sample(STEPS * STEP, random_state=11)
    te = te.sample(N_TEST, random_state=7)
    if "--check" in sys.argv:
        assert not set(more.text) & set(used.text) and not set(more.text) & set(te.text)
        assert more.text.is_unique
        print("data checks passed:", len(more), "new training cases,", len(te), "test cases")
        return
    tok = AutoTokenizer.from_pretrained(FIRST)
    base, y, history = FIRST, te.label.tolist(), []
    for k in range(STEPS):
        part = more.iloc[k * STEP:(k + 1) * STEP]
        total = N_TRAIN + (k + 1) * STEP
        print(f"step {k + 1}/{STEPS}: up to {total} cases", flush=True)
        model = train(tok, part.text.tolist(), part.label.tolist(), epochs=1, tokens=TOKENS, base=base)
        result = score(y, predict(model, tok, te.text.tolist(), tokens=TOKENS))
        history.append({"cases_learned": total, **result})
        print("  result", result, flush=True)
        first = json.loads((FIRST / "report.json").read_text(encoding="utf-8"))
        report = {**first, "trained_on": date.today().isoformat(), "train_n": total, "test": result, "history": history}
        model.save_pretrained(OUT); tok.save_pretrained(OUT)
        (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        base = OUT
    print("saved", OUT)


if __name__ == "__main__":
    main()
