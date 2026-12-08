"""Split the annotated dataset into case inputs and answer keys, and import the CSV as research leads.

Run:  python -m engine.importer
"""
import csv
import json
import re

from . import ROOT
from .models import CaseInput, Reference

BLOCKING_GAPS = {"operative_policy", "original_decision", "unclassified"}


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def build_input(raw: dict, curated: dict) -> CaseInput:
    """Copies an allow-list of pre-decision fields. Never touches `reference_outcome`."""
    pre = raw["predecision"]
    doc = curated.get("document")
    url = raw.get("source_url")
    documents = [{"id": "D0", "title": "Annotated dataset summaries", "url": url}]
    if doc:
        documents.append({"id": doc["id"], "title": doc["title"], "url": url, "sha256": doc["sha256"]})
    evidence = []
    parties = curated.get("position_parties", ["respondent", "applicant"])
    for key, party in zip(("position_a", "position_b"), parties):
        evidence.append({
            "id": f"E{len(evidence) + 1}", "document_id": "D0", "source_url": url, "locator": pre.get("locator"),
            "kind": "summary", "party": party, "text": pre[key], "claim": curated.get("position_claims", {}).get(key),
        })
    for ex in curated.get("excerpts", []):
        evidence.append({
            "id": f"E{len(evidence) + 1}", "document_id": doc["id"], "source_url": url, "kind": "verified_quote",
            "verification": doc["verification_method"],
            "locator": f"p. {ex['page']}, para. {ex['paragraph']}",
            **({"bbox_basis": "approximate, placed by hand on the scanned page"} if ex.get("bbox") else {}),
            **ex,
        })
    gaps = curated.get("gap_keys", [])
    missing = []
    for i, text in enumerate(pre.get("missing_evidence", [])):
        gap = gaps[i] if i < len(gaps) else "unclassified"
        missing.append({"key": gap, "description": text, "blocking": gap in BLOCKING_GAPS})
    return CaseInput(
        case_id=raw["id"], case_number=raw.get("case_number"), date=raw.get("date"), date_basis=raw.get("date_basis"),
        authority=raw.get("authority"), program=raw.get("program"), program_family=curated.get("program_family", "unclassified"),
        category=curated.get("category", "unclassified"), device=raw.get("device"), issue_type=raw.get("issue_type"),
        request=pre["question"], positions={"position_a": pre["position_a"], "position_b": pre["position_b"]},
        documents=documents, evidence=evidence, policy_refs=curated.get("policy_refs", []),
        missing_information=missing, split=curated.get("split", "excluded"),
    )


def build_reference(case_id: str, raw: dict, ref: dict) -> Reference:
    outcome = raw.get("reference_outcome") or {}
    implementation = ref.get("implementation_outcome")
    if implementation is None and (outcome.get("funding_approved") is not None or outcome.get("payment_confirmed") is not None):
        implementation = {"funding_approved": outcome.get("funding_approved"), "payment_confirmed": outcome.get("payment_confirmed")}
    return Reference(
        case_id=case_id,
        case_number=raw.get("case_number"),
        published_disposition=ref.get("summary") or outcome.get("summary") or "Unknown",
        disposition_type=ref.get("disposition_type") or outcome.get("type") or "unknown",
        normalized_label=ref.get("normalized_label"),
        label_status=ref.get("label_status", "UNKNOWN"),
        verification=ref.get("verification", "unverified"),
        evaluation_eligible=ref.get("evaluation_eligible", False),
        source_url=ref.get("source_url") or raw.get("source_url"),
        source_sha256=ref.get("source_sha256"),
        locator=ref.get("locator") or outcome.get("locator"),
        verified_quote=ref.get("verified_quote"),
        date=ref.get("date") or raw.get("date"),
        note=ref.get("note"),
        joint_case_numbers=ref.get("joint_case_numbers", []),
        implementation_outcome=implementation,
    )


def case_numbers(text: str) -> set:
    """'301/1093/2018 & 488/1093/2018' -> {'301/1093/2018', '488/1093/2018'}"""
    return set(re.findall(r"\d+/\d{4}/\d{4}", text or ""))


def build_leads(rows: list, cases: list) -> list:
    known = {}
    for case in cases:
        for number in case_numbers(case.get("case_number")):
            known[number] = case["id"]
    leads = []
    for i, row in enumerate(rows, 1):
        number = (row.get("Case no.") or "").strip()
        source = (row.get("Source") or "").strip()
        flags = []
        if source in {"Order PDF", "News report", "Pathways to Access", "Indian Kanoon", ""}:
            flags.append("generic_source_label")
        if not number or number.startswith("(") or "x" in number.lower():
            flags.append("incomplete_case_id")
        linked = sorted({known[n] for n in case_numbers(number) if n in known})
        if linked:
            flags.append("duplicate_of_case_record")
        if "G01" in linked:
            flags.append("outdated_status_later_order_16_10_2025")
        leads.append({"lead_id": f"L{i:02d}", "verification_status": "unverified_lead", "flags": flags,
                      "linked_case_ids": linked, "row": row})
    return leads


def run(root=ROOT):
    data = root / "data"
    dataset = _load(root / "assistive_device_dataset.json")
    excerpts = _load(data / "curated" / "excerpts.json")
    references = _load(data / "curated" / "references.json")
    cases = list(dataset["cases"])
    # Curated-only cases (G01) carry their own pre-decision record.
    for cid, cur in excerpts.items():
        if not cid.startswith("_") and "case" in cur:
            cases.append({"id": cid, **cur["case"]})
    for raw in cases:
        cid = raw["id"]
        _dump(data / "cases" / f"{cid}.json", build_input(raw, excerpts.get(cid, {})).model_dump())
        _dump(data / "answer_key" / f"{cid}.json", build_reference(cid, raw, references.get(cid, {})).model_dump())
    with open(data / "leads" / "starter_leads.csv", encoding="utf-8-sig", newline="") as f:
        leads = build_leads(list(csv.DictReader(f)), cases)
    _dump(data / "leads" / "leads.json", leads)
    return len(cases), len(leads)


if __name__ == "__main__":
    n_cases, n_leads = run()
    print(f"Wrote {n_cases} case inputs, {n_cases} answer keys, {n_leads} research leads (unverified).")
