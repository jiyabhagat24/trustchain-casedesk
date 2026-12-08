"""Engine, audit and learning tests. TEST-F0x cases are SYNTHETIC fixtures, never part of real evaluation."""
import json
import shutil

import pytest

from engine import ROOT, audit, decision, extraction, feedback
from engine.evaluate import evaluate
from engine.importer import build_leads
from engine.models import FeedbackIn

REAL = sorted(["C01", "C02", "C03", "C04", "C05", "CCPD-10711", "CCPD-11068", "CCPD-11439", "G01"])


def reference(case_id):
    return json.loads((ROOT / "data" / "answer_key" / f"{case_id}.json").read_text(encoding="utf-8"))


def answer_strings(case_id):
    ref = reference(case_id)
    return [s for s in (ref["published_disposition"], ref["verified_quote"]) if s]


def run(store, case_id):
    return decision.run_decision(store, decision.load_case(case_id))


def audited(store, case_id):
    trace = run(store, case_id)
    return trace, audit.audit_decision(store, trace["id"])


def confirm(store, trace, **extra):
    return feedback.submit(store, trace["id"], FeedbackIn(action="confirm", reviewer="Test reviewer", **extra))


def test_provisional_answer_warns_when_the_unseen_test_is_no_better_than_guessing(monkeypatch, tmp_path, store):
    from engine import heldout
    monkeypatch.setattr(heldout, "OUT", tmp_path / "report.json")
    warned = lambda: any("no better than always guessing" in a for a in run(store, "C02")["answer"]["assumes"])
    report = {"method": heldout.fingerprint(), "run": 12, "all": {"right": 2, "score": 0.167}, "always_guess_common": 0.417}
    heldout.OUT.write_text(json.dumps(report), encoding="utf-8")
    assert not run(store, "C02")["answer"]["firm"] and warned()
    heldout.OUT.write_text(json.dumps({**report, "all": {"right": 9, "score": 0.75}}), encoding="utf-8")
    assert not warned()
    heldout.OUT.write_text(json.dumps({**report, "method": "changed"}), encoding="utf-8")
    assert not warned()


def test_prediction_works_without_answer_key(monkeypatch, tmp_path, store):
    for folder in ("cases", "policies"):
        shutil.copytree(ROOT / "data" / folder, tmp_path / "data" / folder)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    trace = run(store, "C02")
    assert trace["recommendation"] == "NEEDS_HUMAN_REVIEW" and store.get(trace["id"], "decision")
    with pytest.raises(audit.ReferenceMissing):
        audit.audit_decision(store, trace["id"])


@pytest.mark.parametrize("case_id", REAL)
def test_case_input_and_prompt_exclude_the_published_outcome(case_id):
    case = decision.load_case(case_id)
    blocks = [{"page": e.page or 1, "text": e.text, "bbox": None} for e in case.evidence]
    for text in (case.model_dump_json(), extraction.build_prompt(blocks)):
        flat = extraction.normalise(text)
        for answer in answer_strings(case_id):
            assert extraction.normalise(answer) not in flat
        assert "reference_outcome" not in flat and "normalized_label" not in flat


def test_c02_missing_policy_goes_to_review_and_is_logged(store, caplog):
    trace = decision.run_decision(store, decision.load_case("C02"), policies=[])  # whatever rules are saved on this machine
    assert (trace["recommendation"], trace["rule_id"], trace["confidence"]) == ("NEEDS_HUMAN_REVIEW", "R-POLICY", "low")
    assert trace["policy_issues"][0]["issue"] == "not_on_file"
    assert any(m["key"] == "operative_policy" for m in trace["missing_information"])
    assert "not_on_file" in caplog.text


def test_conflicting_claims_keep_both_sources(store):
    trace = run(store, "C02")
    conflict = next(c for c in trace["conflicts"] if c["topic"] == "prior_permission")
    evidence = {e["id"]: e for e in trace["case_snapshot"]["evidence"]}
    assert len(conflict["evidence_ids"]) == 2
    assert all(evidence[i]["source_url"] and evidence[i]["page"] for i in conflict["evidence_ids"])
    graph = decision.graph(trace)
    ids = {n["id"] for n in graph["nodes"]}
    assert all(e["source"] in ids and e["target"] in ids for e in graph["edges"])
    assert {n["kind"] for n in graph["nodes"]} == {"document", "claim", "rule", "conflict", "recommendation"}


def test_date_inapplicable_policy_triggers_review(store, fixtures_on):
    case = decision.load_case("TEST-F01")
    policies = [p for p in decision.load_policies(synthetic=True) if p["id"] == "SYN-POLICY"]
    policies[0].update(effective_from="2026-01-01", effective_to=None)  # after the 2025 case date
    trace = decision.run_decision(store, case, policies=policies)
    assert trace["recommendation"] == "NEEDS_HUMAN_REVIEW"
    assert trace["policy_issues"][0]["issue"] == "date_not_applicable"


def test_invalid_citation_is_flagged_and_not_trusted(store, fixtures_on):
    blocks = [{"page": 1, "text": "The register shows a valid\nprescription on file.", "bbox": [0.1, 0.1, 0.9, 0.2]}]
    assert extraction.verify_quote("register shows a VALID prescription", 1, blocks) == (True, [0.1, 0.1, 0.9, 0.2])
    assert extraction.verify_quote("register shows a valid prescription", 2, blocks)[0] is False
    claim = dict(party="record", paragraph=None, claim_type="condition", topic="prescription", value="valid", page=1)
    found = extraction.Extraction(request="q", applicant_position="a", respondent_position="r", possible_conflicts=[],
                                  missing_information=[], policy_references=[{"id": "SYN-POLICY", "title": "t"}],
                                  claims=[extraction.XClaim(quote="the payment was already approved in full", **claim)])
    case = extraction.to_case(found, blocks, case_id="X1", date="2025-01-15", program_family="synthetic", document={"id": "D1", "title": "t"})
    assert case.evidence[0].kind == "unverified_quote"
    trace = decision.run_decision(store, case.model_copy(update={"synthetic": True}))
    assert (trace["rule_id"], trace["flagged_citations"]) == ("R-CITATION", ["E1"])


def test_ai_tagged_claims_cannot_be_approved(store, fixtures_on):
    case = decision.load_case("TEST-F01").model_copy(update={"claims_reviewed": False})
    assert decision.run_decision(store, case)["rule_id"] == "R-UNREVIEWED"


def test_ruling_text_is_cut_even_on_the_same_page():
    blocks = [{"page": 3, "text": "Respondent said X. On the basis of information, the Court orders Y.", "bbox": None},
              {"page": 3, "text": "Ordered accordingly.", "bbox": None}]
    kept = extraction.pre_decision(blocks, "On the basis of information")
    assert [b["text"] for b in kept] == ["Respondent said X."]
    with pytest.raises(extraction.LeakRisk):
        extraction.pre_decision(blocks)  # no marker: ruling phrases detected
    with pytest.raises(extraction.LeakRisk):
        extraction.pre_decision(blocks, "marker that is not there")


def test_approve_against_consider_exception_is_a_mismatch(store, fixtures_on):
    trace, result = audited(store, "TEST-F01")
    assert (trace["recommendation"], trace["confidence"]) == ("APPROVE", "medium")
    assert result["status"] == "mismatch"
    assert {"remedy_overstated", "missing_qualifying_evidence"} <= {s["type"] for s in result["suggested_attributions"]}


def test_review_and_unmapped_references_are_reported(store):
    trace, result = audited(store, "C02")  # proof is not enough, so only a provisional answer is compared
    assert trace["recommendation"] == "NEEDS_HUMAN_REVIEW" and result["status"] == "match" and result["predicted"]["provisional"]
    for case_id in ("C01", "C03", "C04", "C05", "G01"):
        assert audited(store, case_id)[1]["status"] == "not_evaluable"
    assert audited(store, "C04")[1]["implementation_outcome"]["payment_confirmed"] is None


def test_repeated_audit_and_feedback_do_not_duplicate(store, fixtures_on):
    trace, first = audited(store, "TEST-F01")
    assert audit.audit_decision(store, trace["id"])["id"] == first["id"]
    one, created = confirm(store, trace)
    two, created_again = confirm(store, trace)
    assert created and not created_again and one["id"] == two["id"]
    assert len(store.find("audit")) == len(store.find("feedback")) == 1


def test_unverified_attribution_changes_nothing(store, fixtures_on):
    audited(store, "TEST-F01")  # suggested only, never confirmed
    assert run(store, "TEST-F02")["recommendation"] == "APPROVE"


def test_verified_feedback_changes_only_comparable_later_cases(store, fixtures_on):
    before_f02 = run(store, "TEST-F02")
    first, _ = audited(store, "TEST-F01")
    fb, _ = confirm(store, first)
    later = run(store, "TEST-F02")
    assert (before_f02["confidence"], later["confidence"]) == ("medium", "low")
    assert (later["recommendation"], later["rule_id"], later["policy_recommendation"]) == ("NEEDS_HUMAN_REVIEW", "R-FEEDBACK", "APPROVE")
    assert later["feedback_applied"][0]["feedback_id"] == fb["id"]
    assert any(fb["id"] in reason for reason in later["confidence_reasons"])
    control = run(store, "TEST-F03")
    assert (control["recommendation"], control["confidence"], control["feedback_applied"]) == ("APPROVE", "high", [])
    assert run(store, "C02")["feedback_applied"] == []  # synthetic feedback never touches real cases
    assert run(store, "TEST-F01")["feedback_applied"] == []  # a case does not learn from itself
    assert store.get(first["id"], "decision") == first and store.get(before_f02["id"], "decision") == before_f02


def test_correction_supersedes_and_preserves_history(store, fixtures_on):
    trace, _ = audited(store, "TEST-F01")
    original, _ = confirm(store, trace)
    corrected, _ = feedback.submit(store, trace["id"], FeedbackIn(action="correct", reviewer="Second reviewer",
                                                                  attribution_types=["insufficient_information"]))
    assert corrected["supersedes"] == original["id"] and len(store.find("feedback")) == 2
    assert run(store, "TEST-F02")["recommendation"] == "APPROVE"


def test_feedback_needs_a_mismatch(store):
    trace, _ = audited(store, "C02")
    with pytest.raises(feedback.FeedbackError):
        confirm(store, trace)


def test_joint_order_is_deduplicated_and_leads_stay_unverified():
    import csv

    with open(ROOT / "data" / "leads" / "starter_leads.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    cases = json.loads((ROOT / "assistive_device_dataset.json").read_text(encoding="utf-8"))["cases"]
    leads = build_leads(rows, cases + [{"id": "G01", "case_number": "15001/1101/2023"}])
    assert len(leads) == 19 and all(l["verification_status"] == "unverified_lead" for l in leads)
    assert leads[0]["linked_case_ids"] == ["C01"]
    assert "outdated_status_later_order_16_10_2025" in leads[1]["flags"]
    assert "incomplete_case_id" in leads[2]["flags"]


def test_real_evaluation_counts_exclude_fixtures(fixtures_on):
    rows = evaluate()
    assert sorted(r[1] for r in rows) == REAL


def test_c02_rules_reach_consider_exception_once_a_policy_is_on_file(store):
    """WHAT-IF with a SYNTHETIC stand-in for the missing 2009 memo. Not a real-case result."""
    stand_in = {"id": "MOHFW-OM-2009-06-12", "title": "SYNTHETIC stand-in", "version": "test", "effective_from": "2009-06-12",
                "effective_to": None, "verification": "verified", "source": "test", "allows_exception": True, "conditions": []}
    trace = decision.run_decision(store, decision.load_case("C02"), policies=[stand_in])
    assert (trace["recommendation"], trace["rule_id"]) == ("CONSIDER_EXCEPTION", "R-EXCEPTION")
    assert trace["confidence"] == "medium"
    assert not any(m["key"] == "operative_policy" for m in trace["missing_information"])


def test_ccpd_training_text_never_includes_the_ruling():
    from engine.ccpd import excluded, is_excluded, split_order
    arguments = "The complainant asked for a hearing aid and the office replied. " * 8
    order = f"Case No. 1\n1. Gist of Complaint:\n{arguments}\n%s\n5.1 The respondent shall pay.\n"
    for heading in ("5. Observations & Recommendations:", "4. Hearing:", "4. Record of Proceedings of the Hearing", "Hearing (I):"):
        before, ruling = split_order(order % heading)
        assert "shall pay" not in before and "shall pay" in ruling
    assert split_order(order % "no heading here") is None
    assert split_order((order % "5. Observations:").replace("replied.", "replied. The case is disposed of.")) is None
    assert is_excluded("15001/1101/2023", excluded())  # G01 is a test case


def test_confidence_is_not_high_while_requirements_or_checks_are_open():
    from engine import decision
    from engine.benchmark import case, policy, proven
    from engine.models import CaseInput

    def level(data):
        model = CaseInput.model_validate(data)
        return decision.confidence(model, decision.call_opa({"case": model.model_dump(), "policies": [policy(2)]}))

    assert level(case(proven(2)))[0] == "high"
    assert level(case(proven(1)))[0] == "medium"  # one of two requirements has no evidence
    assert level({**case(proven(2)), "claims_reviewed": False})[0] == "medium"
