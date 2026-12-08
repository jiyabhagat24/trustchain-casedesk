"""Second signal from the fine-tuned appeals model. It never changes the rule-based suggestion."""
import json
import threading
from functools import lru_cache

LOCK = threading.Lock()


@lru_cache(maxsize=1)
def _load():
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    from .train_us_more import OUT
    return AutoModelForSequenceClassification.from_pretrained(OUT).eval(), AutoTokenizer.from_pretrained(OUT)


def signal(background: str) -> dict:
    """Raises FileNotFoundError until the model has been trained."""
    from .train_appeals import predict
    from .train_us import TOKENS
    from .train_us_more import OUT

    report = json.loads((OUT / "report.json").read_text(encoding="utf-8"))
    with LOCK:
        model, tok = _load()
        p = predict(model, tok, [background], tokens=TOKENS)[0]
    leaning = "unclear" if max(p, 1 - p) < 0.7 else "relief" if p > 0.5 else "refusal_stands"
    return {"leaning": leaning, "relief_chance": round(p, 2), "report": report}
