"""Does a saved decision still come out the same? Re-runs the rules on its own saved snapshots, and on today's policies.

Nothing is saved. An answer that would change under today's policies is a reason for a reviewer to look again,
never a new decision.
"""
import hashlib
import json

from .decision import call_opa, load_policies


def replay(trace: dict) -> dict:
    case = trace["case_snapshot"]
    then = call_opa({"case": case, "policies": trace["policy_snapshot"]})
    now = call_opa({"case": case, "policies": load_policies(trace["synthetic"])})
    return {"decision_id": trace["id"], "case_id": trace["case_id"], "saved": trace["recommendation"],
            "input_intact": hashlib.sha256(json.dumps(case, sort_keys=True).encode()).hexdigest() == trace["input_sha256"],
            "reproduced": (then["recommendation"], then["rule_id"]) == (trace["recommendation"], trace["rule_id"]),
            "rules_version": {"then": trace["policy_version"], "now": then["policy_version"]},  # explains a failed reproduction
            "with_todays_policies": now["recommendation"],
            "would_change": now["recommendation"] != trace["recommendation"]}


def recall(store, policy_id: str | None = None, document_sha256: str | None = None) -> list:
    """The newest decision on every case that cited this policy or used this document, each replayed."""
    latest = {}
    for trace in store.find("decision"):  # oldest first, so the newest wins
        latest[trace["case_id"]] = trace
    return [replay(t) for t in latest.values()
            if (policy_id and policy_id in {r["id"] for r in t["case_snapshot"]["policy_refs"]})
            or (document_sha256 and document_sha256 in {d.get("sha256") for d in t["case_snapshot"]["documents"]})]
