"""Reviewer feedback and the one learning rule.

LEARNING RULE (bounded):
  A feedback record counts only if a named reviewer confirmed or corrected the attribution of a
  mismatch against a source-verified reference. It applies to a LATER run when all of these hold:
    * different case, same program family, same synthetic/real side;
    * the new trace has every comparable feature saved on the feedback (for example gap:authorization_record).
  Effect: evidence confidence drops by ONE level at most, however many records match. It never rises.
  If that leaves an APPROVE or DENY at low confidence, the run is routed to human review.
  Feedback never edits the Rego policy.

TRACK RECORD (also bounded): for each OTHER case of the same program family and side, its latest audit that
ended in match or mismatch counts once against the rule that produced the answer.
    * 3 or more such results with at least 80% matches: medium confidence becomes high. Never from low,
      because low means proof is missing and no history can supply it. Never when feedback applies.
    * 2 or more misses with fewer than half matching: confidence drops one level.
"""
import json

from . import ROOT
from .answer import BUILT_ON, METHOD
from .models import FeedbackIn
from .storage import Store, standing_audits

LEVELS = ["low", "medium", "high"]


class FeedbackError(ValueError):
    pass


def active_feedback(store: Store):
    """Latest record per audit; superseded corrections stay stored but stop counting."""
    latest = {}
    standing = {a["id"] for a in standing_audits(store)}
    for fb in store.find("feedback"):
        if fb["audit_id"] in standing:
            latest[fb["audit_id"]] = fb
    return list(latest.values())


def submit(store: Store, decision_id: str, data: FeedbackIn):
    trace = store.get(decision_id, "decision")
    if not trace:
        raise LookupError(f"No saved decision '{decision_id}'.")
    audits = store.find("audit", parent_id=decision_id)
    if not audits:
        raise FeedbackError("Audit this decision before giving feedback.")
    audit = audits[-1]
    if audit["status"] != "mismatch":
        raise FeedbackError(f"Feedback applies only to a mismatch; this audit is '{audit['status']}'.")
    suggested = audit["suggested_attributions"]
    types = list(data.attribution_types)
    if data.action == "confirm":
        types = types or [s["type"] for s in suggested]
        unknown = set(types) - {s["type"] for s in suggested}
        if unknown:
            raise FeedbackError(f"Cannot confirm {sorted(unknown)}: not suggested. Use action 'correct'.")
    elif not types:
        raise FeedbackError("A correction needs at least one attribution type.")
    features = data.comparable_features
    if features is None:
        features = sorted({f for s in suggested if s["type"] in types for f in s["comparable_features"]})
    extra = set(features) - set(trace["features"])
    if extra:
        raise FeedbackError(f"Comparable features not present in this trace: {sorted(extra)}.")
    if "insufficient_information" in types:
        features = []  # nothing was learned

    content = {
        "audit_id": audit["id"], "decision_id": decision_id, "case_id": trace["case_id"],
        "action": data.action, "reviewer": data.reviewer.strip(), "note": data.note,
        "attribution_types": sorted(set(types)), "comparable_features": sorted(set(features)),
    }
    history = store.find("feedback", parent_id=audit["id"])
    if history and all(history[-1][k] == v for k, v in content.items()):
        return history[-1], False
    verified = audit["reference"]["verification"] in (("synthetic",) if trace["synthetic"] else ("source_verified", "reviewer_checked"))
    record = {
        **content, "verified": verified, "program_family": trace["program_family"], "synthetic": trace["synthetic"],
        "supersedes": history[-1]["id"] if history else None,
    }
    return store.add("feedback", trace["case_id"], record, parent_id=audit["id"],
                     unique_key=f"feedback:{audit['id']}:{len(history)}")


def rule_key(trace: dict) -> str:
    own = trace.get("answer")
    return own["rule_id"] if own and not own["firm"] else trace.get("policy_rule_id", trace["rule_id"])


def track_record(store: Store, trace: dict) -> dict:
    latest = {}
    for audit in standing_audits(store):  # oldest first
        if audit["case_id"] != trace["case_id"] and audit["status"] in ("match", "mismatch"):
            latest[audit["case_id"]] = audit
    hits, misses = [], []
    for case_id, audit in latest.items():
        past = store.get(audit["decision_id"], "decision")
        if (past and past["program_family"] == trace["program_family"] and past["synthetic"] == trace["synthetic"]
                and rule_key(past) == rule_key(trace)):
            (hits if audit["status"] == "match" else misses).append(case_id)
    return {"rule_id": rule_key(trace), "matched": sorted(hits), "missed": sorted(misses)}


def measured(store: Store, trace: dict) -> dict:
    """How often answers made the same way turned out right, counted from compared outcomes. Not a guess."""
    latest = {a["case_id"]: a for a in standing_audits(store)
              if a["case_id"] != trace["case_id"] and a["case_id"] not in BUILT_ON and a["status"] in ("match", "mismatch")}
    mine, results = trace["answer"], []
    for audit in latest.values():
        past = store.get(audit["decision_id"], "decision")
        old = past and past.get("answer")
        if old and old["method"] == mine["method"] and old["firm"] == mine["firm"] and past["synthetic"] == trace["synthetic"]:
            results.append(audit["status"] == "match")
    return {**score(sum(results), len(results)), "unused": unused_test(mine)}


def unused_test(mine: dict):
    """The same kind of answer on the orders that played no part in writing the method (engine/heldout.py)."""
    path = ROOT / "data" / "heldout" / "report.json"
    if mine["firm"] or mine["method"] != METHOD or not path.exists():
        return None
    rows = [r for r in json.loads(path.read_text(encoding="utf-8"))["rows"].values() if r["rule"] == mine["rule_id"]]
    return score(sum(r["answer"] == r["real"] for r in rows), len(rows)) if rows else None


def below_guessing(mine: dict):
    """The unseen-orders report, when this exact method did no better there than always guessing the commonest result."""
    from . import heldout  # heldout imports decision, which imports this module
    if mine["firm"] or not heldout.OUT.exists():
        return None
    report = json.loads(heldout.OUT.read_text(encoding="utf-8"))
    if report["method"] != heldout.fingerprint() or not report["run"]:
        return None  # the method changed since the test, so its score says nothing about this answer
    return report if report["all"]["score"] <= report["always_guess_common"] else None


def score(right: int, total: int) -> dict:
    """Share right, with the 95% Wilson range: wide when there are few cases."""
    if not total:
        return {"right": 0, "total": 0, "score": None, "low": None, "high": None}
    p, z = right / total, 1.96
    mid = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * ((p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5) / (1 + z * z / total)
    return {"right": right, "total": total, "score": round(p, 3), "low": round(max(mid - half, 0), 3), "high": round(min(mid + half, 1), 3)}


def apply_track_record(trace: dict, record: dict, lowered_by_feedback: bool):
    hits, misses = len(record["matched"]), len(record["missed"])
    total, before = hits + misses, trace["confidence"]
    if misses >= 2 and hits / total < 0.5:
        after = LEVELS[max(LEVELS.index(before) - 1, 0)]
    elif total >= 3 and hits / total >= 0.8 and before == "medium" and not lowered_by_feedback:
        after = "high"
    else:
        return
    if after != before:
        trace["confidence"] = after
        word = "Raised" if LEVELS.index(after) > LEVELS.index(before) else "Lowered"
        trace["confidence_reasons"].append(
            f"{word} from {before} to {after}: on other cases rule {record['rule_id']} matched the real outcome {hits} of {total} times.")


def adjust(store: Store, trace: dict):
    """Mutates a not-yet-saved trace according to the learning rules."""
    trace["policy_rule_id"] = trace["rule_id"]
    record = trace["track_record"] = track_record(store, trace)
    before = trace["confidence"]
    matches = [
        fb for fb in active_feedback(store)
        if fb["verified"] and fb["comparable_features"]
        and fb["case_id"] != trace["case_id"]
        and fb["program_family"] == trace["program_family"]
        and fb["synthetic"] == trace["synthetic"]
        and set(fb["comparable_features"]) <= set(trace["features"])
    ]
    trace["feedback_applied"] = [
        {"feedback_id": fb["id"], "from_case": fb["case_id"], "attribution_types": fb["attribution_types"],
         "shared_features": fb["comparable_features"]}
        for fb in matches
    ]
    if not matches:
        apply_track_record(trace, record, False)
        return _route_if_low(trace, before, "its record on other cases")
    after = LEVELS[max(LEVELS.index(before) - 1, 0)]
    ids = ", ".join(fb["id"] for fb in matches)
    shared = ", ".join(sorted({f for fb in matches for f in fb["comparable_features"]}))
    if after != before:
        trace["confidence"] = after
        trace["confidence_reasons"].append(
            f"Lowered from {before} to {after}: verified feedback {ids} on a comparable case with the same features ({shared}).")
    else:
        trace["confidence_reasons"].append(f"Verified feedback {ids} also applies ({shared}); confidence is already at the floor.")
    apply_track_record(trace, record, True)
    return _route_if_low(trace, "", f"verified feedback {ids}")


def _route_if_low(trace: dict, before: str, why: str):
    """An APPROVE or DENY that learning pushed to low goes to a person."""
    if trace["confidence"] == "low" and before != "low" and trace["recommendation"] in ("APPROVE", "DENY"):
        trace["policy_recommendation"] = trace["recommendation"]
        trace.update(recommendation="NEEDS_HUMAN_REVIEW", rule_id="R-FEEDBACK",
                     reason=f"The policy rules suggested {trace['policy_recommendation']}, but {why} lowered confidence to low.",
                     next_step="A reviewer should check the shared evidence features before acting.")
    return trace
