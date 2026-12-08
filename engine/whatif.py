"""What would change this answer? Re-runs the SAME rules on hypothetical copies of a saved case.

Nothing here is saved or learned from. A result says what the rules would answer IF that record existed,
never that it exists.
"""
from .decision import call_opa, confidence
from .models import CaseInput


def scenarios(trace: dict):
    """(kind, plain description, hypothetical case dict)."""
    case = trace["case_snapshot"]
    refs = {r["id"] for r in case["policy_refs"]}
    conditions = {c["topic"]: c["required_value"] for p in trace["policy_snapshot"] if p["id"] in refs for c in p["conditions"]}
    blank = {"source_url": None, "source_path": None, "page": None, "paragraph": None, "locator": None,
             "bbox": None, "bbox_basis": None, "verification": None}

    def record(topic, value):
        others = [e for e in case["evidence"] if not (e["claim"] and e["claim"]["topic"] == topic)]
        doc = case["documents"][0]["id"] if case["documents"] else "hypothetical"
        new = {**blank, "id": "WHATIF", "document_id": doc, "kind": "verified_quote", "party": "record",
               "text": "Hypothetical official record.", "claim": {"type": "condition", "topic": topic, "value": value}}
        return {**case, "evidence": others + [new]}

    for topic, value in conditions.items():
        name = topic.replace("_", " ")
        yield "add", f"An official record shows “{name}” is met ({value.replace('_', ' ')})", record(topic, value)
        yield "add", f"An official record shows “{name}” is NOT met", record(topic, "not_" + value)
    if conditions:
        every = case
        for topic, value in conditions.items():
            others = [e for e in every["evidence"] if not (e["claim"] and e["claim"]["topic"] == topic)]
            every = {**every, "evidence": others + [{**record(topic, value)["evidence"][-1], "id": f"WHATIF-{len(others)}"}]}
        yield "add", "Official records show every rule condition is met, and nothing else is missing", {
            **every, "missing_information": [], "claims_reviewed": True}
    for i, item in enumerate(case["missing_information"]):
        rest = case["missing_information"][:i] + case["missing_information"][i + 1:]
        yield "add", f"This missing item is supplied: {item['description']}", {**case, "missing_information": rest}
    for e in case["evidence"]:
        if e["claim"]:
            yield "remove", f"Key point {e['id']} turns out to be wrong and is removed", {
                **case, "evidence": [x for x in case["evidence"] if x["id"] != e["id"]]}


def explore(trace: dict) -> dict:
    out = []
    for kind, text, data in scenarios(trace):
        result = call_opa({"case": data, "policies": trace["policy_snapshot"]})
        level, _ = confidence(CaseInput.model_validate(data), result)
        if result["recommendation"] != trace["recommendation"] or level != trace["confidence"]:
            out.append({"kind": kind, "if": text, "recommendation": result["recommendation"], "confidence": level,
                        "changes_answer": result["recommendation"] != trace["recommendation"]})
    out.sort(key=lambda s: not s["changes_answer"])
    return {"now": {"recommendation": trace["recommendation"], "confidence": trace["confidence"]}, "changes": out}
