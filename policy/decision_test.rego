# Synthetic inputs only.
package assistive_test

import rego.v1

import data.assistive

policy := {
	"id": "P", "title": "synthetic", "verification": "verified", "effective_from": "2020-01-01", "effective_to": null,
	"allows_exception": true, "conditions": [{"topic": "rx", "required_value": "valid"}],
}

quote(id, party, type, topic, value) := {"id": id, "kind": "verified_quote", "party": party, "claim": {"type": type, "topic": topic, "value": value}}

case(evidence) := {"date": "2025-01-01", "claims_reviewed": true, "evidence": evidence, "policy_refs": [{"id": "P", "title": "synthetic"}], "missing_information": []}

run(c, p) := out if {
	out := assistive.decision with input as {"case": c, "policies": p}
}

record_ok := quote("E1", "record", "condition", "rx", "valid")

record_bad := quote("E1", "record", "condition", "rx", "expired")

restriction := quote("E2", "respondent", "restriction_cited", "pay", "no")

ground := quote("E3", "applicant", "exception_ground", "access", "unavailable")

test_approve_needs_established_record if run(case([record_ok]), [policy]).rule_id == "R-APPROVE"

test_party_statement_is_only_a_claim if run(case([quote("E1", "applicant", "condition", "rx", "valid")]), [policy]).recommendation == "NEEDS_HUMAN_REVIEW"

test_summary_is_not_verified if run(case([object.union(record_ok, {"kind": "summary"})]), [policy]).recommendation == "NEEDS_HUMAN_REVIEW"

test_deny if run(case([record_bad]), [policy]).recommendation == "DENY"

test_consider_exception if run(case([record_bad, restriction, ground]), [policy]).recommendation == "CONSIDER_EXCEPTION"

test_no_exception_if_policy_forbids if run(case([record_bad, restriction, ground]), [object.union(policy, {"allows_exception": false})]).recommendation == "NEEDS_HUMAN_REVIEW"

test_authorized_exception_goes_to_review if {
	done := quote("E4", "record", "exception_authorized", "auth", "granted")
	run(case([record_bad, restriction, ground, done]), [policy]).rule_id == "R-ALREADY-AUTHORIZED"
}

test_missing_policy if {
	out := run(case([record_ok]), [])
	out.rule_id == "R-POLICY"
	out.policy_issues[0].issue == "not_on_file"
}

test_unverified_policy if run(case([record_ok]), [object.union(policy, {"verification": "unverified"})]).policy_issues[0].issue == "unverified_copy"

test_policy_not_yet_effective if run(case([record_ok]), [object.union(policy, {"effective_from": "2026-01-01"})]).policy_issues[0].issue == "date_not_applicable"

test_policy_expired if run(case([record_ok]), [object.union(policy, {"effective_to": "2021-01-01"})]).policy_issues[0].issue == "date_not_applicable"

test_blocking_gap if {
	c := object.union(case([record_ok]), {"missing_information": [{"key": "original_decision", "blocking": true}]})
	run(c, [policy]).rule_id == "R-GAP"
}

test_policy_on_file_closes_policy_gap if {
	c := object.union(case([record_ok]), {"missing_information": [{"key": "operative_policy", "blocking": true}]})
	run(c, [policy]).rule_id == "R-APPROVE"
}

test_conflict_keeps_both_and_blocks if {
	out := run(case([record_ok, quote("E2", "respondent", "fact", "rx", "forged")]), [policy])
	out.conflicts[0].evidence_ids == ["E1", "E2"]
	out.recommendation == "NEEDS_HUMAN_REVIEW"
}

test_bad_citation if run(case([record_ok, {"id": "E9", "kind": "unverified_quote", "party": "record", "claim": null}]), [policy]).rule_id == "R-CITATION"

test_unreviewed_tags if run(object.union(case([record_ok]), {"claims_reviewed": false}), [policy]).rule_id == "R-UNREVIEWED"

test_clashing_policies_go_to_a_person if {
	other := object.union(policy, {"id": "Q", "conditions": [{"topic": "rx", "required_value": "not_needed"}]})
	refs := {"policy_refs": [{"id": "P", "title": "synthetic"}, {"id": "Q", "title": "synthetic"}]}
	run(object.union(case([record_ok]), refs), [policy, other]).rule_id == "R-POLICY-CLASH"
}
