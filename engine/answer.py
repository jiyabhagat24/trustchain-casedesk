"""The engine's own answer for every claim.

FIRM: official proof settled it (the OPA rules).
PROVISIONAL: the rules could not, so the engine decides from what has been STATED, by anyone, proven or not.
It is always labelled as such and may well be wrong. It reads only the case input, never a published outcome.
"""
from .models import CaseInput

METHOD = "2"
# Real cases whose results were seen while this method was written or changed. Scores on them prove nothing.
BUILT_ON = {"C02", "CCPD-10711", "CCPD-11068", "CCPD-11439"}


def answer(trace: dict, case: CaseInput, policies: list) -> dict:
    if trace["recommendation"] != "NEEDS_HUMAN_REVIEW":
        return {"label": trace["recommendation"], "rule_id": trace["rule_id"], "firm": True, "method": METHOD, "basis": trace["reason"],
                "evidence_ids": trace["relied_on"], "assumes": []}

    said = [e for e in case.evidence if e.claim and e.kind != "unverified_quote"]
    ids = lambda *types: [e.id for e in said if e.claim.type in types]

    def give(label, rule, basis, used):
        assumes = ["Statements are taken as true although official proof has not established them."]
        if trace["conflicts"]:
            assumes.append("The sides disagree on: " + ", ".join(c["topic"].replace("_", " ") for c in trace["conflicts"]) + ".")
        if trace["policy_issues"]:
            assumes.append("A rule this case relies on is not on file or not checked.")
        if not case.claims_reviewed:
            assumes.append("The key points were picked out by AI and no person has checked them.")
        gaps = [m["description"] for m in trace["missing_information"]]
        if gaps:
            assumes.append("Still missing: " + "; ".join(gaps) + ".")
        return {"label": label, "rule_id": rule, "firm": False, "method": METHOD, "basis": basis, "evidence_ids": used, "assumes": assumes}

    def none(basis):
        return {"label": "NEEDS_HUMAN_REVIEW", "rule_id": "P-NONE", "firm": False, "method": METHOD, "basis": basis, "evidence_ids": [], "assumes": []}

    if trace["rule_id"] == "R-FEEDBACK":
        return none("The app has been wrong on a similar case before, so it holds back.")
    if case.category in ("grouped_summary", "procurement") or case.program_family == "procurement":
        return none("This is not one person's claim, so there is nothing to approve or refuse.")

    refs = {r.id for r in case.policy_refs}
    wanted = {c["topic"]: c["required_value"] for p in policies if p["id"] in refs for c in p["conditions"]}
    claimed = {t: {e.claim.value for e in said if e.claim.type == "condition" and e.claim.topic == t} for t in wanted}
    restrictions, grounds = ids("restriction_cited"), ids("exception_ground", "exception_route")

    if ids("exception_authorized"):
        return give("APPROVE", "P-AUTHORIZED", "It is stated that an exception was already approved.", ids("exception_authorized"))
    if restrictions and grounds:
        return give("CONSIDER_EXCEPTION", "P-EXCEPTION",
                    "A reason to refuse is stated, and so is a reason or route for relaxing it.", restrictions + grounds)
    if wanted and all(claimed[t] == {v} for t, v in wanted.items()):
        return give("APPROVE", "P-CONDITIONS-MET", "Every rule condition is stated to be met.", ids("condition"))
    failed = any(claimed[t] and v not in claimed[t] for t, v in wanted.items())
    if failed and not grounds:
        return give("DENY", "P-CONDITION-FAILED", "A rule condition is stated not to be met, and no reason for an exception is given.", ids("condition"))
    if restrictions:
        return give("DENY", "P-RESTRICTION", "A reason to refuse is stated and nothing is said against it.", restrictions)
    asked_only = all(e.party == "applicant" and e.claim.type == "exception_ground" for e in said if e.id in grounds)
    if grounds and (failed or not asked_only):
        return give("CONSIDER_EXCEPTION", "P-GROUND", "A reason or route for an exception is stated.", grounds)
    applicant = [e.id for e in said if e.party == "applicant"]
    if applicant:
        return give("APPROVE", "P-UNOPPOSED", "The applicant's points are stated and no reason to refuse appears.", applicant)
    return none("The case has no key points to decide from.")
