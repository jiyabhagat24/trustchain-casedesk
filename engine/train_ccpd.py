"""Can a model predict who wins before the Disability Commissioner, from both sides' arguments alone?

Data: engine.ccpd (text.json, labels.json, and hand.json, which wins where both exist). Most orders are about jobs, not devices.
Every method gets the same 5 folds. Word-count models are the floor: if they tie, the big models add nothing.
Each big model reads the whole text once; a small classifier is trained on what it saw. Fine-tuning took 10 CPU minutes per pass.
Run:  python -m engine.train_ccpd --check   (label quality and data rules, no training)
      python -m engine.train_ccpd           (CPU; resumes by method; says whether the best one beats guessing)
      python -m engine.train_ccpd --sealed  (one look at the held-out 12 with the best method; refuses a second look)
"""
import json
import math
import random
import re
import sys
from collections import Counter
from datetime import date

import torch
from transformers import AutoModel, AutoTokenizer

from . import ROOT, heldout
from .train_appeals import FOLDS, score

DATA = ROOT / "data" / "ccpd"
HF = ROOT / ".hf"
REPORT = DATA / "report.json"
STARTS = ["us-appeals-model-more", "InLegalBERT", "india-model"]
RELIEF = {"APPROVE": 1, "CONSIDER_EXCEPTION": 1, "DENY": 0, "NONE": None}
TOKENS = 256


def read(name: str) -> dict:
    path = DATA / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def load():
    model = {k: RELIEF[v["outcome"]] for k, v in read("labels.json").items()}
    hand = read("hand.json")
    both = [k for k in hand if k in model]
    quality = {"hand_checked": len(both), "same_three_way": sum(hand[k] == model[k] for k in both),
               "scored_by_both": sum(hand[k] is not None and model[k] is not None for k in both),
               "same_relief_or_not": sum(hand[k] == model[k] for k in both if hand[k] is not None and model[k] is not None)}
    final = {**model, **hand}
    rows = [{**r, "label": final[r["number"]]} for r in read("text.json") if final.get(r["number"]) is not None]
    random.Random(7).shuffle(rows)
    rows.sort(key=lambda r: r["label"])  # then deal out in turn, so every fold has the same mix
    for i, row in enumerate(rows):
        row["fold"] = i % FOLDS
    return rows, quality


def words(text: str) -> set:
    return set(re.findall(r"[a-z]{3,}", text.lower()))


def word_model(train_rows, test_rows) -> list:
    """Naive Bayes on which words appear."""
    seen = [Counter(w for r in train_rows if r["label"] == c for w in words(r["before"])) for c in (0, 1)]
    size = [sum(r["label"] == c for r in train_rows) for c in (0, 1)]
    vocab = [w for w in seen[0] | seen[1] if seen[0][w] + seen[1][w] >= 5]
    out = []
    for row in test_rows:
        have, logit = words(row["before"]), math.log(size[1] / size[0])
        for w in vocab:
            p0, p1 = ((seen[c][w] + 1) / (size[c] + 2) for c in (0, 1))
            logit += math.log(p1 / p0) if w in have else math.log((1 - p1) / (1 - p0))
        out.append(1 / (1 + math.exp(-max(-30, min(30, logit)))))
    return out


def auc(y, p) -> float:
    """Chance that a won case is ranked above a lost one; 0.5 is guessing."""
    won, lost = [v for v, t in zip(p, y) if t], [v for v, t in zip(p, y) if not t]
    return round(sum((a > b) + (a == b) / 2 for a in won for b in lost) / (len(won) * len(lost)), 3)


def cross_test(rows, fit) -> dict:
    prob = {}
    for k in range(FOLDS):
        tr, te = [r for r in rows if r["fold"] != k], [r for r in rows if r["fold"] == k]
        prob |= zip((r["number"] for r in te), fit(tr, te))
    def result(some):
        y, p = [r["label"] for r in some], [prob[r["number"]] for r in some]
        return {**score(y, p), "auc": auc(y, p)} if len(set(y)) == 2 else {"n": len(y)}
    return {**result(rows), "device_or_medical": result([r for r in rows if r["relevant"]])}


def logistic(x, y, strength):
    """L2 logistic regression; returns a function from features to probabilities."""
    mean, sd = x.mean(0), x.std(0) + 1e-6
    w = torch.zeros(x.shape[1] + 1, dtype=torch.double, requires_grad=True)
    opt = torch.optim.LBFGS([w], max_iter=200, line_search_fn="strong_wolfe")
    z, t = (x - mean) / sd, torch.tensor(y, dtype=torch.double)

    def loss():
        opt.zero_grad()
        out = torch.nn.functional.binary_cross_entropy_with_logits(z @ w[:-1] + w[-1], t, reduction="sum") + strength / 2 * (w[:-1] ** 2).sum()
        out.backward()
        return out
    opt.step(loss)
    return lambda new: torch.sigmoid((new - mean) / sd @ w.detach()[:-1] + w.detach()[-1])


def tuned(x, y, new) -> list:
    """The strength is picked inside the training rows only, so the test fold stays unseen."""
    def inner_loss(strength):
        total = 0.0
        for k in range(4):
            keep = torch.arange(len(y)) % 4 != k
            p = logistic(x[keep], [t for t, use in zip(y, keep) if use], strength)(x[~keep]).clamp(1e-6, 1 - 1e-6)
            total -= sum(math.log(v if t else 1 - v) for v, t in zip(p.tolist(), [t for t, use in zip(y, keep) if not use]))
        return total
    return logistic(x, y, min((100, 1000, 10000, 100000), key=inner_loss))(new).tolist()


def mix(rows):
    """Rows come sorted by label; shuffle so the inner folds are mixed too."""
    return random.Random(7).sample(rows, len(rows))


def fit_tfidf(tr, te):
    tr = mix(tr)
    count = Counter(w for r in tr for w in words(r["before"]))
    vocab = sorted(w for w, n in count.items() if 5 <= n <= 0.8 * len(tr))
    def rows_to_x(rows):
        x = torch.zeros(len(rows), len(vocab), dtype=torch.double)
        for i, r in enumerate(rows):
            n = Counter(re.findall(r"[a-z]{3,}", r["before"].lower()))
            for j, w in enumerate(vocab):
                if n[w]:
                    x[i, j] = (1 + math.log(n[w])) * math.log(len(tr) / count[w])
        return x / (x.norm(dim=1, keepdim=True) + 1e-9)
    return tuned(rows_to_x(tr), [r["label"] for r in tr], rows_to_x(te))


SEEN = {}


@torch.no_grad()
def features(start, rows):
    """Average of what the model sees across the whole text, in 256-token pieces."""
    if start not in SEEN:
        SEEN[start] = AutoTokenizer.from_pretrained(HF / start), AutoModel.from_pretrained(HF / start, add_pooling_layer=False).eval(), {}
    tok, model, done = SEEN[start]
    for r in rows:
        if r["number"] not in done:
            enc = tok(r["before"], truncation=True, max_length=TOKENS, stride=32, return_overflowing_tokens=True, padding=True, return_tensors="pt")
            mask = enc["attention_mask"]
            out = model(input_ids=enc["input_ids"], attention_mask=mask).last_hidden_state
            done[r["number"]] = ((out * mask[..., None]).sum((0, 1)) / mask.sum()).double()
    return torch.stack([done[r["number"]] for r in rows])


def fit_bert(start):
    def fit(tr, te):
        tr = mix(tr)
        return tuned(features(start, tr), [r["label"] for r in tr], features(start, te))
    return fit


METHODS = {"word counts": word_model, "tf-idf": fit_tfidf, **{start: fit_bert(start) for start in STARTS}}


def main():
    rows, quality = load()
    y = [r["label"] for r in rows]
    guess = round(max(sum(y), len(y) - sum(y)) / len(y), 3)
    print(len(rows), "orders,", sum(y), "got relief; always guessing scores", guess, "; labels:", quality)
    if "--check" in sys.argv:
        assert len({r["before"] for r in rows}) == len(rows) and set(y) == {0, 1}
        assert auc([0, 1, 1], [0.1, 0.9, 0.8]) == 1 and auc([0, 1], [0.5, 0.5]) == 0.5
        print("data checks passed")
        return
    report = read("report.json")
    if report.get("orders") != len(rows) or report.get("relief") != sum(y):  # new data: old scores no longer compare
        report = {"orders": len(rows), "relief": sum(y), "tests": {}}
    report |= {"trained_on": date.today().isoformat(), "always_guess_common": guess, "label_quality": quality}
    for name, fit in METHODS.items():
        if name not in report["tests"]:
            print("==", name, flush=True)
            report["tests"][name] = cross_test(rows, fit)
            REPORT.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(name, report["tests"][name], flush=True)
    best = max(METHODS, key=lambda n: (report["tests"][n]["accuracy"], report["tests"][n]["auc"]))
    # ponytail: one standard error as the bar; a paired test if the result is ever close
    bar = guess + math.sqrt(guess * (1 - guess) / len(rows))
    report |= {"best": best, "bar": round(bar, 3), "beats_guessing": report["tests"][best]["accuracy"] > bar}
    REPORT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("best:", best, "beats guessing" if report["beats_guessing"] else "does not clearly beat guessing")


def sealed():
    report = read("report.json")
    if "best" not in report or "sealed" in report:
        sys.exit("Nothing tested yet, or the held-out cases were already used once.")
    labels, cases = heldout.load()
    y = [RELIEF[labels["results"][k]["label"]] for k in cases]
    held = [{"number": k, "before": " ".join(b["text"] for b in c["blocks"])} for k, c in cases.items()]
    p = METHODS[report["best"]](load()[0], held)
    report["sealed"] = {**score(y, p), "always_guess_common": round(max(sum(y), len(y) - sum(y)) / len(y), 3)}
    REPORT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(report["sealed"])


if __name__ == "__main__":
    sealed() if "--sealed" in sys.argv else main()
