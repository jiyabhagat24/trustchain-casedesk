"""Compare a SAVED decision with the separately stored published outcome. The only reader of data/answer_key."""
import hashlib

from .decision import data_dirs
from .models import OutcomeIn, Reference, WithdrawIn
from .storage import Store, withdrawn


class ReferenceMissing(LookupError):
    pass


class OutcomeExists(ValueError):
    pass


def load_reference(case_id: str) -> Reference:
    for base in data_dirs():
        for path in (base / "answer_key").glob("*.json"):
            if path.stem == case_id:
                return Reference.model_validate_json(path.read_text(encoding="utf-8"))
    raise ReferenceMissing(f"No reference outcome for case '{case_id}'. The decision stays saved; add data/answer_key/{case_id}.json to audit it.")


def trusted(verification: str, synthetic: bool) -> bool:
    return verification in (("synthetic",) if synthetic else ("source_verified", "reviewer_checked"))


def usable(ref: Reference, synthetic: bool) -> bool:
    return trusted(ref.verification, synthetic) and ref.evaluation_eligible and ref.label_status == "MAPPED"


def recorded_outcome(store: Store, case_id: str):
    gone = withdrawn(store)
    saved = [o for o in store.find("outcome", case_id=case_id) if o["id"] not in gone]
    return saved[-1] if saved else None


def withdraw_outcome(store: Store, case_id: str, data: WithdrawIn):
    """Nothing is deleted: a new record says the typed outcome was wrong, and learning stops using it."""
    current = recorded_outcome(store, case_id)
    if not current:
        raise LookupError(f"Case '{case_id}' has no typed outcome to withdraw.")
    saved, _ = store.add("withdrawal", case_id, {"case_id": case_id, "outcome_id": current["id"],
                         "reviewer": data.reviewer.strip(), "reason": data.reason.strip()}, unique_key=f"withdraw:{current['id']}")
    return saved


def reference_for(store: Store, case_id: str, synthetic: bool) -> Reference:
    """A checked published reference wins; otherwise what a reviewer recorded; otherwise whatever is on file."""
    try:
        filed = load_reference(case_id)
    except ReferenceMissing:
        filed = None
    if filed and usable(filed, synthetic):
        return filed
    saved = recorded_outcome(store, case_id)
    if saved:
        return Reference.model_validate(saved["reference"])
    if filed:
        return filed
    raise ReferenceMissing(f"No reference outcome for case '{case_id}' yet. The suggestion stays saved; enter what really happened under Step 3.")


def record_outcome(store: Store, case_id: str, synthetic: bool, data: OutcomeIn):
    try:
        if usable(load_reference(case_id), synthetic):
            raise OutcomeExists("This case already has a checked published outcome; it cannot be typed over.")
    except ReferenceMissing:
        pass
    paid = {"yes": True, "no": False, "unknown": None}[data.paid_or_delivered]
    ref = Reference(case_id=case_id, published_disposition=data.what_happened.strip(), disposition_type="reviewer_recorded",
                    normalized_label=data.label, label_status="MAPPED", verification="synthetic" if synthetic else "reviewer_checked",
                    evaluation_eligible=True, locator=data.source.strip(), implementation_outcome={"paid_or_delivered": paid},
                    note=f"Recorded by {data.reviewer.strip()}.", synthetic=synthetic)
    saved, _ = store.add("outcome", case_id, {"case_id": case_id, "reviewer": data.reviewer.strip(), "reference": ref.model_dump()})
    return saved


def compare(predicted: str, ref: Reference, synthetic: bool):
    if not trusted(ref.verification, synthetic):
        return "not_evaluable", f"The reference is '{ref.verification}', not source-verified."
    if not ref.evaluation_eligible:
        return "not_evaluable", ref.note or "This record is excluded from evaluation."
    if ref.label_status != "MAPPED" or not ref.normalized_label:
        return "not_evaluable", f"The published disposition is {ref.label_status}: it does not fit the engine's labels."
    if predicted == ref.normalized_label:
        return "match", "The engine and the published decision carry the same label."
    if predicted == "NEEDS_HUMAN_REVIEW":
        return "referred_for_review", "The engine made no specific recommendation; counted separately from matches and mismatches."
    return "mismatch", f"The engine said {predicted}; the published decision maps to {ref.normalized_label}."


def attribute(trace: dict, ref: Reference) -> list:
    """Likely causes, drawn only from what the saved trace shows. Suggestions until a reviewer confirms."""
    found = []
    feats = trace["features"]

    def add(kind, why, selected):
        found.append({"type": kind, "explanation": why, "comparable_features": selected})

    stale = [f for f in feats if f in ("policy:date_not_applicable", "policy:unverified_copy")]
    if stale:
        add("wrong_or_superseded_policy", "The trace shows a cited policy whose version or effective date was not established.", stale)
    if trace["flagged_citations"]:
        add("unsupported_extraction_or_citation", "Citations " + ", ".join(trace["flagged_citations"]) + " failed the source check.", ["signal:flagged_citation"])
    if trace["recommendation"] == "APPROVE" and ref.normalized_label == "CONSIDER_EXCEPTION":
        add("remedy_overstated", "The engine recommended approval where the published decision only asked for consideration.",
            [f for f in feats if f.startswith("gap:")] or [f for f in feats if f.startswith(("conflict:", "signal:"))])
    gaps = [f for f in feats if f.startswith("gap:")]
    if gaps:
        add("missing_qualifying_evidence", "The run went ahead with listed gaps: " + ", ".join(g[4:] for g in gaps) + ".", gaps)
    missed = [f for f in feats if f.startswith("conflict:") or f == "signal:exception_ground"]
    if missed and trace["recommendation"] in ("APPROVE", "DENY"):
        add("missed_conflict_or_exception", "The trace contains a conflict or exception ground that the recommendation did not resolve.", missed)
    if not found:
        add("insufficient_information", "Nothing in the saved trace explains the difference.", [])
    return found


def audit_decision(store: Store, decision_id: str):
    trace = store.get(decision_id, "decision")
    if not trace:
        raise LookupError(f"No saved decision '{decision_id}'. Run and save a decision first.")
    ref = reference_for(store, trace["case_id"], trace["synthetic"])
    own = trace.get("answer")
    provisional = bool(own and not own["firm"])
    predicted = own["label"] if provisional else trace["recommendation"]
    status, explanation = compare(predicted, ref, trace["synthetic"])
    if provisional and status in ("match", "mismatch"):
        explanation += " This was a provisional answer from statements that were not proven."
    if (trace.get("fact_review") or {}).get("after_comparison"):
        explanation += " Note: facts were edited after the real decision had been shown, so this is not an independent test."
    if ref.disposition_type == "reviewer_recorded":
        explanation += f" The real outcome was typed in by a reviewer, not taken from a checked file. {ref.note}"
    typed = recorded_outcome(store, trace["case_id"]) if ref.disposition_type == "reviewer_recorded" else None
    digest = hashlib.sha256((ref.model_dump_json() + (typed["id"] if typed else "")).encode()).hexdigest()
    record = {
        "decision_id": decision_id, "case_id": trace["case_id"], "status": status, "explanation": explanation,
        "predicted": {"label": predicted, "provisional": provisional, "source": f"decision {decision_id}"},
        "published": {"label": ref.normalized_label or ref.label_status, "disposition": ref.published_disposition,
                      "source": f"{ref.source_url or 'synthetic fixture'} — {ref.locator or 'location unknown'}"},
        "implementation_outcome": ref.implementation_outcome,  # payment/delivery: never part of the comparison
        "reference": ref.model_dump(), "reference_sha256": digest, "outcome_id": typed and typed["id"],
        "suggested_attributions": attribute({**trace, "recommendation": predicted}, ref) if status == "mismatch" else [],
    }
    saved, _ = store.add("audit", trace["case_id"], record, parent_id=decision_id, unique_key=f"audit:{decision_id}:{digest}")
    return saved
