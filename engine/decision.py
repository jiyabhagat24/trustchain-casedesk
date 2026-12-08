"""Load pre-decision input, call OPA, score evidence confidence, save the trace.

This module must never read data/answer_key.
"""
import hashlib
import json
import logging
import os
from pathlib import Path

import httpx

from . import ROOT, feedback
from .answer import answer
from .models import CaseInput, Policy
from .storage import Store

log = logging.getLogger("engine")
ENGINE_VERSION = "1.1.0"
TAGGED_EXTRACTOR = {"name": "tagged-json", "version": "1"}
OPA_CLIENT = httpx.Client(trust_env=False)


class OpaUnavailable(RuntimeError):
    pass


def data_dirs():
    base = Path(os.getenv("DATA_DIR") or ROOT / "data")
    dirs = [base]
    if os.getenv("INCLUDE_FIXTURES", "").lower() in ("1", "true"):
        dirs.append(base / "fixtures")
    return dirs


def last_review(store: Store | None, case_id: str):
    saved = store.find("review", case_id=case_id) if store else []
    return saved[-1] if saved else None


def latest_change(store: Store | None, case_id: str | None = None):
    """Fact checks and review-screen changes each save a whole copy of the case; the newest wins."""
    if not store:
        return None
    saved = store.find("review", case_id=case_id) + store.find("revision", case_id=case_id)
    return max(saved, key=lambda r: r["created_at"], default=None)


def load_case(case_id: str, store: Store | None = None) -> CaseInput:
    """The case as last changed or checked, otherwise as it came in."""
    if store and store.by_key(f"removed-case:{case_id}"):
        raise LookupError(f"Case '{case_id}' was removed from the case desk.")
    review = latest_change(store, case_id)
    if review:
        return CaseInput.model_validate(review["case"])
    for base in data_dirs():
        for path in (base / "cases").glob("*.json"):
            if path.stem == case_id:
                return CaseInput.model_validate_json(path.read_text(encoding="utf-8"))
    if store:
        saved = store.find("case", case_id=case_id)
        if saved:
            return CaseInput.model_validate(saved[-1]["case"])
    raise LookupError(f"No case input for '{case_id}'. Run `python -m engine.importer` or ingest the case.")


def list_cases(store: Store | None = None):
    found = {}
    for base in data_dirs():
        for path in sorted((base / "cases").glob("*.json")):
            found[path.stem] = CaseInput.model_validate_json(path.read_text(encoding="utf-8"))
    if store:
        for record in store.find("case"):
            found.setdefault(record["case_id"], CaseInput.model_validate(record["case"]))
    changes = store.find("review") + store.find("revision") if store else []
    for record in sorted(changes, key=lambda r: r["created_at"]):  # oldest first, so the latest wins
        if record["case_id"] in found:
            found[record["case_id"]] = CaseInput.model_validate(record["case"])
    removed = {r["case_id"] for r in store.find("case_removed")} if store else set()
    return [found[k] for k in sorted(found.keys() - removed)]


def policy_dir(synthetic: bool = False) -> Path:
    base = Path(os.getenv("DATA_DIR") or ROOT / "data")
    return base / "fixtures" / "policies" if synthetic else base / "policies"


def load_policies(synthetic: bool) -> list:
    """Verified policy texts live here, never in case input, so an uploader cannot vouch for their own policy."""
    return [Policy.model_validate_json(p.read_text(encoding="utf-8")).model_dump() for p in sorted(policy_dir(synthetic).glob("*.json"))]


def call_opa(payload: dict) -> dict:
    url = os.getenv("OPA_URL", "http://127.0.0.1:8181").rstrip("/") + "/v1/data/assistive/decision"
    try:
        response = OPA_CLIENT.post(url, json={"input": payload}, timeout=10)
        response.raise_for_status()
        result = response.json().get("result")
    except (httpx.HTTPError, ValueError) as exc:
        raise OpaUnavailable(f"OPA is unavailable at {url} ({exc}). Start it with: opa run --server --addr 127.0.0.1:8181 policy") from exc
    if not result:
        raise OpaUnavailable("OPA is running but has no `data.assistive.decision`. Start it with the policy folder loaded.")
    return result


def confidence(case: CaseInput, result: dict):
    low, medium = [], []
    if not result["applicable_policies"] or result["policy_issues"]:
        low.append("No verified policy is shown to apply to every cited rule: " + (
            ", ".join(f"{i['policy_id']} ({i['issue'].replace('_', ' ')})" for i in result["policy_issues"]) or "no policy cited") + ".")
    if result["blocking_gaps"]:
        low.append("Blocking information is missing: " + ", ".join(result["blocking_gaps"]) + ".")
    if result["flagged_citations"]:
        low.append("Citations failed the source check: " + ", ".join(result["flagged_citations"]) + ".")
    if not any(e.kind == "verified_quote" and e.claim for e in case.evidence):
        low.append("No claim is backed by a verified quote.")
    if result["conflicts"]:
        medium.append("Evidence conflicts on: " + ", ".join(c["topic"] for c in result["conflicts"]) + ".")
    other = [m["key"] for m in result["open_gaps"] if not m["blocking"]]
    if other:
        medium.append("Supporting records are missing: " + ", ".join(other) + ".")
    if any(e.kind == "summary" and e.claim for e in case.evidence):
        medium.append("Some claims rest on summaries rather than verified quotes.")
    unproven = sorted({c["topic"] for c in result["checklist"] if c["status"] == "missing"})
    if unproven:
        medium.append("Rule requirements are not proven yet: " + ", ".join(unproven) + ".")
    if not case.claims_reviewed:
        medium.append("Some facts were proposed by AI and no person has checked them.")
    if low:
        return "low", low + medium
    if medium:
        return "medium", medium
    return "high", ["A verified applicable policy, verified quotes, no conflicts and no gaps."]


def features(result: dict) -> list:
    """Evidence characteristics used to decide whether two cases are comparable."""
    found = {f"gap:{m['key']}" for m in result["open_gaps"]}
    found |= {f"conflict:{c['topic']}" for c in result["conflicts"]}
    found |= {f"policy:{i['issue']}" for i in result["policy_issues"]}
    if result["signals"]["exception_ground"]:
        found.add("signal:exception_ground")
    if result["flagged_citations"]:
        found.add("signal:flagged_citation")
    return sorted(found)


def run_decision(store: Store, case: CaseInput, policies: list | None = None, extractor: dict | None = None):
    case_data = case.model_dump()
    policies = load_policies(case.synthetic) if policies is None else policies
    result = call_opa({"case": case_data, "policies": policies})
    for issue in result["policy_issues"]:
        log.warning("case %s: policy %s %s", case.case_id, issue["policy_id"], issue["issue"])
    level, reasons = confidence(case, result)
    missing = list(result["open_gaps"])
    missing += [{"key": "operative_policy", "description": f"{i['title']}: {i['issue'].replace('_', ' ')}", "blocking": True}
                for i in result["policy_issues"]]
    next_step = result["next_step"]
    if result["recommendation"] == "NEEDS_HUMAN_REVIEW" and result["signals"]["exception_ground"]:
        next_step += " A ground for exception is stated, so the reviewer should also assess referral to a competent authority."
    snapshot = json.dumps(case_data, sort_keys=True)
    trace = {
        "case_id": case.case_id, "program_family": case.program_family, "synthetic": case.synthetic,
        "engine_version": ENGINE_VERSION, "policy_version": result["policy_version"],
        "extractor": extractor or last_extractor(store, case.case_id) or TAGGED_EXTRACTOR,
        "recommendation": result["recommendation"], "rule_id": result["rule_id"], "reason": result["reason"],
        "next_step": next_step, "confidence": level, "confidence_reasons": reasons,
        "evidence_used": result["evidence_used"], "relied_on": result["relied_on"], "signals": result["signals"],
        "conflicts": result["conflicts"], "missing_information": missing, "policy_issues": result["policy_issues"],
        "applicable_policies": result["applicable_policies"], "flagged_citations": result["flagged_citations"],
        "features": features(result),
        "input_sha256": hashlib.sha256(snapshot.encode()).hexdigest(),
        "case_snapshot": case_data, "policy_snapshot": policies,
    }
    revisions = store.find("revision", case_id=case.case_id)
    extraction_steps = [
        {"revision_id": revision["id"], "document_sha256": revision["document_sha256"],
         "model": revision["model"], "evidence_ids": revision.get("added", []), "check": revision.get("extraction_check")}
        for revision in revisions
        if revision.get("model") and revision.get("document_sha256") and (revision.get("added") or revision.get("extraction_check"))
    ]
    if extraction_steps:
        trace["local_extraction"] = extraction_steps
    comparisons = [
        {"revision_id": revision["id"], "document_sha256": revision["document_sha256"],
         "fields": revision["conflict_fields"], "model_notes": revision.get("conflict_notes", {})}
        for revision in revisions if revision.get("conflict_fields")
    ]
    if comparisons:
        trace["local_conflict_review"] = comparisons
    review = last_review(store, case.case_id)
    trace["fact_review"] = review and {k: review[k] for k in ("id", "created_at", "reviewer", "changes", "rule_links", "after_comparison")}
    feedback.adjust(store, trace)
    trace["answer"] = answer(trace, case, policies)
    trace["measured"] = feedback.measured(store, trace)
    if not trace["answer"]["firm"]:  # provisional answers keep their own track record
        record = trace["track_record"] = feedback.track_record(store, trace)
        if len(record["missed"]) >= 2 and len(record["matched"]) < len(record["missed"]):
            trace["answer"]["assumes"].append("Warning: provisional answers of this kind have mostly been wrong so far.")
        weak = feedback.below_guessing(trace["answer"])
        if weak:
            trace["answer"]["assumes"].append(
                f"Warning: on {weak['run']} orders not used to build it, this method was right {weak['all']['right']} times "
                f"({weak['all']['score']:.0%}), no better than always guessing the most common result ({weak['always_guess_common']:.0%}).")
    saved, _ = store.add("decision", case.case_id, trace)
    return saved


def last_extractor(store: Store, case_id: str):
    saved = store.find("case", case_id=case_id)
    return saved[-1].get("extractor") if saved else None


def graph(trace: dict) -> dict:
    """Documents -> claims -> rules/conflicts -> recommendation, built only from the saved trace."""
    case = trace["case_snapshot"]
    nodes, edges = [], []

    def node(node_id, kind, label, **data):
        nodes.append({"id": node_id, "kind": kind, "label": label, **data})

    def edge(source, target, label=""):
        edges.append({"id": f"{source}>{target}", "source": source, "target": target, "label": label})

    own = trace.get("answer")
    node("rec", "recommendation", f"{own['label']} (provisional)" if own and not own["firm"] else f"{trace['recommendation']} ({trace['confidence']})")
    node("rule:engine", "rule", f"{trace['rule_id']} · policy {trace['policy_version']}")
    edge("rule:engine", "rec", "decides")
    claims = [e for e in case["evidence"] if e["claim"]]
    used_docs = {e["document_id"] for e in claims}
    for doc in case["documents"]:
        if doc["id"] in used_docs:
            node(f"doc:{doc['id']}", "document", doc["title"])
    conflicted = {i for c in trace["conflicts"] for i in c["evidence_ids"]}
    for e in claims:
        node(f"ev:{e['id']}", "claim", f"{e['id']} {e['party']}: {e['claim']['topic']} = {e['claim']['value']}", evidence_id=e["id"])
        edge(f"doc:{e['document_id']}", f"ev:{e['id']}", e["locator"] or "")
        if e["id"] in trace["relied_on"] or e["id"] not in conflicted:
            edge(f"ev:{e['id']}", "rule:engine", "relied on" if e["id"] in trace["relied_on"] else "considered")
    for c in trace["conflicts"]:
        node(f"con:{c['topic']}", "conflict", f"Conflict: {c['topic']}")
        for i in c["evidence_ids"]:
            edge(f"ev:{i}", f"con:{c['topic']}")
        edge(f"con:{c['topic']}", "rec", "unresolved")
    issues = {i["policy_id"]: i["issue"] for i in trace["policy_issues"]}
    for ref in case["policy_refs"]:
        status = issues.get(ref["id"], "applies").replace("_", " ")
        node(f"pol:{ref['id']}", "rule", f"{ref['title']} [{status}]")
        edge(f"pol:{ref['id']}", "rule:engine", status)
    return {"nodes": nodes, "edges": edges}
