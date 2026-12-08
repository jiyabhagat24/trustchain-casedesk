"""Fine-tune InLegalBERT on Indian Insurance Ombudsman awards and test it honestly.

Input: the insurer's stated ground for refusing a claim. Output: did the person get relief on appeal?
Data: dataset.zip (Kaggle: ash1706rai/indian-insurance-claim-rejections-and-outcomes, CC BY 4.0 labels).
Run:  python -m engine.train_appeals          (5 test rounds + final model, CPU, takes a while)
      python -m engine.train_appeals --check  (data rules only, no training)
"""
import json
import sys
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / ".hf" / "InLegalBERT"
OUT = ROOT / ".hf" / "appeals-model"
RELIEF = {"allowed", "partly allowed", "ex gratia"}
# sentences that already say how the case ended would let the model cheat
LEAK = r"(?i)dismiss|allowed|directed to pay|is upheld|ex.?gratia|complaint is|hereby"
FOLDS, EPOCHS, BATCH, TOKENS = 5, 3, 16, 96


def load_rows(zpath=ROOT / "dataset.zip"):
    with zipfile.ZipFile(zpath) as z, z.open("awards.csv") as f:
        a = pd.read_csv(f)
    a = a[a.is_repudiation.astype(str).str.lower().isin(["true", "1"])]
    a = a[a.outcome.isin(RELIEF | {"dismissed"}) & a.ground_span.notna()]
    a = a[~a.ground_span.str.contains(LEAK, regex=True)]
    a = a.drop_duplicates("ground_span")
    a = a.assign(label=a.outcome.isin(RELIEF).astype(int))
    return a[["ground_span", "label", "source_pdf", "claim_type"]].reset_index(drop=True)


def folds(rows):
    """Whole source books go to one fold, so near-identical awards never straddle train and test."""
    sizes = rows.source_pdf.value_counts()
    load, where = [0] * FOLDS, {}
    for book, n in sizes.items():
        i = load.index(min(load))
        where[book], load[i] = i, load[i] + n
    return rows.source_pdf.map(where)


def train(tok, texts, labels, epochs=EPOCHS, tokens=TOKENS, base=BASE):
    torch.manual_seed(7)
    model = AutoModelForSequenceClassification.from_pretrained(base, num_labels=2)
    # ponytail: only the top 4 of 12 layers learn; CPU-sized, unfreeze more if a GPU appears
    for name, p in model.bert.named_parameters():
        p.requires_grad = any(f"layer.{i}." in name for i in range(8, 12)) or name.startswith("pooler")
    enc = tok(texts, truncation=True, max_length=tokens, padding="max_length", return_tensors="pt")
    y = torch.tensor(labels)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=3e-5, weight_decay=0.01)
    steps = epochs * ((len(texts) + BATCH - 1) // BATCH)
    sched = get_linear_schedule_with_warmup(opt, steps // 10, steps)
    model.train()
    for epoch in range(epochs):
        total = 0.0
        for n, idx in enumerate(torch.randperm(len(texts)).split(BATCH), 1):
            loss = model(**{k: v[idx] for k, v in enc.items()}, labels=y[idx]).loss
            loss.backward()
            opt.step(); sched.step(); opt.zero_grad()
            total += loss.item() * len(idx)
            if n % 50 == 0:
                print(f"    {n} batches, loss {total / (n * BATCH):.3f}", flush=True)
        print(f"  epoch {epoch + 1}: loss {total / len(texts):.3f}", flush=True)
    return model.eval()


@torch.no_grad()
def predict(model, tok, texts, tokens=TOKENS):
    out = []
    for i in range(0, len(texts), 32):
        enc = tok(texts[i:i + 32], truncation=True, max_length=tokens, padding=True, return_tensors="pt")
        out += model(**enc).logits.softmax(-1)[:, 1].tolist()
    return out


def score(y, p):
    guess = [int(v >= 0.5) for v in p]
    hit = [g == t for g, t in zip(guess, y)]
    recall = [sum(h for h, t in zip(hit, y) if t == c) / max(1, y.count(c)) for c in (0, 1)]
    # how right is it when it says it is sure?
    sure = [h for h, v in zip(hit, p) if max(v, 1 - v) >= 0.7]
    return {"n": len(y), "accuracy": round(sum(hit) / len(y), 3), "balanced_accuracy": round(sum(recall) / 2, 3),
            "sure_n": len(sure), "sure_accuracy": round(sum(sure) / len(sure), 3) if sure else None}


def main():
    rows = load_rows()
    fold = folds(rows)
    print(len(rows), "awards,", int(rows.label.sum()), "got relief,", rows.source_pdf.nunique(), "source books")
    if "--check" in sys.argv:
        assert set(rows.label) == {0, 1} and rows.ground_span.is_unique
        assert not rows.ground_span.str.contains(LEAK, regex=True).any()
        assert rows.assign(f=fold).groupby("source_pdf").f.nunique().max() == 1
        print("data checks passed")
        return
    tok = AutoTokenizer.from_pretrained(BASE)
    prob, base = [0.0] * len(rows), [0] * len(rows)
    for k in range(FOLDS):
        tr, te = rows[fold != k], rows[fold == k]
        print(f"round {k + 1}/{FOLDS}: train {len(tr)}, test {len(te)}", flush=True)
        model = train(tok, tr.ground_span.tolist(), tr.label.tolist())
        for i, v in zip(te.index, predict(model, tok, te.ground_span.tolist())):
            prob[i], base[i] = v, int(tr.label.mean() >= 0.5)
        print("  round result", score(te.label.tolist(), [prob[i] for i in te.index]), flush=True)
    y = rows.label.tolist()
    report = {
        "trained_on": date.today().isoformat(),
        "base_model": "law-ai/InLegalBERT (MIT)",
        "data": "Indian Insurance Ombudsman awards, Kaggle ash1706rai, labels CC BY 4.0",
        "test": score(y, prob),
        "always_guess_majority": round(sum(b == t for b, t in zip(base, y)) / len(y), 3),
        "health_only": score(rows[rows.claim_type == "health"].label.tolist(),
                             [prob[i] for i in rows[rows.claim_type == "health"].index]),
    }
    print(json.dumps(report, indent=2), flush=True)
    final = train(tok, rows.ground_span.tolist(), y)
    final.save_pretrained(OUT); tok.save_pretrained(OUT)
    (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("saved", OUT)


if __name__ == "__main__":
    main()
