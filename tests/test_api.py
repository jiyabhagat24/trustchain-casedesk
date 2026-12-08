import pytest
from fastapi.testclient import TestClient

from engine import api
from engine.storage import Store

from .test_engine import answer_strings


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = Store(str(tmp_path / "api.db"))
    monkeypatch.setattr(api, "store", lambda: db)
    return TestClient(api.app)


def test_pre_decision_responses_exclude_the_reference(client):
    bodies = [client.get("/cases").text, client.get("/cases/C02").text]
    trace = client.post("/cases/C02/decisions")
    assert trace.status_code == 201
    did = trace.json()["id"]
    bodies += [trace.text, client.get(f"/decisions/{did}").text, client.get(f"/decisions/{did}/graph").text,
               client.get(f"/decisions/{did}/trace").text, client.get("/cases/C02/history").text]
    for body in bodies:
        for answer in answer_strings("C02"):
            assert answer not in body
    result = client.post(f"/decisions/{did}/audit").json()
    assert result["status"] == "match" and result["predicted"]["provisional"] and result["published"]["label"] == "CONSIDER_EXCEPTION"
    assert client.get(f"/decisions/{did}/trace").json()["audits"][0]["id"] == result["id"]


def test_failure_paths_give_useful_errors(client, monkeypatch):
    assert "No case input" in client.get("/cases/NOPE").json()["detail"]
    assert client.post("/decisions/dec-missing/audit").status_code == 404
    assert client.post("/cases", json={"case_id": "Z1"}).status_code == 422
    assert client.post("/cases", json={"case_id": "C02", "program_family": "x", "request": "r", "positions": {},
                                       "evidence": []}).status_code == 409
    pdf = client.post("/cases/ingest-pdf", data={"case_id": "P1", "date": "2020-01-01", "pages": "1"},
                      files={"file": ("a.pdf", b"%PDF-1.4 test", "application/pdf")})
    assert pdf.status_code == 503 and "tagged-JSON" in pdf.json()["detail"]
    bad = client.post("/cases/ingest-pdf", data={"case_id": "P1", "date": "2020-01-01", "pages": "1"},
                      files={"file": ("a.txt", b"hello", "text/plain")})
    assert bad.status_code == 422
    did = client.post("/cases/C02/decisions").json()["id"]
    assert client.post(f"/decisions/{did}/feedback", json={"action": "confirm", "reviewer": "r"}).status_code == 409
    monkeypatch.setenv("OPA_URL", "http://127.0.0.1:9")
    down = client.post("/cases/C02/decisions")
    assert down.status_code == 503 and "opa run" in down.json()["detail"]
    assert client.get("/status").json()["opa"]["available"] is False


def test_uploader_cannot_declare_its_own_quote_verified(client):
    case = {"case_id": "UP-1", "date": "2020-01-01", "program_family": "medical_reimbursement", "request": "r", "positions": {},
            "evidence": [{"id": "E1", "document_id": "D1", "kind": "verified_quote", "party": "record", "text": "trust me, approved"}]}
    assert client.post("/cases", json=case).json()["evidence"][0]["kind"] == "unverified_quote"
    assert client.post("/cases/UP-1/decisions").json()["rule_id"] == "R-CITATION"
    with_answer = {**case, "case_id": "UP-2", "reference_outcome": "APPROVE"}
    assert client.post("/cases", json=with_answer).status_code == 422


def test_missing_reference_is_reported_clearly(client):
    case = {"case_id": "UP-3", "program_family": "x", "request": "r", "positions": {}, "evidence": []}
    client.post("/cases", json=case)
    did = client.post("/cases/UP-3/decisions").json()["id"]
    response = client.post(f"/decisions/{did}/audit")
    assert response.status_code == 404 and "No reference outcome" in response.json()["detail"]


def test_background_pdf_job_adds_a_case(client, monkeypatch, tmp_path):
    """Docling and OpenAI are replaced with SYNTHETIC stand-ins; nothing leaves the machine."""
    import time

    from engine import extraction
    monkeypatch.setenv("ENABLE_HOSTED_AI", "true")

    ready = {"available": True, "detail": "stub"}
    monkeypatch.setattr(extraction, "status", lambda: {"docling": ready, "openai": ready})
    monkeypatch.setattr(api, "documents_dir", lambda: tmp_path / "docs")
    monkeypatch.setattr(extraction, "docling_blocks", lambda path, pages: [{"page": 1, "text": "SYNTHETIC claim text here.", "bbox": None}])
    found = extraction.Extraction(request="q", applicant_position="a", respondent_position="r", claims=[], possible_conflicts=[],
                                  missing_information=[], policy_references=[])
    monkeypatch.setattr(extraction, "openai_extract", lambda blocks: found)

    def upload(case_id, **extra):
        data = {"case_id": case_id, "date": "2020-01-01", "pages": "1", **extra}
        job = client.post("/ingest-jobs", data=data, files={"file": ("a.pdf", b"%PDF-1.4 test", "application/pdf")})
        assert job.status_code == 202
        for _ in range(100):
            state = client.get(f"/ingest-jobs/{job.json()['job_id']}").json()
            if state["status"] != "running":
                return state
            time.sleep(0.05)

    assert upload("JOB-1")["status"] == "done"
    assert client.get("/cases/JOB-1").status_code == 200
    failed = upload("JOB-2", stop_before="not on the page")
    assert failed["status"] == "failed" and "marker" in failed["step"]
    assert client.get("/cases/JOB-2").status_code == 404
    assert client.get("/ingest-jobs/nope").status_code == 404


def test_add_rule_and_list_only_added_cases(client, monkeypatch, tmp_path):
    """SYNTHETIC rule, written to a temporary folder."""
    monkeypatch.setenv("SHOW_SAMPLE_CASES", "false")
    assert client.get("/cases").json() == []
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    case = {"case_id": "UP-9", "date": "2020-01-01", "program_family": "x", "request": "r", "positions": {}, "evidence": [],
            "policy_refs": [{"id": "../Memo 1/2020", "title": "SYNTHETIC memo"}]}
    assert client.post("/cases", json=case).status_code == 201
    assert [c["case_id"] for c in client.get("/cases").json()] == ["UP-9"]
    assert client.get("/policies").json()["wanted"][0]["cases"] == ["UP-9"]
    assert client.post("/cases/UP-9/decisions").json()["rule_id"] == "R-POLICY"
    rule = {"id": "../Memo 1/2020", "title": "SYNTHETIC memo", "version": "1", "effective_from": "2019-01-01",
            "verification": "verified", "source": "synthetic"}
    assert client.post("/policies", json={**rule, "effective_from": "2019-13-40"}).status_code == 422
    assert client.post("/policies", json={**rule, "effective_to": "2018-01-01"}).status_code == 422
    assert client.post("/policies", json=rule).status_code == 201
    assert client.post("/policies", json=rule).status_code == 409
    assert len(list((tmp_path / "data" / "policies").glob("*.json"))) == 1
    assert client.get("/policies").json()["wanted"] == []
    assert client.post("/cases/UP-9/decisions").json()["rule_id"] != "R-POLICY"


def test_ai_opinion_cannot_approve_without_the_rule_and_is_not_saved(client, monkeypatch):
    """SYNTHETIC stand-in for the AI service; nothing leaves the machine."""
    from types import SimpleNamespace

    import openai

    from engine import opinion

    sent = {}

    def parse(**kwargs):
        sent["text"] = kwargs["input"][1]["content"]
        return SimpleNamespace(output_parsed=opinion.Opinion(suggestion="APPROVE", reasoning="r", evidence_ids=["E1", "E99"],
                                                             how_sure="high", what_would_change_it="w"))

    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    monkeypatch.setenv("ENABLE_HOSTED_AI", "true")
    monkeypatch.setattr(openai, "OpenAI", lambda: SimpleNamespace(responses=SimpleNamespace(parse=parse)))
    monkeypatch.setattr(api.decision, "load_policies", lambda synthetic: [])  # whatever rules are saved on this machine
    result = client.post("/cases/C02/opinion").json()
    assert result["suggestion"] == "NEEDS_HUMAN_REVIEW" and result["evidence_ids"] == ["E1"]
    for answer in answer_strings("C02"):
        assert answer not in sent["text"]
    assert client.get("/cases/C02/history").json()["decisions"] == []


def test_rule_search_sends_only_the_name_and_flags_government_sites(client, monkeypatch):
    """SYNTHETIC stand-in for the search service; nothing leaves the machine."""
    import httpx

    from engine import search

    sent = {}

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {"results": [{"title": "fake", "url": "https://gov.in.example.com/x"}, {"title": "real", "url": "https://cghs.mohfw.gov.in/y"},
                                {"title": "bad", "url": "javascript:alert(1)"}]}

    def post(url, **kwargs):
        sent.update(kwargs["json"])
        return Reply()

    monkeypatch.setenv("TAVILY_API_KEY", "test-placeholder")
    monkeypatch.setattr(search, "httpx", type("H", (), {"post": staticmethod(post), "HTTPError": httpx.HTTPError}))
    found = client.get("/rule-search", params={"name": "Memo X"}).json()
    assert [(r["title"], r["government"]) for r in found] == [("real", True), ("fake", False)]
    assert sent["query"].startswith("Memo X")


def test_imported_rule_is_unchecked_until_marked_and_only_government_links(client, monkeypatch, tmp_path):
    """SYNTHETIC document and AI stand-in; nothing leaves the machine."""
    from engine import importrule, local

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    for bad in ("http://x.gov.in/a.pdf", "https://gov.in.example.com/a.pdf", "https://127.0.0.1/a.pdf"):
        assert client.post("/rule-import", params={"url": bad}).status_code == 503
    monkeypatch.setattr(importrule, "download", lambda url: b"")
    monkeypatch.setattr(importrule, "read_text", lambda raw: "SYNTHETIC memo No. ABC/1 dated 1 May 2020")
    found = importrule.Draft(is_single_rule=True, title="SYNTHETIC", number="ABC/1", issued_on="2020-05-01", effective_from=None, effective_to=None)
    monkeypatch.setattr(local, "ask", lambda *args: found)
    url = {"url": "https://x.gov.in/a.pdf"}
    saved = client.post("/rule-import", params=url)
    assert saved.status_code == 201 and saved.json()["verification"] == "unverified"
    assert client.post("/rule-import", params=url).status_code == 409
    assert client.post("/rule-checked", params={"id": "ABC/1"}).json()["verification"] == "verified"
    found.number = "NOT/IN/TEXT"
    assert client.post("/rule-import", params={"url": "https://x.gov.in/b.pdf"}).status_code == 503


def test_rule_view_shows_pages_inline_and_only_for_government_links(client, monkeypatch):
    """SYNTHETIC blank PDF; nothing leaves the machine."""
    import io

    import pypdfium2 as pdfium

    from engine import importrule

    assert client.get("/rule-view", params={"url": "https://127.0.0.1/a.pdf"}).status_code == 503
    pdf, out = pdfium.PdfDocument.new(), io.BytesIO()
    pdf.new_page(200, 200)
    pdf.save(out)
    monkeypatch.setattr(importrule, "download", lambda url: out.getvalue())
    page = client.get("/rule-view", params={"url": "https://x.gov.in/<b>.pdf"})
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "data:image/jpeg;base64," in page.text and "<b>" not in page.text


def test_duplicate_rules_are_refused(client, monkeypatch, tmp_path):
    """SYNTHETIC rules saved to a temporary folder."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    rule = {"id": "SYN 1/A", "title": "SYNTHETIC rule, one", "version": "1", "effective_from": "2020-01-01",
            "source": "SYNTHETIC", "verification": "unverified", "allows_exception": False, "conditions": []}
    assert client.post("/policies", json=rule).status_code == 201
    assert client.post("/policies", json={**rule, "id": "syn1/a", "title": "Other"}).status_code == 409
    assert client.post("/policies", json={**rule, "id": "SYN-2", "title": "Synthetic Rule One"}).status_code == 409
    assert client.post("/policies", json={**rule, "id": "SYN-3", "effective_from": "2021-01-01"}).status_code == 201


def test_checked_facts_and_rule_conditions_let_the_engine_decide(client, monkeypatch, tmp_path):
    """SYNTHETIC case and rule in a temporary folder."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    case = {"case_id": "UP-R", "date": "2020-06-01", "program_family": "x", "request": "r", "positions": {},
            "policy_refs": [{"id": "OTHER-NAME", "title": "SYNTHETIC"}],
            "evidence": [{"id": "E1", "document_id": "D1", "kind": "summary", "party": "applicant", "text": "SYNTHETIC",
                          "claim": {"type": "fact", "topic": "a", "value": "b"}}]}
    client.post("/cases", json=case)
    rule = {"id": "SYN-R", "title": "SYNTHETIC", "version": "1", "effective_from": "2020-01-01", "source": "SYNTHETIC", "verification": "verified"}
    client.post("/policies", json=rule)
    change = {"id": "SYN-R", "conditions": [{"topic": "Prior permission", "required_value": "Obtained"}], "basis": "SYNTHETIC paragraph 7"}
    assert client.post("/rule-conditions", json={**change, "basis": ""}).status_code == 422
    assert client.post("/rule-conditions", json=change).json()["conditions"] == [{"topic": "prior_permission", "required_value": "obtained"}]
    fact = {"evidence_id": "E1", "party": "record", "claim": {"type": "condition", "topic": "prior_permission", "value": "obtained"}}
    review = {"reviewer": "SYNTHETIC reviewer", "confirmed": True, "facts": [fact], "rule_links": {"OTHER-NAME": "SYN-R"}}
    for bad in ({**review, "confirmed": False}, {**review, "facts": []}, {**review, "rule_links": {"OTHER-NAME": "NOPE"}},
                {**review, "facts": [{**fact, "kind": "verified_quote"}]}):
        assert client.post("/cases/UP-R/review", json=bad).status_code == 422
    assert client.post("/cases/UP-R/review", json=review).status_code == 201
    trace = client.post("/cases/UP-R/decisions").json()
    assert trace["fact_review"]["reviewer"] == "SYNTHETIC reviewer" and trace["applicable_policies"] == ["SYN-R"]
    assert trace["recommendation"] == "NEEDS_HUMAN_REVIEW"  # a summary is not an exact quote, so nothing is proven by it
    assert client.get("/cases/UP-R").json()["reviewed_by"] == "SYNTHETIC reviewer"
    # with an exact quote from an official record, the checked fact settles the rule's condition
    import json
    quoted = {**case, "case_id": "UP-Q", "evidence": [{**case["evidence"][0], "kind": "verified_quote"}]}
    (tmp_path / "data" / "cases").mkdir(parents=True)
    (tmp_path / "data" / "cases" / "UP-Q.json").write_text(json.dumps(quoted), encoding="utf-8")
    assert client.post("/cases/UP-Q/review", json=review).status_code == 201
    assert client.post("/cases/UP-Q/decisions").json()["recommendation"] == "APPROVE"


def test_appeal_signal_is_advisory_and_validated(client, monkeypatch):
    from engine import appeals
    assert client.post("/appeal-signal", json={"background": "too short"}).status_code == 422

    def untrained(_):
        raise FileNotFoundError
    monkeypatch.setattr(appeals, "signal", untrained)
    assert client.post("/appeal-signal", json={"background": "SYNTHETIC patient asked for a wheelchair and was refused."}).status_code == 503


def test_recorded_outcome_track_record_what_if_and_chain(client, monkeypatch, tmp_path):
    """SYNTHETIC case saved to a temporary folder."""
    import json
    import sqlite3
    from engine import decision, feedback
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    case = {"case_id": "SYN-OUT", "program_family": "synthetic_family", "request": "SYNTHETIC request", "positions": {},
            "documents": [{"id": "d1", "title": "SYNTHETIC doc"}], "policy_refs": [{"id": "SYN-R", "title": "SYNTHETIC rule"}],
            "evidence": [{"id": "E1", "document_id": "d1", "kind": "summary", "party": "applicant", "text": "SYNTHETIC",
                          "claim": {"type": "fact", "topic": "x", "value": "y"}}]}
    folder = tmp_path / "data" / "cases"
    folder.mkdir(parents=True)
    (folder / "SYN-OUT.json").write_text(json.dumps(case), encoding="utf-8")
    saved = client.post("/cases/SYN-OUT/decisions").json()
    history = client.get("/cases/SYN-OUT/history").json()
    assert history["actual_outcome_available"] is False
    assert history["actual_outcome_recorded"] is False
    assert client.post(f"/decisions/{saved['id']}/audit").status_code == 404
    body = {"reviewer": "R", "label": "DENY", "what_happened": "SYNTHETIC: it was refused.", "source": "SYNTHETIC order p.1", "confirmed": True}
    assert client.post("/cases/SYN-OUT/outcome", json={**body, "confirmed": False}).status_code == 422
    assert client.post("/cases/SYN-OUT/outcome", json=body).status_code == 201
    history = client.get("/cases/SYN-OUT/history").json()
    assert history["actual_outcome_available"] is True
    assert history["actual_outcome_recorded"] is True
    assert history["audits"] == [] and body["what_happened"] not in str(history)
    audited = client.post(f"/decisions/{saved['id']}/audit").json()
    assert audited["published"]["label"] == "DENY" and "typed in" in audited["explanation"]
    assert client.get(f"/decisions/{saved['id']}/whatif").status_code == 200
    assert client.get("/audit-chain").json()["intact"]
    db = api.store().url
    with sqlite3.connect(db) as conn:
        conn.execute("DROP TRIGGER no_update")  # an attacker with the file can remove the guard; the seals still catch it
        conn.execute("UPDATE records SET body = replace(body, 'it was refused', 'it was granted') WHERE kind = 'outcome'")
    conn.close()
    assert client.get("/audit-chain").json()["intact"] is False

    trace = {"confidence": "medium", "confidence_reasons": []}
    feedback.apply_track_record(trace, {"rule_id": "R", "matched": ["a", "b", "c"], "missed": []}, False)
    assert trace["confidence"] == "high"
    trace = {"confidence": "low", "confidence_reasons": []}
    feedback.apply_track_record(trace, {"rule_id": "R", "matched": ["a", "b", "c"], "missed": []}, False)
    assert trace["confidence"] == "low"
    trace = {"confidence": "high", "confidence_reasons": []}
    feedback.apply_track_record(trace, {"rule_id": "R", "matched": [], "missed": ["a", "b"]}, False)
    assert trace["confidence"] == "medium"


def test_saved_decision_replays_and_recall_finds_it(client):
    import sqlite3
    trace = client.post("/cases/C02/decisions").json()
    replayed = client.get(f"/decisions/{trace['id']}/replay").json()
    assert replayed["reproduced"] and replayed["input_intact"] and replayed["saved"] == trace["recommendation"]
    cited = trace["case_snapshot"]["policy_refs"][0]["id"]
    assert [d["decision_id"] for d in client.get("/recall", params={"policy_id": cited}).json()["decisions"]] == [trace["id"]]
    assert client.get("/recall", params={"policy_id": "NOT-CITED"}).json()["decisions"] == []
    assert client.get("/recall").status_code == 422
    with sqlite3.connect(api.store().url) as conn, pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE records SET body = body")
    conn.close()


def test_public_demo_blocks_everything_but_looking_and_asking(client, monkeypatch):
    monkeypatch.setenv("PUBLIC_DEMO", "true")
    for path in ("/policies", "/cases", "/cases/X/review", "/cases/X/outcome", "/cases/X/opinion",
                 "/decisions/X/feedback", "/rule-conditions", "/ingest-jobs"):
        assert client.post(path, json={}).status_code == 403, path
    assert client.get("/rule-search?name=abc").status_code == 403
    assert client.get("/rule-view?url=https://x.gov.in/a.pdf").status_code == 403
    assert client.get("/cases").status_code == 200
    assert client.post("/appeal-signal", json={"background": "short"}).status_code == 422


def test_withdrawal_stops_learning_and_newest_deletion_is_detected(client):
    """SYNTHETIC cases only."""
    import sqlite3
    from engine import audit, decision, feedback, practice
    from engine.benchmark import case, policy, proven
    from engine.models import CaseInput, OutcomeIn, WithdrawIn
    store = api.store()
    run = lambda i: decision.run_decision(store, CaseInput.model_validate(case(proven(1), case_id=i)), policies=[policy(1)])
    saved = run("SYN-W")
    audit.record_outcome(store, "SYN-W", True, OutcomeIn(reviewer="r", label="DENY", confirmed=True,
                         what_happened="SYNTHETIC outcome", source="SYNTHETIC source"))
    audit.audit_decision(store, saved["id"])
    assert feedback.track_record(store, run("SYN-X"))["missed"] == ["SYN-W"]
    audit.withdraw_outcome(store, "SYN-W", WithdrawIn(reviewer="r", reason="typed wrongly"))
    assert feedback.track_record(store, run("SYN-Y"))["missed"] == []
    receipt = client.get("/audit-chain").json()["latest"]
    assert client.get("/audit-chain", params={"receipt": receipt}).json()["intact"]
    with sqlite3.connect(store.url) as conn:
        conn.execute("DROP TRIGGER no_delete")
        conn.execute("DELETE FROM records WHERE created_at = (SELECT max(created_at) FROM records)")
    conn.close()
    assert "gone" in client.get("/audit-chain").json()["problem"]
    stories = practice.run()["stories"]
    assert [s["answer"] for s in stories[0]["steps"]][::2] == ["APPROVE", "NEEDS_HUMAN_REVIEW"]
    assert [s["confidence"] for s in stories[1]["steps"]] == ["medium", "high"]


def test_engine_answers_by_itself_and_labels_unproven_answers(client):
    """SYNTHETIC cases only."""
    from engine import audit, decision
    from engine.benchmark import case, ev, policy, proven
    from engine.models import CaseInput, OutcomeIn
    store = api.store()
    def run(name, evidence, **over):
        return decision.run_decision(store, CaseInput.model_validate(case(evidence, case_id=name, **over)), policies=[policy(1)])
    firm = run("SYN-F", proven(1))["answer"]
    assert firm["firm"] and firm["label"] == "APPROVE"
    said = run("SYN-S", [ev(1, "prescription", "no", party="respondent")])
    assert said["recommendation"] == "NEEDS_HUMAN_REVIEW" and said["answer"]["label"] == "DENY" and not said["answer"]["firm"]
    both = run("SYN-B", [ev(1, "r", "x", party="respondent", type_="restriction_cited"), ev(2, "g", "y", party="applicant", type_="exception_ground")])
    assert both["answer"]["label"] == "CONSIDER_EXCEPTION"
    assert run("SYN-N", [])["answer"]["label"] == "NEEDS_HUMAN_REVIEW"
    assert run("SYN-P", [ev(1, "prescription", "yes", party="applicant")], category="ingested_pdf")["answer"]["label"] == "APPROVE"
    audit.record_outcome(store, "SYN-S", True, OutcomeIn(reviewer="r", label="DENY", confirmed=True,
                         what_happened="SYNTHETIC outcome", source="SYNTHETIC source"))
    compared = audit.audit_decision(store, said["id"])
    assert compared["status"] == "match" and compared["predicted"]["provisional"]
    later = run("SYN-L", [ev(1, "prescription", "no", party="respondent")])
    assert later["track_record"]["matched"] == ["SYN-S"]


def test_asking_alone_is_not_an_exception_and_score_is_counted(client):
    """SYNTHETIC cases only."""
    from engine import audit, decision, feedback
    from engine.benchmark import case, ev, policy
    from engine.models import CaseInput, OutcomeIn
    store = api.store()
    def run(name, evidence):
        return decision.run_decision(store, CaseInput.model_validate(case(evidence, case_id=name)), policies=[policy(1)])
    asked = [ev(1, "ask", "x", party="applicant", type_="exception_ground")]
    first = run("SYN-A", asked)
    assert first["answer"]["label"] == "APPROVE" and first["measured"]["score"] is None
    audit.record_outcome(store, "SYN-A", True, OutcomeIn(reviewer="r", label="DENY", confirmed=True,
                         what_happened="SYNTHETIC outcome", source="SYNTHETIC source"))
    audit.audit_decision(store, first["id"])
    later = run("SYN-B", asked)["measured"]
    assert (later["right"], later["total"], later["score"]) == (0, 1, 0.0) and later["high"] > 0.5
    assert feedback.score(3, 4)["low"] < 0.75 < feedback.score(3, 4)["high"]


def test_specialist_helpers_check_what_the_ai_says(client):
    """SYNTHETIC case; the AI service is faked."""
    from types import SimpleNamespace
    from engine import specialists
    from engine.benchmark import case
    from engine.models import CaseInput
    words = "I bought a replacement wheelchair early and want my money back"
    assert client.post("/suggest-helper", json={"text": words}).json()["types"] == ["reimbursement", "repair_replacement"]
    assert client.post("/cases/C02/specialists", json={"types": ["nope"]}).status_code == 422
    data = CaseInput.model_validate(case([{"id": "E1", "document_id": "d1", "kind": "verified_quote", "party": "applicant",
                                           "locator": "p. 2", "text": "The wheelchair bill was Rs 12,000.", "claim": None}]))
    class Fake:
        def parse(self, text_format, **_):
            first, second = list(text_format.model_fields["facts"].annotation.__args__[0].model_fields["item"].annotation.__args__)[1:3]
            facts = [{"item": first, "value": "Rs 12000", "evidence_id": "E1"}, {"item": second, "value": "Rs 99999", "evidence_id": "E1"}]
            return SimpleNamespace(output_parsed=text_format(subtype="unclear", facts=facts))
    out = specialists.run(data, ["reimbursement"], client=SimpleNamespace(responses=Fake()))["helpers"][0]
    assert [f["where"] for f in out["facts"]] == ["p. 2"] and len(out["rejected"]) == 1 and out["needs_reviewer"]
    assert len(out["missing"]) == 5


def test_specialists_drop_unsupported_text_and_number_substrings():
    from engine import specialists

    assert not specialists.supported_answer("provider", "Mobility Centre", "The invoice was issued by the District Hospital.")
    assert not specialists.supported_answer("invoice_amount", "120", "The invoice was for Rs 12,000.")
    assert not specialists.supported_answer("requested_device", "wheelchair", "She requested a hearing aid. The agency offered a wheelchair.")
    assert not specialists.supported_answer("prior_approval", "yes", "Prior permission had not been granted.")
    assert specialists.supported_answer("prior_approval", "no", "Prior permission had not been granted.")
    assert specialists.supported_answer("provider", "District Hospital", "The invoice was issued by the District Hospital.")


def test_local_outcome_prediction_is_saved_without_changing_the_rule_result(client, monkeypatch):
    from engine import audit, decision, local
    from engine.benchmark import case, ev, policy
    from engine.models import CaseInput, OutcomeIn

    db = api.store()
    snapshot = CaseInput.model_validate(case(
        [{**ev(1, "prescription", "yes"), "confirmed": True},
         {**ev(2, "prior_permission", "yes"), "confirmed": False, "text": "UNCHECKED TEXT"}],
        case_id="SYN-PREDICTION",
    ))
    db.add("case", snapshot.case_id, {"case_id": snapshot.case_id, "case": snapshot.model_dump()})
    trace = decision.run_decision(db, snapshot, policies=[policy(1)])
    calls = []

    def predict(system, material, schema, model):
        calls.append(model)
        assert "UNCHECKED TEXT" not in material and "recommendation" not in material
        return schema(suggestion="DENY", reasoning="An independent test signal.", evidence_ids=["E1"],
                      how_sure="low", what_would_change_it="Additional evidence")

    monkeypatch.setattr(local, "ask", predict)
    path = f"/decisions/{trace['id']}/prediction"
    first = client.post(path).json()
    assert first["suggestion"] == "DENY" and first["disagrees"] and first["outcome_comparison"] is None
    assert client.post(path).json()["id"] == first["id"] and len(calls) == 1
    audit.record_outcome(db, snapshot.case_id, True, OutcomeIn(reviewer="Tester", label="DENY", confirmed=True,
                         what_happened="Written outcome", source="Written source"))
    saved = client.get(f"/decisions/{trace['id']}/trace").json()
    assert saved["decision"]["recommendation"] == trace["recommendation"]
    assert saved["local_predictions"][0]["outcome_comparison"]["status"] == "match"


def test_unreadable_page_is_named_and_nothing_is_kept(monkeypatch):
    """SYNTHETIC: a fake reader that finds text on page 1 only."""
    import sys
    import types
    from engine import extraction
    box = types.SimpleNamespace(to_top_left_origin=lambda h: types.SimpleNamespace(l=0, t=0, r=1, b=1))
    spans = []
    class Reader:
        def convert(self, path, page_range):
            spans.append(page_range)
            n = page_range[0]
            item = types.SimpleNamespace(text="Some readable words", prov=[types.SimpleNamespace(page_no=n, bbox=box)])
            return types.SimpleNamespace(document=types.SimpleNamespace(
                iterate_items=lambda: [(item, 0)] if n == 1 else [], pages={n: types.SimpleNamespace(size=types.SimpleNamespace(width=1, height=1))}))
    monkeypatch.setitem(sys.modules, "docling.document_converter", types.SimpleNamespace(DocumentConverter=Reader))
    assert extraction.docling_blocks("x.pdf", [1])
    with pytest.raises(extraction.Unavailable, match=r"page\(s\) 2, 3"):
        extraction.docling_blocks("x.pdf", [1, 2, 3])
    assert spans == [(1, 1), (1, 3)]
    assert [b["page"] for b in extraction.docling_blocks("x.pdf", [1, 3], require_all=False)] == [1]
    assert spans[-2:] == [(1, 1), (3, 3)]
    extraction._converter.cache_clear()


def test_two_documents_that_disagree_are_both_kept(client):
    """SYNTHETIC case."""
    from engine import decision
    from engine.benchmark import case, ev, policy
    from engine.models import CaseInput
    second = {**ev(2, "prescription", "no", party="respondent"), "document_id": "d2"}
    data = case([ev(1, "prescription", "yes"), second], case_id="SYN-TWO", documents=[{"id": "d1", "title": "first"}, {"id": "d2", "title": "second"}])
    trace = decision.run_decision(api.store(), CaseInput.model_validate(data), policies=[policy(1)])
    assert trace["recommendation"] == "NEEDS_HUMAN_REVIEW" and sorted(trace["conflicts"][0]["evidence_ids"]) == ["E1", "E2"]
    assert {e["document_id"] for e in trace["case_snapshot"]["evidence"]} == {"d1", "d2"}
