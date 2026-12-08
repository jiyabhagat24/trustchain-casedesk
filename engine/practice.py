"""Watch the learning loop run, on MADE-UP cases, in a throwaway database. Real history is never touched.

It calls the same engine, comparison and learning code as real cases.
"""
import tempfile
from pathlib import Path

from . import audit, decision, feedback
from .benchmark import case, policy, proven
from .models import CaseInput, FeedbackIn, OutcomeIn
from .storage import Store

GAP = [{"key": "assessment", "description": "Made-up supporting assessment", "blocking": False}]


def _run(store, case_id):
    model = CaseInput.model_validate(case(proven(2), case_id=case_id, missing_information=GAP))
    return decision.run_decision(store, model, policies=[policy(2)])


def _outcome(store, saved, label):
    audit.record_outcome(store, saved["case_id"], True, OutcomeIn(reviewer="practice", label=label, confirmed=True,
                         what_happened="Made-up outcome for practice", source="Made-up practice record"))
    return audit.audit_decision(store, saved["id"])


def _step(title, saved, note):
    return {"title": title, "answer": saved["recommendation"], "confidence": saved["confidence"], "note": note}


def run():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        bad = Store(str(Path(folder) / "mistake.db"))
        before = _run(bad, "PRACTICE-B")
        first = _run(bad, "PRACTICE-A")
        compared = _outcome(bad, first, "DENY")
        learned, _ = feedback.submit(bad, first["id"], FeedbackIn(action="confirm", reviewer="practice"))
        after = _run(bad, "PRACTICE-B")
        good = Store(str(Path(folder) / "good.db"))
        fresh = _run(good, "PRACTICE-Z")
        for i in range(3):
            _outcome(good, _run(good, f"PRACTICE-{i}"), "APPROVE")
        trusted = _run(good, "PRACTICE-Z")
    return {"made_up": True, "stories": [
        {"title": "It learns from a mistake", "steps": [
            _step("Case B, before any history", before, "The rules would approve, with one supporting paper missing."),
            _step("Case A, same missing paper", first, f"The real outcome was a refusal: {compared['status']}."),
            _step("Case B again, after a reviewer confirms why", after,
                  "Reason confirmed: " + ", ".join(t.replace('_', ' ') for t in learned["attribution_types"]) + ".")]},
        {"title": "It grows surer after a good record", "steps": [
            _step("Case Z, before any history", fresh, "No track record yet."),
            _step("Case Z again, after 3 other cases turned out as suggested", trusted, "Same facts, better track record.")]},
    ]}
