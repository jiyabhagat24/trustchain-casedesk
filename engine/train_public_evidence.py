"""Train and evaluate small local evidence classifiers on grouped public-case paraphrases.

Run python -m engine.train_public_evidence. Published outcomes are outside the training loader.
"""
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

from . import ROOT

FOLDER = ROOT / "data" / "public-evidence"
LABELS = ("actual_amount", "authorization_status", "clinical_recommendation")
KEYWORDS = {
    "actual_amount": r"\b(?:paid|cost|incurred|expenses|bill)\b",
    "authorization_status": r"\b(?:approval|approved|permission|sanction|authorized)\b",
    "clinical_recommendation": r"\b(?:advised|recommend\w*|prescri\w*)\b",
}


def features(text: str, mode: str) -> set[str]:
    scrubbed = re.sub(r"\d+", "0", text.lower())
    words = re.findall(r"[a-z]+|0", scrubbed)
    if mode == "word":
        return set(words) | {" ".join(pair) for pair in zip(words, words[1:])}
    return {word[i:i + 4] for word in words for i in range(len(word) - 3)}


def train_naive_bayes(groups: list, mode: str) -> dict:
    counts = {label: [Counter(), Counter()] for label in LABELS}
    vocabulary = set()
    for group in groups:
        for passage in group["passages"]:
            tokens = features(passage["text"], mode)
            vocabulary.update(tokens)
            for label, counters in counts.items():
                counters[int(label in passage["labels"])].update(tokens)
    weights = {}
    for label, (negative, positive) in counts.items():
        normalizer = math.log((negative.total() + len(vocabulary)) / (positive.total() + len(vocabulary)))
        weights[label] = {word: round(math.log((positive[word] + 1) / (negative[word] + 1)) + normalizer, 6)
                          for word in sorted(vocabulary)}
    return {"features": mode, "weights": weights, "algorithm": "naive_bayes"}


def train_logistic(groups: list, mode: str) -> dict:
    """Fit a separate regularized binary classifier for each evidence type."""
    examples = [(sorted(features(p["text"], mode)), set(p["labels"])) for g in groups for p in g["passages"]]
    weights, intercepts = {}, {}
    for label in LABELS:
        positives = sum(label in labels for _, labels in examples)
        negative = len(examples) - positives
        if not positives or not negative:
            weights[label], intercepts[label] = {}, 1 if positives else -1
            continue
        coefficients = Counter()
        bias = 0.0
        for _ in range(120):
            gradient = Counter()
            intercept_gradient = 0.0
            for tokens, labels in examples:
                target = int(label in labels)
                scale = 1 / math.sqrt(max(1, len(tokens)))
                margin = bias + scale * sum(coefficients[t] for t in tokens)
                probability = 1 / (1 + math.exp(-margin))
                residual = (target - probability) / (2 * (positives if target else negative))
                intercept_gradient += residual
                for token in tokens:
                    gradient[token] += scale * residual
            bias += intercept_gradient
            for token, step in gradient.items():
                coefficients[token] = 0.995 * coefficients[token] + step
        weights[label] = {token: round(weight, 6) for token, weight in sorted(coefficients.items())}
        intercepts[label] = round(bias, 6)
    return {"features": mode, "weights": weights, "algorithm": "logistic", "intercepts": intercepts}


def predict(model: dict, text: str, threshold: float) -> set[str]:
    tokens = features(text, model["features"])
    if model["algorithm"] == "logistic":
        scale = 1 / math.sqrt(max(1, len(tokens)))
        return {label for label, weights in model["weights"].items()
                if tokens & weights.keys() and model["intercepts"][label] + scale *
                sum(weights.get(token, 0) for token in sorted(tokens)) > threshold}
    return {label for label, weights in model["weights"].items()
            if tokens & weights.keys() and sum(weights.get(token, 0) for token in sorted(tokens)) > threshold}


def score(examples) -> dict:
    expected = predicted = correct = exact = n = 0
    for actual, guess in examples:
        n += 1
        expected += len(actual)
        predicted += len(guess)
        correct += len(actual & guess)
        exact += actual == guess
    return {"passages": n, "expected_labels": expected, "predicted_labels": predicted, "correct_labels": correct,
            "precision": round(correct / predicted, 4) if predicted else 0,
            "recall": round(correct / expected, 4) if expected else 0,
            "f1": round(2 * correct / (predicted + expected), 4) if predicted + expected else 0,
            "exact_passages": exact}


def evaluate(groups: list, classify):
    return ((set(passage["labels"]), classify(passage["text"]))
            for group in groups for passage in group["passages"])


def load_split(path: Path) -> tuple[list, list]:
    groups = json.loads(path.read_text(encoding="utf-8"))["groups"]
    ids = [group["case_id"] for group in groups]
    if len(ids) != len(set(ids)) or {g["split"] for g in groups} != {"train", "test"}:
        raise ValueError("Each public case must belong to exactly one train or test split.")
    for group in groups:
        if any(set(p["labels"]) - set(LABELS) for p in group["passages"]):
            raise ValueError(f"Unknown evidence label in {group['case_id']}")
    training, testing = ([g for g in groups if g["split"] == split] for split in ("train", "test"))
    train_texts = {re.sub(r"\W+", " ", p["text"].casefold()) for g in training for p in g["passages"]}
    test_texts = {re.sub(r"\W+", " ", p["text"].casefold()) for g in testing for p in g["passages"]}
    if train_texts & test_texts:
        raise ValueError("A passage appears in both the training and test split.")
    return training, testing


def main():
    corpus = FOLDER / "corpus.json"
    training, testing = load_split(corpus)
    validation = []
    methods = {"naive_bayes": (train_naive_bayes, (0, 1.5, 3)), "logistic": (train_logistic, (-0.25, 0, 0.25))}
    for algorithm, (fit, thresholds) in methods.items():
        for mode in ("word", "character"):
            folds = [(group, fit(training[:i] + training[i + 1:], mode)) for i, group in enumerate(training)]
            for threshold in thresholds:
                result = score(pair for group, model in folds
                               for pair in evaluate([group], lambda text: predict(model, text, threshold)))
                validation.append({"algorithm": algorithm, "features": mode, "threshold": threshold, **result})

    selected = max(validation, key=lambda row: (row["f1"], row["precision"]))
    model = methods[selected["algorithm"]][0](training, selected["features"])
    threshold = selected["threshold"]
    baseline = score(evaluate(testing, lambda text: {label for label, pat in KEYWORDS.items() if re.search(pat, text, re.I)}))
    test = score(evaluate(testing, lambda text: predict(model, text, threshold)))
    by_label = {
        label: score((actual & {label}, guess & {label}) for actual, guess in
                     evaluate(testing, lambda text: predict(model, text, threshold)))
        for label in LABELS
    }
    report = {"training_cases": [g["case_id"] for g in training], "test_cases": [g["case_id"] for g in testing],
              "training_passages": sum(len(g["passages"]) for g in training),
              "corpus_sha256": hashlib.sha256(corpus.read_bytes()).hexdigest(),
              "label_selection": "Leave one training case out. Test cases never inform feature or threshold selection.",
              "selected": selected, "validation_candidates": validation, "keyword_baseline": baseline,
              "held_out": test, "per_label": by_label}
    (FOLDER / "model.json").write_text(json.dumps({**model, "threshold": threshold}, separators=(",", ":")) + "\n", encoding="utf-8")
    (FOLDER / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "validation_candidates"}, indent=2))


if __name__ == "__main__":
    main()
