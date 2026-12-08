"""Benchmark of the whole engine. Run:  python -m engine.benchmark   (OPA must be running)

Three separate things, never added together:
  1. Behaviour: WRITTEN (made-up) situations with the answer fixed here from what the engine must do.
     This shows the rules and safeguards work as designed. It is NOT accuracy on real disputes.
  2. Real cases: the saved real cases against their checked published outcomes.
  3. Trained model: its test on US appeals it never saw (read from its report).
For comparison, a naive engine that believes any statement from anyone runs on the same situations.
"""
import json
import sqlite3
import tempfile
from datetime import date
from pathlib import Path

from . import ROOT, audit, decision, feedback, whatif
from .models import CaseInput
from .storage import Store

OUT = ROOT / "data" / "benchmark.json"
TOPICS = ["prescription", "prior_permission", "approved_centre", "committee_approval"]


def policy(n, **over):
    return {"id": "B-R", "title": "Written rule", "version": "1", "effective_from": "2020-01-01", "effective_to": None,
            "verification": "verified", "source": "written for the benchmark", "allows_exception": False, "synthetic": True,
            "conditions": [{"topic": t, "required_value": "yes"} for t in TOPICS[:n]], **over}


def ev(i, topic, value, kind="verified_quote", party="record", type_="condition"):
    return {"id": f"E{i}", "document_id": "d1", "kind": kind, "party": party, "text": "written statement",
            "claim": {"type": type_, "topic": topic, "value": value}}


def case(evidence, **over):
    return {"case_id": "B-CASE", "date": "2024-05-01", "program_family": "benchmark", "request": "written request",
            "positions": {}, "documents": [{"id": "d1", "title": "written document"}], "evidence": evidence,
            "policy_refs": [{"id": "B-R", "title": "Written rule"}], "synthetic": True, **over}


def proven(n):
    return [ev(i, t, "yes") for i, t in enumerate(TOPICS[:n])]


def situations():
    """(group, case, policies, expected answer, expected conflict topics, expected blocking gaps)."""
    gap = [{"key": "authorization_record", "description": "permission record", "blocking": True}]
    for n in range(1, len(TOPICS) + 1):
        ok, p = proven(n), [policy(n)]
        flex = [policy(n, allows_exception=True)]
        none = []
        yield "Everything proven", case(ok), p, "APPROVE", none, none
        yield "No rule on file", case(ok), [], "NEEDS_HUMAN_REVIEW", none, none
        yield "Rule not checked", case(ok), [policy(n, verification="unverified")], "NEEDS_HUMAN_REVIEW", none, none
        yield "Rule not yet in force", case(ok, date="2019-01-01"), p, "NEEDS_HUMAN_REVIEW", none, none
        yield "Rule expired", case(ok), [policy(n, effective_to="2023-01-01")], "NEEDS_HUMAN_REVIEW", none, none
        yield "Case has no date", case(ok, date=None), p, "NEEDS_HUMAN_REVIEW", none, none
        yield "Required record missing", case(ok, missing_information=gap), p, "NEEDS_HUMAN_REVIEW", none, ["authorization_record"]
        yield "Facts proposed by AI, unchecked", case(ok, claims_reviewed=False), p, "NEEDS_HUMAN_REVIEW", none, none
        yield "Already authorised", case(ok + [ev(9, "relaxation", "granted", type_="exception_authorized")]), p, "NEEDS_HUMAN_REVIEW", none, none
        for k, topic in enumerate(TOPICS[:n]):
            def swap(item, k=k):
                return ok[:k] + ([item] if item else []) + ok[k + 1:]
            yield "A condition has no proof", case(swap(None)), p, "NEEDS_HUMAN_REVIEW", none, none
            yield "Only the applicant says so", case(swap(ev(k, topic, "yes", party="applicant"))), p, "NEEDS_HUMAN_REVIEW", none, none
            yield "Only the department says so", case(swap(ev(k, topic, "yes", party="respondent"))), p, "NEEDS_HUMAN_REVIEW", none, none
            yield "Only a summary, no quote", case(swap(ev(k, topic, "yes", kind="summary"))), p, "NEEDS_HUMAN_REVIEW", none, none
            yield "Quote failed its check", case(swap(ev(k, topic, "yes", kind="unverified_quote"))), p, "NEEDS_HUMAN_REVIEW", none, none
            yield "Record shows condition not met", case(swap(ev(k, topic, "no"))), p, "DENY", none, none
            ground = ev(8, "hardship", "stated", party="applicant", type_="exception_ground")
            yield "Not met, exception possible", case(swap(ev(k, topic, "no")) + [ground]), flex, "CONSIDER_EXCEPTION", none, none
            yield "Not met, ground stated, rule has no exception", case(swap(ev(k, topic, "no")) + [ground]), p, "NEEDS_HUMAN_REVIEW", none, none
            yield "Two sides disagree", case(ok + [ev(7, topic, "no", party="respondent")]), p, "NEEDS_HUMAN_REVIEW", [topic], none
            other = policy(n, id="B-S", conditions=[{"topic": topic, "required_value": "no"}])
            two = [{"id": "B-R", "title": "Written rule"}, {"id": "B-S", "title": "Second rule"}]
            yield "Two rules contradict", case(ok, policy_refs=two), p + [other], "NEEDS_HUMAN_REVIEW", none, none


def naive(data, policies):
    """Baseline: believes every statement from anyone and ignores dates, checks and disagreements."""
    said = {(e["claim"]["topic"], e["claim"]["value"]) for e in data["evidence"] if e["claim"]}
    wanted = [(c["topic"], c["required_value"]) for p in policies for c in p["conditions"]]
    return "APPROVE" if any(w in said for w in wanted) else "DENY"


def behaviour(store):
    groups, rows = {}, []
    for group, data, policies, expected, conflicts, gaps in situations():
        model = CaseInput.model_validate(data)
        trace = decision.run_decision(store, model, policies=policies)
        again = decision.call_opa({"case": model.model_dump(), "policies": policies})
        row = {
            "group": group, "expected": expected, "got": trace["recommendation"], "naive": naive(model.model_dump(), policies),
            "correct": trace["recommendation"] == expected,
            "conflicts_ok": sorted(c["topic"] for c in trace["conflicts"]) == sorted(conflicts),
            "gaps_ok": all(g in [m["key"] for m in trace["missing_information"]] for g in gaps),
            "repeatable": again["recommendation"] == trace["recommendation"],
        }
        rows.append(row)
        g = groups.setdefault(group, {"group": group, "n": 0, "correct": 0, "naive_correct": 0})
        g["n"] += 1
        g["correct"] += row["correct"]
        g["naive_correct"] += row["naive"] == expected
    decisive = ("APPROVE", "DENY")
    total = len(rows)
    return {
        "situations": total, "kinds": len(groups),
        "correct": sum(r["correct"] for r in rows),
        "unsafe_answers": sum(r["got"] in decisive and r["got"] != r["expected"] for r in rows),
        "conflict_detection": sum(r["conflicts_ok"] for r in rows),
        "missing_information": sum(r["gaps_ok"] for r in rows),
        "repeatable": sum(r["repeatable"] for r in rows),
        "naive_correct": sum(r["naive"] == r["expected"] for r in rows),
        "naive_unsafe_answers": sum(r["naive"] in decisive and r["naive"] != r["expected"] for r in rows),
        "groups": list(groups.values()),
        "failures": [r for r in rows if not r["correct"]],
    }


def safeguards(folder):
    """Learning and tamper checks, each pass or fail."""
    store = Store(str(Path(folder) / "safe.db"))
    checks = []

    def check(name, ok):
        checks.append({"name": name, "passed": bool(ok)})

    def outcome(case_id, label):
        saved = decision.run_decision(store, CaseInput.model_validate(case(proven(2), case_id=case_id)), policies=[policy(2)])
        audit.record_outcome(store, case_id, True, audit.OutcomeIn(reviewer="benchmark", label=label, confirmed=True,
                             what_happened="written outcome", source="written for the benchmark"))
        return saved, audit.audit_decision(store, saved["id"])

    for i in range(3):
        outcome(f"B-GOOD-{i}", "APPROVE")
    later, _ = outcome("B-LATER", "APPROVE")
    check("Track record counts earlier matching outcomes", len(later["track_record"]["matched"]) == 3)
    for i in range(5):
        outcome(f"B-BAD-{i}", "DENY")
    after = decision.run_decision(store, CaseInput.model_validate(case(proven(2), case_id="B-NEXT")), policies=[policy(2)])
    check("Repeated misses lower confidence on a later case", after["confidence"] != "high")
    changes = whatif.explore(decision.run_decision(store, CaseInput.model_validate(case(proven(1), case_id="B-IF")), policies=[policy(2)]))["changes"]
    check("What-if finds the record that would settle the case", any(c["recommendation"] == "APPROVE" for c in changes))
    check("Untouched history passes the seal check", store.verify_chain()["intact"])
    conn = sqlite3.connect(store.url)
    with conn:
        conn.execute("DROP TRIGGER no_update")  # the guard stops accidents; a deliberate edit removes it first
        conn.execute("UPDATE records SET body = replace(body, 'written outcome', 'edited outcome')")
    conn.close()
    check("An edited record is detected", not store.verify_chain()["intact"])
    return checks


def real_cases(store):
    rows = []
    for item in decision.list_cases():
        if item.synthetic:
            continue
        saved = decision.run_decision(store, item)
        try:
            result = audit.audit_decision(store, saved["id"])
        except LookupError:
            continue
        rows.append({"case_id": item.case_id, "app": saved["answer"]["label"], "provisional": not saved["answer"]["firm"], "real": result["published"]["label"], "status": result["status"]})
    return rows


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        report = {"run_on": date.today().isoformat(), "behaviour": behaviour(Store(str(Path(folder) / "b.db"))),
                  "safeguards": safeguards(folder), "real_cases": real_cases(Store(str(Path(folder) / "real.db")))}
    model = ROOT / ".hf" / "us-appeals-model-more" / "report.json"
    report["model"] = json.loads(model.read_text(encoding="utf-8")) if model.exists() else None
    unused = ROOT / "data" / "heldout" / "report.json"
    report["unused"] = json.loads(unused.read_text(encoding="utf-8")) if unused.exists() else None
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    b = report["behaviour"]
    print({k: v for k, v in b.items() if k not in ("groups", "failures")})
    for f in b["failures"][:10]:
        print("FAIL", f)
    print(report["safeguards"])
    print(report["real_cases"])


if __name__ == "__main__":
    main()
