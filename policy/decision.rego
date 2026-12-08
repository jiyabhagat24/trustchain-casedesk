# Prototype decision rules. These are THIS PROJECT'S rules, not law.
# Bump policy_version on every edit. Nothing here may depend on a case ID or an answer.
package assistive

import rego.v1

policy_version := "v1.2.0"

# ---------- Evidence ----------

claims := [e | some e in input.case.evidence; e.claim != null]

verified := [e | some e in claims; e.kind == "verified_quote"]

bad_citations := sort([e.id | some e in input.case.evidence; e.kind == "unverified_quote"])

# Two claims on one topic with different values. Both sources are kept.
conflicts := sort([c |
	some topic in {e.claim.topic | some e in claims}
	values := {e.claim.value | some e in claims; e.claim.topic == topic}
	count(values) > 1
	c := {
		"topic": topic,
		"values": sort([v | some v in values]),
		"evidence_ids": sort([e.id | some e in claims; e.claim.topic == topic]),
	}
])

conflict_topics := {c.topic | some c in conflicts}

# ---------- Policy applicability and effective dates ----------

registry[p.id] := p if some p in input.policies

date_ok(p) if {
	input.case.date != null
	p.effective_from <= input.case.date
	object.get(p, "effective_to", null) == null
}

date_ok(p) if {
	input.case.date != null
	p.effective_from <= input.case.date
	p.effective_to != null
	input.case.date <= p.effective_to
}

issue_for(ref) := "not_on_file" if not registry[ref.id]

else := "unverified_copy" if registry[ref.id].verification != "verified"

else := "date_not_applicable" if not date_ok(registry[ref.id])

else := "ok"

policy_issues := sort([{"policy_id": ref.id, "title": ref.title, "issue": issue} |
	some ref in input.case.policy_refs
	issue := issue_for(ref)
	issue != "ok"
])

applicable := [registry[ref.id] |
	some ref in input.case.policy_refs
	issue_for(ref) == "ok"
]

policy_problem if count(input.case.policy_refs) == 0

policy_problem if count(policy_issues) > 0

# A "policy copy missing" note is closed once every cited policy is verified and in date.
closed(key) if {
	key == "operative_policy"
	not policy_problem
}

open_gaps := [m | some m in input.case.missing_information; not closed(m.key)]

blocking_gaps := sort([m.key | some m in open_gaps; m.blocking])

# ---------- Facts ----------

# A condition is established only by a verified official-record quote that nobody disputes.
# A party's own statement stays a claim.
established(topic) := {e.claim.value |
	some e in verified
	e.party == "record"
	e.claim.type == "condition"
	e.claim.topic == topic
	not topic in conflict_topics
}

conditions := [c | some p in applicable; some c in p.conditions]

# Two applicable policies demanding different values on one topic. The engine does not pick a winner.
clashes := sort([c |
	some a in applicable
	some b in applicable
	a.id < b.id
	some x in a.conditions
	some y in b.conditions
	x.topic == y.topic
	x.required_value != y.required_value
	c := {"topic": x.topic, "policy_ids": [a.id, b.id]}
])

met(c) if c.required_value in established(c.topic)

failed(c) if {
	some v in established(c.topic)
	v != c.required_value
}

ids_of(type) := sort([e.id | some e in verified; e.claim.type == type])

restrictions := ids_of("restriction_cited")

grounds := ids_of("exception_ground")

routes := ids_of("exception_route")

authorized := [e.id | some e in verified; e.claim.type == "exception_authorized"; e.party == "record"]

condition_evidence := sort([e.id |
	some e in verified
	some c in conditions
	e.claim.type == "condition"
	e.claim.topic == c.topic
])

exception_allowed if {
	some p in applicable
	p.allows_exception
}

restriction_shown if count(restrictions) > 0

restriction_shown if {
	some c in conditions
	failed(c)
}

all_met if {
	count(conditions) > 0
	every c in conditions {
		met(c)
	}
}

any_failed if {
	some c in conditions
	failed(c)
}

# What each requirement of each applicable policy looks like right now, for the reviewer.
status_of(c) := "conflicting" if c.topic in conflict_topics

else := "met" if met(c)

else := "not_met" if failed(c)

else := "missing"

checklist := [{
	"policy_id": p.id, "topic": c.topic, "required_value": c.required_value, "status": status_of(c),
	"evidence_ids": sort([e.id | some e in claims; e.claim.topic == c.topic]),
} |
	some p in applicable
	some c in p.conditions
]

# ---------- Outcome: first matching rule wins; the default is human review ----------

outcome := {"recommendation": "NEEDS_HUMAN_REVIEW", "rule_id": "R-CITATION", "relied_on": bad_citations,
	"reason": "At least one quoted passage failed its source check.",
	"next_step": "Check the flagged citation against the original page, then run again."} if {
	count(bad_citations) > 0
} else := {"recommendation": "NEEDS_HUMAN_REVIEW", "rule_id": "R-POLICY", "relied_on": [],
	"reason": "The policy needed to decide is missing, unverified, or not shown to apply on the case date.",
	"next_step": "Obtain a verified copy of each cited policy and confirm its effective dates."} if {
	policy_problem
} else := {"recommendation": "NEEDS_HUMAN_REVIEW", "rule_id": "R-POLICY-CLASH", "relied_on": [],
	"reason": "Two applicable policies require different things.",
	"next_step": "A reviewer should decide which policy governs this case."} if {
	count(clashes) > 0
} else := {"recommendation": "NEEDS_HUMAN_REVIEW", "rule_id": "R-GAP", "relied_on": [],
	"reason": "Information required to decide is missing.",
	"next_step": "Collect the blocking items listed under missing information."} if {
	count(blocking_gaps) > 0
} else := {"recommendation": "NEEDS_HUMAN_REVIEW", "rule_id": "R-ALREADY-AUTHORIZED", "relied_on": authorized,
	"reason": "The record shows an exception was already authorized; what remains is implementation.",
	"next_step": "A reviewer should check whether the authorization was carried out."} if {
	count(authorized) > 0
} else := {"recommendation": "APPROVE", "rule_id": "R-APPROVE", "relied_on": condition_evidence,
	"reason": "Every condition of the applicable policy is established by undisputed official record.",
	"next_step": "Reviewer to confirm and process under the cited policy."} if {
	all_met
	input.case.claims_reviewed
} else := {"recommendation": "CONSIDER_EXCEPTION", "rule_id": "R-EXCEPTION", "relied_on": array.concat(restrictions, array.concat(grounds, routes)),
	"reason": "A restriction is invoked, a ground for exception is stated, and the applicable policy allows relaxation. No authorization is recorded.",
	"next_step": "Refer to the competent authority to consider relaxation. This is not payment approval."} if {
	exception_allowed
	restriction_shown
	count(grounds) > 0
} else := {"recommendation": "DENY", "rule_id": "R-DENY", "relied_on": condition_evidence,
	"reason": "Undisputed official record shows a required condition is not met and no ground for exception is stated.",
	"next_step": "Reviewer to confirm and give written reasons."} if {
	any_failed
	count(grounds) == 0
	input.case.claims_reviewed
} else := {"recommendation": "NEEDS_HUMAN_REVIEW", "rule_id": "R-UNREVIEWED", "relied_on": condition_evidence,
	"reason": "Claim tags were proposed by a model and no person has checked them, so no approval or denial.",
	"next_step": "A reviewer should check each extracted claim against its quote."} if {
	count(conditions) > 0
	not input.case.claims_reviewed
} else := {"recommendation": "NEEDS_HUMAN_REVIEW", "rule_id": "R-DEFAULT", "relied_on": [],
	"reason": "Verified evidence does not settle the request under the applicable policy.",
	"next_step": "A reviewer should assess the disputed or unproven points."}

decision := object.union(outcome, {
	"policy_version": policy_version,
	"checklist": checklist,
	"conflicts": conflicts,
	"policy_issues": policy_issues,
	"applicable_policies": sort([p.id | some p in applicable]),
	"blocking_gaps": blocking_gaps,
	"open_gaps": open_gaps,
	"flagged_citations": bad_citations,
	"evidence_used": sort([e.id | some e in claims]),
	"signals": {"restriction": restrictions, "exception_ground": grounds, "exception_route": routes},
})
