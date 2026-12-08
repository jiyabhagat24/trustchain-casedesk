"""FastAPI surface. Local single-user tool: no authentication, so keep it bound to 127.0.0.1.

Run:  python -m uvicorn engine.api:app --reload
"""
import base64
import hashlib
import html
import io
import json
import logging
import os
import re
import threading
import uuid
from datetime import date
from functools import lru_cache

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import ValidationError

from . import ROOT, appeals, audit, practice, decision, extraction, feedback, importrule, opinion, replay, review, search, specialists, whatif
from .models import OutcomeIn, WithdrawIn, CaseInput, Condition, FeedbackIn, Policy, AppealText, ReviewIn, RuleConditions, HelperRequest, NeedText
from .storage import Store

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
app = FastAPI(title="Assistive-device decision support", version=decision.ENGINE_VERSION)
MAX_PDF = 20 * 1024 * 1024
# What a stranger may do on a public copy: look, ask for a suggestion, compare, ask the local model. Nothing else,
# so nobody can edit rules, teach it false outcomes, upload files or spend the owner's AI and search keys.
PUBLIC_POSTS = re.compile(r"/cases/[A-Za-z0-9_-]+/decisions|/decisions/[A-Za-z0-9_-]+/audit|/appeal-signal"
                          r"|/review/demo|/review/cases/SYN-[A-Z]+-\d+/resolve")  # the last two touch made-up cases only
PUBLIC_BLOCKED_GETS = ("/rule-search", "/rule-view", "/review/examples")


@app.middleware("http")
async def public_demo(request: Request, call_next):
    if os.getenv("PUBLIC_DEMO", "").lower() in ("1", "true"):
        path = request.url.path
        allowed = (request.method in ("GET", "HEAD") and path not in PUBLIC_BLOCKED_GETS) or (
            request.method == "POST" and PUBLIC_POSTS.fullmatch(path))
        if not allowed:
            return JSONResponse({"detail": "This is turned off in the public demo."}, status_code=403)
    return await call_next(request)


@lru_cache
def store() -> Store:
    return Store()


def _error(status):
    def handler(_: Request, exc: Exception):
        return JSONResponse({"detail": str(exc)}, status_code=status)
    return handler


for kind, code in ((LookupError, 404), (feedback.FeedbackError, 409), (audit.OutcomeExists, 409), (extraction.LeakRisk, 422), (ValidationError, 422),
                   (decision.OpaUnavailable, 503), (extraction.Unavailable, 503)):
    app.add_exception_handler(kind, _error(code))


app.include_router(review.router)


def documents_dir():
    return ROOT / "data" / "documents"


@app.get("/status")
def status():
    try:
        decision.call_opa({"case": {"date": None, "evidence": [], "policy_refs": [], "missing_information": [], "claims_reviewed": True}, "policies": []})
        opa = {"available": True, "detail": "reachable"}
    except decision.OpaUnavailable as exc:
        opa = {"available": False, "detail": str(exc)}
    return {"opa": opa, "storage": "postgresql" if store().pg else "sqlite", **extraction.status()}


def visible_cases():
    """SHOW_SAMPLE_CASES=false lists only cases added through the app. The sample files stay on disk."""
    found = decision.list_cases(store())
    if os.getenv("SHOW_SAMPLE_CASES", "true").lower() == "false":
        added = {r["case_id"] for r in store().find("case")}
        found = [c for c in found if c.case_id in added]
    return found


@app.get("/cases")
def cases():
    return [{"case_id": c.case_id, "case_number": c.case_number, "date": c.date, "device": c.device, "issue_type": c.issue_type,
             "category": c.category, "split": c.split, "synthetic": c.synthetic} for c in visible_cases()]


def has_image(case: CaseInput, evidence) -> bool:
    doc = next((d for d in case.documents if d.id == evidence.document_id), None)
    return bool(evidence.page and evidence.bbox and doc and doc.sha256 and (documents_dir() / f"{doc.sha256}.pdf").exists())


@app.get("/cases/{case_id}")
def case_detail(case_id: str):
    case = decision.load_case(case_id, store())
    review = decision.last_review(store(), case_id)
    return {**case.model_dump(), "evidence_with_image": [e.id for e in case.evidence if has_image(case, e)],
            "reviewed_by": review and review["reviewer"], "compared_before": bool(store().find("audit", case_id=case_id))}


@app.post("/cases/{case_id}/review", status_code=201)
def review_case(case_id: str, data: ReviewIn):
    """A person checks the key points. Saved as a new record; the original case is never overwritten."""
    case = decision.load_case(case_id, store()).model_dump()
    reviewer = data.reviewer.strip()
    facts = {f.evidence_id: f for f in data.facts}
    if not reviewer:
        raise HTTPException(422, "Enter your name.")
    if len(facts) != len(data.facts) or set(facts) != {e["id"] for e in case["evidence"]}:
        raise HTTPException(422, "List every key point of this case exactly once.")
    cited, saved = {r["id"] for r in case["policy_refs"]}, {p["id"] for p in decision.load_policies(case["synthetic"])}
    if any(old not in cited or new not in saved for old, new in data.rule_links.items()):
        raise HTTPException(422, "A rule link must go from a rule this case mentions to a saved rule.")
    changes = []
    for ev in case["evidence"]:
        after = facts[ev["id"]].model_dump(exclude={"evidence_id"})
        before = {"party": ev["party"], "claim": ev["claim"]}
        if before != after:
            changes.append({"evidence_id": ev["id"], "before": before, "after": after})
            ev.update(after)
        ev["confirmed"] = True
    for ref in case["policy_refs"]:
        ref["id"] = data.rule_links.get(ref["id"], ref["id"])
    case["claims_reviewed"] = True
    record, _ = store().add("review", case_id, {
        "case_id": case_id, "reviewer": reviewer, "changes": changes, "rule_links": data.rule_links,
        "after_comparison": bool(store().find("audit", case_id=case_id)), "case": CaseInput.model_validate(case).model_dump()})
    return record


@app.get("/cases/{case_id}/evidence/{evidence_id}/image")
def evidence_image(case_id: str, evidence_id: str):
    """The cited region only. The rest of the page is blanked because it may contain the ruling."""
    case = decision.load_case(case_id, store())
    ev = next((e for e in case.evidence if e.id == evidence_id), None)
    if not ev or not has_image(case, ev):
        raise HTTPException(404, "No page image: it needs page coordinates and the source PDF in data/documents/<sha256>.pdf.")
    doc = next(d for d in case.documents if d.id == ev.document_id)
    path = documents_dir() / f"{doc.sha256}.pdf"
    if hashlib.sha256(path.read_bytes()).hexdigest() != doc.sha256:
        raise HTTPException(409, "The local PDF does not match the recorded SHA-256.")
    import pypdfium2 as pdfium
    from PIL import Image, ImageDraw

    pdf = pdfium.PdfDocument(str(path))
    try:
        page = pdf[ev.page - 1].render(scale=1.5).to_pil().convert("RGB")
    finally:
        pdf.close()
    x0, y0, x1, y1 = ev.bbox
    box = (int(x0 * page.width), int(y0 * page.height), int(x1 * page.width), int(y1 * page.height))
    shown = Image.new("RGB", page.size, (232, 232, 232))
    shown.paste(page.crop(box), box[:2])
    ImageDraw.Draw(shown).rectangle(box, outline=(217, 119, 6), width=3)
    out = io.BytesIO()
    shown.save(out, "PNG")
    return Response(out.getvalue(), media_type="image/png")


def _require_new(case_id: str):
    if store().by_key(f"removed-case:{case_id}") or any(c.case_id == case_id for c in decision.list_cases(store())):
        raise HTTPException(409, f"Case '{case_id}' already exists. Use a new case ID.")


@app.post("/cases", status_code=201)
def ingest_case(case: CaseInput):
    _require_new(case.case_id)
    if case.synthetic:
        raise HTTPException(422, "Synthetic fixtures are files under data/fixtures, not ingested cases.")
    data = case.model_dump()
    for ev in data["evidence"]:
        if ev["kind"] == "verified_quote":  # a client cannot vouch for its own quote
            ev.update(kind="unverified_quote", verification="declared verified by uploader; not checked against a source")
    data["split"] = "ingested"
    store().add("case", case.case_id, {"case_id": case.case_id, "case": data, "extractor": decision.TAGGED_EXTRACTOR},
                unique_key=f"case:{case.case_id}")
    return data


@app.get("/policies")
def policies():
    """Rules on file, plus rules that listed cases cite but nobody has added yet."""
    saved = decision.load_policies(False)
    have = {p["id"] for p in saved}
    wanted = {}
    for case in visible_cases():
        for ref in [] if case.synthetic else case.policy_refs:
            if ref.id not in have:
                wanted.setdefault(ref.id, {"id": ref.id, "title": ref.title, "cases": []})["cases"].append(case.case_id)
    return {"policies": saved, "wanted": list(wanted.values())}


@app.post("/policies", status_code=201)
def add_policy(policy: Policy):
    """For the person running this local tool, who vouches for the text. Case uploads cannot reach this."""
    if policy.synthetic:
        raise HTTPException(422, "Made-up test policies are files under data/fixtures.")
    if not all(v.strip() for v in (policy.id, policy.title, policy.version, policy.source)) or len(policy.id) > 200:
        raise HTTPException(422, "The rule needs a reference (up to 200 characters), a title, a version and a source.")
    try:
        start = date.fromisoformat(policy.effective_from)
        end = date.fromisoformat(policy.effective_to) if policy.effective_to else None
    except ValueError:
        raise HTTPException(422, "Use real dates.")
    if end and end < start:
        raise HTTPException(422, "The end date is before the start date.")
    # the same rule typed with other spacing or capitals, or under a second reference, is still a duplicate
    ref = lambda v: "".join(v.split()).casefold()
    named = lambda title, day: ("".join(c for c in title.casefold() if c.isalnum()), day)
    for p in decision.load_policies(False):
        if ref(p["id"]) == ref(policy.id):
            raise HTTPException(409, f"A rule with reference '{p['id']}' is already saved.")
        if named(p["title"], p["effective_from"]) == named(policy.title, policy.effective_from):
            raise HTTPException(409, f"This rule is already saved as '{p['id']}' (same title and start date).")
    folder = decision.policy_dir()
    folder.mkdir(parents=True, exist_ok=True)
    # the reference is free text, so build a safe file name from it
    name = re.sub(r"[^A-Za-z0-9_-]", "_", policy.id)[:60] + "-" + hashlib.sha256(policy.id.encode()).hexdigest()[:8]
    with open(folder / f"{name}.json", "x", encoding="utf-8") as out:
        out.write(policy.model_dump_json(indent=2))
    return policy


@app.get("/rule-search")
def rule_search(name: str = Query(..., min_length=3, max_length=300)):
    return search.find_rule(name)


@app.get("/rule-view", response_class=HTMLResponse)
def view_rule(url: str = Query(..., max_length=1000)):
    """Shows a government PDF as pictures of its pages: government sites often force a download instead."""
    images, total = importrule.page_images(importrule.download(url))
    pages = "".join(f'<img alt="Page {n}" src="data:image/jpeg;base64,{base64.b64encode(i).decode()}">' for n, i in enumerate(images, 1))
    note = f"Showing the first {len(images)} of {total} pages." if total > len(images) else f"{total} page(s)."
    return ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Rule document</title>'
            "<style>body{font-family:sans-serif;max-width:900px;margin:auto;padding:8px}img{width:100%;border:1px solid #ccc;margin-bottom:8px}</style>"
            f'<p>{note} From <small>{html.escape(url)}</small></p>{pages}')


@app.post("/rule-import", status_code=201)
def import_rule(url: str = Query(..., max_length=1000)):
    """Saves an unverified draft. The engine does not rely on it until someone marks it checked."""
    if any(url in p["source"] for p in decision.load_policies(False)):
        raise HTTPException(409, "This link is already saved.")
    return add_policy(Policy(**importrule.draft(url)))


@app.post("/rule-checked")
def mark_checked(id: str = Query(..., max_length=200)):
    for path in decision.policy_dir().glob("*.json"):
        policy = Policy.model_validate_json(path.read_text(encoding="utf-8"))
        if policy.id == id:
            if policy.verification != "verified":
                policy = policy.model_copy(update={"verification": "verified",
                                                   "source": f"{policy.source}; marked checked by the user {date.today().isoformat()}"})
                path.write_text(policy.model_dump_json(indent=2), encoding="utf-8")
            return policy
    raise LookupError(f"No saved rule '{id}'.")


@app.post("/appeal-signal")
def appeal_signal(data: AppealText):
    """What a model trained on US appeals expects for a case like this. Advisory only; nothing is saved."""
    try:
        return appeals.signal(data.background.strip())
    except (FileNotFoundError, ImportError):  # no model, or requirements-train.txt is not installed
        raise HTTPException(503, "The appeals model has not been trained yet.")


@app.post("/rule-conditions")
def set_conditions(data: RuleConditions):
    """What a saved rule requires, typed by a person who says where the rule says it."""
    key = lambda v: "_".join(v.lower().split())
    conditions = [Condition(topic=key(c.topic), required_value=key(c.required_value)) for c in data.conditions]
    if any(not c.topic or not c.required_value for c in conditions) or len({c.topic for c in conditions}) != len(conditions):
        raise HTTPException(422, "Each condition needs its own topic and a value.")
    for path in decision.policy_dir().glob("*.json"):
        policy = Policy.model_validate_json(path.read_text(encoding="utf-8"))
        if policy.id == data.id:
            note = f"{policy.source}; conditions set {date.today().isoformat()}, based on: {' '.join(data.basis.split())}"
            policy = policy.model_copy(update={"conditions": conditions, "allows_exception": data.allows_exception, "source": note})
            path.write_text(policy.model_dump_json(indent=2), encoding="utf-8")
            return policy
    raise LookupError(f"No saved rule '{data.id}'.")


def pdf_form(file: UploadFile = File(...), case_id: str = Form(..., pattern=r"^[A-Za-z0-9_-]{1,64}$"),
             date: str = Form(..., pattern=r"^\d{4}-\d{2}-\d{2}$"), program_family: str = Form("medical_reimbursement"),
             pages: str = Form(..., description="Pre-decision pages, e.g. 1,2,3"), stop_before: str = Form("")):
    """Validate and save the upload. Quick; the slow work happens in _read_pdf."""
    _require_new(case_id)
    try:
        numbers = [int(p) for p in pages.split(",") if p.strip()]
    except ValueError:
        raise HTTPException(422, "pages must be comma-separated page numbers, e.g. 1,2,3.")
    if not numbers or len(numbers) > 20 or min(numbers) < 1:
        raise HTTPException(422, "Give 1 to 20 page numbers, starting at 1.")
    raw = file.file.read(MAX_PDF + 1)
    if len(raw) > MAX_PDF:
        raise HTTPException(413, "PDF is larger than 20 MB.")
    if not raw.startswith(b"%PDF"):
        raise HTTPException(422, "The uploaded file is not a PDF.")
    if not extraction.hosted_enabled():
        raise extraction.Unavailable("Hosted OpenAI upload is disabled. Use the local Case Desk upload or the tagged-JSON route (POST /cases).")
    state = extraction.status()
    for part in ("docling", "openai"):
        if not state[part]["available"]:
            raise extraction.Unavailable(f"PDF ingestion unavailable: {state[part]['detail']}. The tagged-JSON route (POST /cases) still works.")
    digest = hashlib.sha256(raw).hexdigest()
    documents_dir().mkdir(parents=True, exist_ok=True)
    path = documents_dir() / f"{digest}.pdf"
    path.write_bytes(raw)
    return {"path": str(path), "numbers": numbers, "stop_before": stop_before, "case_id": case_id, "date": date,
            "program_family": program_family,
            "document": {"id": "D1", "title": file.filename or "uploaded.pdf", "path": f"data/documents/{digest}.pdf", "sha256": digest}}


def _read_pdf(upload: dict, progress=lambda step: None) -> CaseInput:
    progress("Reading the pages (a scanned page can take several minutes)")
    blocks = extraction.pre_decision(extraction.docling_blocks(upload["path"], upload["numbers"]), upload["stop_before"] or None)
    progress("Asking hosted OpenAI to pick out the key points")
    found = extraction.openai_extract(blocks)
    case = extraction.to_case(found, blocks, case_id=upload["case_id"], date=upload["date"],
                              program_family=upload["program_family"], document=upload["document"])
    store().add("case", case.case_id, {"case_id": case.case_id, "case": case.model_dump(), "extractor": extraction.extractor_record()},
                unique_key=f"case:{case.case_id}")
    return case


@app.post("/cases/ingest-pdf", status_code=201)
def ingest_pdf(upload: dict = Depends(pdf_form)):
    return _read_pdf(upload)


# ponytail: jobs live in memory and run one thread each; an engine restart forgets them. Add a queue if multi-user.
jobs: dict = {}


def _run_job(job: dict, upload: dict):
    try:
        _read_pdf(upload, lambda step: job.update(step=step))
        job.update(status="done", step="Case added")
    except Exception as exc:  # a background thread must report every failure to the page
        logging.getLogger("engine").exception("PDF ingestion failed for %s", job["case_id"])
        job.update(status="failed", step=str(exc))


@app.post("/ingest-jobs", status_code=202)
def start_ingest_job(upload: dict = Depends(pdf_form)):
    """Same as /cases/ingest-pdf but returns at once; poll GET /ingest-jobs/{job_id}."""
    if any(j["status"] == "running" for j in jobs.values()):
        raise HTTPException(409, "Another PDF is still being read. Wait for it to finish.")
    job_id = uuid.uuid4().hex
    jobs[job_id] = {"job_id": job_id, "case_id": upload["case_id"], "status": "running", "step": "Starting"}
    threading.Thread(target=_run_job, args=(jobs[job_id], upload), daemon=True).start()
    return jobs[job_id]


@app.get("/ingest-jobs/{job_id}")
def ingest_job(job_id: str):
    if job_id not in jobs:
        raise LookupError("Unknown upload job. The engine may have restarted; check the case list or upload again.")
    return jobs[job_id]


def _trace(decision_id: str):
    trace = store().get(decision_id, "decision")
    if not trace:
        raise LookupError(f"No saved decision '{decision_id}'.")
    return trace


@app.post("/cases/{case_id}/decisions", status_code=201)
def decide(case_id: str):
    try:
        case = decision.load_case(case_id, store())
    except ValidationError as exc:
        raise HTTPException(422, f"Case input for '{case_id}' is invalid: {exc}")
    return decision.run_decision(store(), case)


@app.post("/cases/{case_id}/opinion")
def ai_opinion(case_id: str):
    """Sends the case text to the AI service. Nothing is saved."""
    if not extraction.hosted_enabled():
        raise extraction.Unavailable("Hosted OpenAI opinions are disabled. Use the local Case Desk.")
    case = decision.load_case(case_id, store())
    return opinion.ask(case, decision.load_policies(case.synthetic))


@app.post("/suggest-helper")
def suggest_helper(need: NeedText):
    return {"types": specialists.suggest(need.text)}


@app.post("/cases/{case_id}/specialists")
def run_specialists(case_id: str, wanted: HelperRequest):
    """Run the requested helpers through local Ollama without changing the case."""
    case = decision.load_case(case_id, store())
    with review.MODEL:
        return specialists.run(case, wanted.types)


@app.get("/decisions/{decision_id}")
def get_decision(decision_id: str):
    return _trace(decision_id)


@app.get("/decisions/{decision_id}/graph")
def get_graph(decision_id: str):
    return decision.graph(_trace(decision_id))


def prediction_outcome(db: Store, trace: dict, prediction: dict) -> dict:
    try:
        reference = audit.reference_for(db, trace["case_id"], trace["synthetic"])
    except audit.ReferenceMissing:
        return {**prediction, "outcome_comparison": None}
    status, explanation = audit.compare(prediction["suggestion"], reference, trace["synthetic"])
    return {**prediction, "outcome_comparison": {"status": status, "actual_label": reference.normalized_label,
                                                "explanation": explanation}}


@app.post("/decisions/{decision_id}/prediction")
def predict_decision(decision_id: str):
    trace = _trace(decision_id)
    db = store()
    decision.load_case(trace["case_id"], db)
    with review.MODEL:
        prediction = opinion.predict(db, trace)
    return prediction_outcome(db, trace, prediction)


@app.get("/decisions/{decision_id}/trace")
def download_trace(decision_id: str):
    trace = _trace(decision_id)
    audits = store().find("audit", parent_id=decision_id)
    body = {"decision": trace, "audits": audits,
            "local_predictions": [prediction_outcome(store(), trace, item) for item in store().find("prediction", parent_id=decision_id)],
            "feedback": [f for a in audits for f in store().find("feedback", parent_id=a["id"])]}
    return Response(json.dumps(body, indent=2, ensure_ascii=False), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{decision_id}.json"'})


@app.post("/decisions/{decision_id}/audit")
def run_audit(decision_id: str):
    return audit.audit_decision(store(), decision_id)


@app.get("/decisions/{decision_id}/whatif")
def what_if(decision_id: str):
    return whatif.explore(_trace(decision_id))


@app.get("/decisions/{decision_id}/replay")
def replay_decision(decision_id: str):
    return replay.replay(_trace(decision_id))


@app.get("/recall")
def recall_decisions(policy_id: str | None = Query(None, max_length=200),
                     document_sha256: str | None = Query(None, pattern="^[0-9a-f]{64}$")):
    """Every case whose newest decision relied on this policy or document, and whether today's policies change it."""
    if not (policy_id or document_sha256):
        raise HTTPException(422, "Give a policy_id or a document_sha256.")
    return {"decisions": replay.recall(store(), policy_id, document_sha256)}


@app.post("/cases/{case_id}/outcome", status_code=201)
def save_outcome(case_id: str, data: OutcomeIn):
    case = decision.load_case(case_id, store())
    return audit.record_outcome(store(), case_id, case.synthetic, data)


@app.get("/benchmark")
def benchmark_report():
    path = ROOT / "data" / "benchmark.json"
    if not path.exists():
        raise LookupError("No benchmark yet. Run `python -m engine.benchmark`.")
    india = ROOT / ".hf" / "ccpd-model" / "report.json"  # appears once that model has been trained
    real = ROOT / "data" / "realtest.json"
    return {**json.loads(path.read_text(encoding="utf-8")),
            "real_papers": json.loads(real.read_text(encoding="utf-8")) if real.exists() else None,
            "india_model": json.loads(india.read_text(encoding="utf-8")) if india.exists() else None}


@app.get("/audit-chain")
def audit_chain(receipt: str | None = Query(None, max_length=64)):
    return store().verify_chain(receipt)


@app.get("/learning-demo")
def learning_demo():
    """Made-up cases in a throwaway database; nothing real is read or written."""
    return practice.run()


@app.post("/cases/{case_id}/outcome/withdraw", status_code=201)
def withdraw_outcome(case_id: str, data: WithdrawIn):
    return audit.withdraw_outcome(store(), case_id, data)


@app.post("/decisions/{decision_id}/feedback")
def give_feedback(decision_id: str, data: FeedbackIn):
    record, created = feedback.submit(store(), decision_id, data)
    return {**record, "created": created}


@app.get("/cases/{case_id}/history")
def history(case_id: str):
    db = store()
    case = decision.load_case(case_id, db)
    try:
        reference = audit.reference_for(db, case_id, case.synthetic)
    except audit.ReferenceMissing:
        reference = None
    records = {kind + ("s" if kind != "feedback" else ""): db.find(kind, case_id=case_id)
               for kind in ("decision", "audit", "feedback")}
    traces = {item["id"]: item for item in records["decisions"]}
    predictions = [prediction_outcome(db, traces[item["decision_id"]], item)
                   for item in db.find("prediction", case_id=case_id) if item["decision_id"] in traces]
    return {**records, "local_predictions": predictions, "actual_outcome_available": reference is not None,
            "actual_outcome_recorded": bool(reference and reference.disposition_type == "reviewer_recorded")}


@app.get("/leads")
def leads():
    path = ROOT / "data" / "leads" / "leads.json"
    if not path.exists():
        raise LookupError("No leads imported yet. Run `python -m engine.importer`.")
    return json.loads(path.read_text(encoding="utf-8"))
