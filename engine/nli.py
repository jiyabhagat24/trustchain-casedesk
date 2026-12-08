"""A small local model that says whether two passages contradict each other. Advisory, like the trained-model hint.

cross-encoder/nli-distilroberta-base (Apache-2.0), read from .hf on this computer; runs on the CPU, sends nothing out.
Download once with: python -m engine.nli --download
"""
import sys
from functools import lru_cache

from . import ROOT

MODEL = "cross-encoder/nli-distilroberta-base"
REVISION = "b14d131f9d32668a5e6a982729b57ff6ed5dfcbd"
CACHE = ROOT / ".hf" / "hub"
FILES = ["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "vocab.json", "merges.txt",
         "special_tokens_map.json"]


@lru_cache(maxsize=1)
def _load():
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    where = dict(cache_dir=CACHE, revision=REVISION, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(MODEL, use_safetensors=True, **where).eval()
    return AutoTokenizer.from_pretrained(MODEL, **where), model


def available() -> bool:
    try:
        _load()
        return True
    except (OSError, ImportError):  # not downloaded or not installed
        return False


def contradiction(a: str, b: str) -> float:
    """0-1, the larger of both reading orders. A model score, not a calibrated probability."""
    import torch
    tokenizer, model = _load()
    batch = tokenizer([a, b], [b, a], truncation=True, max_length=256, padding=True, return_tensors="pt")
    with torch.no_grad():
        scores = model(**batch).logits.softmax(-1)
    column = next(i for i, name in model.config.id2label.items() if name.lower() == "contradiction")
    return float(scores[:, column].max())


if __name__ == "__main__" and "--download" in sys.argv:
    from huggingface_hub import snapshot_download
    print(snapshot_download(MODEL, revision=REVISION, cache_dir=CACHE, allow_patterns=FILES))
