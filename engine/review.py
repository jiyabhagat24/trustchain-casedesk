"""The review screen's backend: attach papers, check facts, settle disagreements, pick the rule, run OPA.

Every change saves a whole new copy of the case ("revision"); nothing is overwritten.
"""
import hashlib
import os
import threading
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import Field

from . import decision, demo, extraction, local
from .models import ID, CaseInput, Claim, Strict

router = APIRouter(prefix="/review")
MAX_PDF, MAX_PAGES, MAX_PUBLIC_DEMOS = 20 * 1024 * 1024, 20, 200


def public_copy() -> bool:
    return os.getenv("PUBLIC_DEMO", "").lower() in ("1", "true")
WRITE = threading.RLock()  # two jobs must not overwrite each other's changes
MODEL = threading.Lock()  # one local model call at a time; a laptop cannot do two
jobs: dict = {}  # ponytail: progress lives in memory; finished stages are in the store, so Retry works after a restart


def store():
    from . import api

    return api.store()


def documents_dir():
    from . import api

    return api.documents_dir()


def load(case_id: str) -> dict:
    return decision.load_case(case_id, store()).model_dump()


def save(case: dict, what: str, **extra):
    case["claims_reviewed"] = all(e.get("confirmed") is not False for e in case["evidence"])
    body = {"case_id": case["case_id"], "what": what, **extra, "case": CaseInput.model_validate(case).model_dump()}
    return store().add("revision", case["case_id"], body)[0]


def next_id(items: list, letter: str) -> str:
    used = [int(i["id"][1:]) for i in items if i["id"][1:].isdigit()]
    return f"{letter}{max(used, default=0) + 1}"


def conditions_of(case: dict, policies: list | None = None) -> dict:
    cited = {r["id"] for r in case["policy_refs"]}
    if policies is None:
        policies = decision.load_policies(case["synthetic"])
    return {c["topic"]: c["required_value"] for p in policies if p["id"] in cited for c in p["conditions"]}


def rule_value(value: str, required: str | None) -> str:
    """A yes/no finding written in the selected rule's own words, so OPA can compare it."""
    if required is None:
        return value
    return {"yes": required, "no": "not_met"}.get(value, value)


def reviewed_claim_type(topic: str, required: dict, kind: str):
    if topic in required:
        return "condition"
    if kind == "exception":
        return {"restriction": "restriction_cited", "exception_reason": "exception_ground"}.get(topic, "fact")
    return "fact"


def example(case: dict, ev: dict, proposed: dict | None, why: str):
    """A fact a person confirmed or corrected, kept for measuring the models. Same case, same split."""
    doc = next((d for d in case["documents"] if d["id"] == ev["document_id"]), {})
    split = "test" if int(hashlib.sha256(case["case_id"].encode()).hexdigest()[:8], 16) % 5 == 0 else "train"
    store().add("example", case["case_id"], {
        "case_id": case["case_id"], "why": why, "split": split, "synthetic": case["synthetic"], "document_sha256": doc.get("sha256"),
        "case_kind": local.kind_of(case["program_family"]), "citation_checked": ev["kind"] == "verified_quote",
        "page": ev["page"], "quote": ev["text"], "claim": ev["claim"], "proposed": proposed})


def extraction_feedback(db, case: dict, document_sha: str, case_kind: str) -> tuple[str, ...]:
    """Pass field names from comparable, verified corrections, without copying old claims."""
    by_field = {}
    removed = {record["case_id"] for record in db.find("case_removed")}
    for example in db.find("example"):
        if (example.get("split") != "train" or example.get("synthetic") != case["synthetic"]
            or example.get("case_kind") != case_kind or not example.get("citation_checked")
            or example.get("why") not in ("corrected", "added")
            or example.get("case_id") in removed or example.get("case_id") == case["case_id"]
            or example.get("document_sha256") == document_sha):
            continue
        field = (example.get("claim") or {}).get("topic")
        if field in local.KINDS[case_kind]:
            by_field.setdefault(field, set()).add(example["case_id"])
    return tuple(sorted(by_field, key=lambda field: (-len(by_field[field]), field))[:3])


# ---------- reading the case ----------

def view(case_id: str) -> dict:
    from . import api

    case = decision.load_case(case_id, store())
    data = case.model_dump()
    policies = decision.load_policies(case.synthetic)
    result = decision.call_opa({"case": data, "policies": policies})
    confidence, confidence_reasons = decision.confidence(case, result)
    changes = store().find("revision", case_id=case_id)
    notes = next((r["conflict_notes"] for r in reversed(changes) if r.get("conflict_notes")), {})
    by_id = {e["id"]: e for e in data["evidence"]}
    required = conditions_of(data, policies)
    conflicts = []
    for c in result["conflicts"]:
        need = required.get(c["topic"])
        matters = (f"The selected rule requires {c['topic'].replace('_', ' ')}. While the records disagree, that requirement counts "
                   "as unproven, so the rules can neither recommend paying nor refusing." if need else
                   "The selected rule has no requirement on this point, but a reviewer should still know which record is right.")
        conflicts.append({**c, "why_it_matters": matters, "model_note": notes.get(c["topic"]),
                          "passages": [by_id[i] for i in c["evidence_ids"]]})
    kind = local.kind_of(data["program_family"])
    hints = [e["claim"]["value"] for e in data["evidence"] if e["kind"] == "verified_quote" and e["claim"] and
             e["claim"]["topic"] in ("requested_device", "program_mentioned", "authorized_device")]
    query = " ".join(filter(None, [data["request"], data["device"], data["issue_type"], *hints] + [e["claim"]["topic"] for e in data["evidence"] if e["claim"]]))
    applicable = [p for p in policies if p["id"] in result["applicable_policies"]]
    done = {r.get("document_sha256") for r in changes if r["what"] in ("extracted", "already extracted")}
    uploads = {u["document"]["sha256"]: {**u, "extracted": u["document"]["sha256"] in done} for u in store().find("upload", case_id=case_id)}
    return {
        "case": data, "policies": [p for p in policies if p["id"] in {r["id"] for r in data["policy_refs"]}],
        "candidates": local.search_rules(policies, query, data["program"], data["date"]),
        "all_rules": [{"id": p["id"], "title": p["title"], "conditions": len(p["conditions"])} for p in policies if p["verification"] == "verified"],
        "result": {k: result[k] for k in ("recommendation", "rule_id", "reason", "next_step", "checklist", "relied_on",
                                          "policy_issues", "open_gaps", "flagged_citations", "policy_version")},
        "confidence": confidence, "confidence_reasons": confidence_reasons,
        "exception_allowed": any(p["allows_exception"] for p in applicable) if applicable else None,
        "conflicts": conflicts, "uploads": list(uploads.values()),
        "local_files": [d["id"] for d in data["documents"] if d["sha256"] and (documents_dir() / f"{d['sha256']}.pdf").exists()
                        and (data["synthetic"] or d["sha256"] in uploads)],  # the same papers document_file() will open
        "evidence_with_image": [e.id for e in case.evidence if api.has_image(case, e)],
        "history": [{k: r.get(k) for k in ("created_at", "what", "reviewer", "reason", "timings")} for r in changes],
        "kind": kind, "fields": sorted(set(local.KINDS[kind]) | set(required)), "required": required, "model": local.status(),
    }


@router.get("/cases/{case_id}")
def review_view(case_id: str):
    return view(case_id)


@router.delete("/cases/{case_id}")
def remove_case(case_id: str):
    with WRITE:
        db = store()
        key = f"removed-case:{case_id}"
        if not db.by_key(key):
            decision.load_case(case_id, db)
            db.add("case_removed", case_id, {"case_id": case_id}, unique_key=key)
    return {"case_id": case_id}


@router.get("/cases/{case_id}/documents/{document_id}")
def document_file(case_id: str, document_id: str):
    """The attached PDF, for the person reviewing. Link with #page=N to open the cited page."""
    case = decision.load_case(case_id, store())
    doc = next((d for d in case.documents if d.id == document_id), None)
    path = doc and doc.sha256 and documents_dir() / f"{doc.sha256}.pdf"
    if not path or not path.exists():
        raise HTTPException(404, "There is no local copy of this document.")
    if not (case.synthetic or any(u["document"]["sha256"] == doc.sha256 for u in store().find("upload", case_id=case_id))):
        raise HTTPException(404, "Only papers attached on this screen can be opened here.")
    return Response(path.read_bytes(), media_type="application/pdf", headers={"Content-Disposition": "inline"})


# ---------- creating a case and attaching papers ----------

class NewCase(Strict):
    case_id: str = Field(pattern=ID)
    request: str = Field(min_length=10, max_length=2000)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    kind: local.CaseKind = "reimbursement"
    program: Optional[str] = Field(default=None, max_length=100)
    device: Optional[str] = Field(default=None, max_length=100)


@router.post("/cases", status_code=201)
def new_case(data: NewCase):
    if store().by_key(f"removed-case:{data.case_id}") or any(c.case_id == data.case_id for c in decision.list_cases(store())):
        raise HTTPException(409, f"Case ID '{data.case_id}' is already used. Choose another ID.")
    family = "medical_reimbursement" if data.kind == "reimbursement" else data.kind
    case = CaseInput(**data.model_dump(exclude={"kind"}), program_family=family, positions={}, evidence=[], split="ingested")
    store().add("case", case.case_id, {"case_id": case.case_id, "case": case.model_dump()}, unique_key=f"case:{case.case_id}")
    return case


@router.post("/demo", status_code=201)
def start_demo(kind: Literal["reimbursement", "repair_replacement"] = "reimbursement"):
    if public_copy() and sum(r["case_id"].startswith("SYN-") for r in store().find("case")) >= MAX_PUBLIC_DEMOS:
        raise HTTPException(429, "The public copy has made enough demonstration cases for now.")
    return demo.create(store(), documents_dir(), kind)


@router.get("/rules/{rule_id:path}/document")
def rule_document(rule_id: str):
    """The downloaded official document of a saved rule."""
    pages = local.rule_pages(rule_id)
    if not pages or not pages[0]["pdf"].exists():
        raise HTTPException(404, "No local copy of this rule's document.")
    return Response(pages[0]["pdf"].read_bytes(), media_type="application/pdf", headers={"Content-Disposition": "inline"})


def process(job: dict, upload: dict):
    """Stages: read (cached), attach, extract (cached), compare. A failed stage leaves the earlier ones saved."""
    case_id, doc, sha = upload["case_id"], upload["document"], upload["document"]["sha256"]
    pages, stop = upload["pages"], upload["stop_before"]
    started = local.clock()
    timings = {}

    def step(text):
        job.update(step=text)

    step("Checking for selectable text")
    read = local.read_pages(store(), documents_dir() / f"{sha}.pdf", sha, pages, progress=step)
    timings.update(read_ms=round((local.clock() - started) * 1000), read_cache_hits=read["cache_hits"], pages=len(pages))
    with WRITE:
        case = load(case_id)
        known = next((d for d in case["documents"] if d["sha256"] == sha), None)
        if not known:
            known = {"id": next_id(case["documents"], "D"), "title": doc["title"], "url": None, "path": doc["path"], "sha256": sha}
            case["documents"].append(known)
            for n in read["unread"]:
                case["missing_information"].append({"key": "unclassified", "blocking": True,
                                                    "description": f"Page {n} of {known['title']} could not be read. Check it yourself."})
            for n in sorted({b["page"] for b in local.instructions(read["blocks"])}):
                case["missing_information"].append({"key": "unclassified", "blocking": True, "description":
                    f"Page {n} of {known['title']} contains text addressed to an AI. It was kept from the model. Check the page yourself."})
            save(case, "attached", document_sha256=sha)
    step("Local model is picking out the facts")
    requested_conditions = conditions_of(case)
    case_kind = local.kind_of(case["program_family"])
    feedback_fields = extraction_feedback(store(), case, sha, case_kind)
    fallback = local.fallback_model()
    settings = local.cache_key("settings", sha, pages, stop, local.model_name(), local.PROMPT_VERSION,
                               requested_conditions, local.CONTEXT_REVISION, local.CHECKER_VERSION, fallback, feedback_fields)
    if not read["blocks"]:
        raise extraction.Unavailable("No page could be read. Replace the scan, or type the facts in by hand.")
    began = local.clock()
    with MODEL:
        facts, hit, checked = local.checked_specialist(store(), sha, pages, stop, read["blocks"],
                                                     kind=case_kind, requirements=requested_conditions, fallback=fallback,
                                                     feedback_fields=feedback_fields, progress=step)
    checked.update(specialist=case_kind, feedback_fields=feedback_fields,
                   rule_fields=sorted(requested_conditions), requested_pages=pages, unread_pages=read["unread"],
                   verified_citations=sum(fact["verified"] for fact in facts),
                   flagged_citations=sum(not fact["verified"] for fact in facts))
    timings.update(model_ms=round((local.clock() - began) * 1000), model_cache_hit=hit)
    with WRITE:
        case = load(case_id)
        added = []
        if not any(r.get("settings") == settings for r in store().find("revision", case_id=case_id)):
            known = next(d for d in case["documents"] if d["sha256"] == sha)
            required = conditions_of(case)
            have = {(e["document_id"], e["claim"] and e["claim"]["topic"], e["text"]) for e in case["evidence"]}
            for f in facts:
                if requested_conditions.get(f["field"]) != required.get(f["field"]):
                    continue  # this requirement changed while the model was reading
                value = rule_value(f["value"], required.get(f["field"]))
                citation = extraction.normalise(f["quote"])
                already_confirmed = any(e["confirmed"] and e["document_id"] == known["id"] and e["page"] == f["page"]
                                        and e["claim"] and e["claim"]["topic"] == f["field"]
                                        and (citation in extraction.normalise(e["text"]) or extraction.normalise(e["text"]) in citation)
                                        for e in case["evidence"])
                if already_confirmed or (known["id"], f["field"], f["quote"]) in have:
                    continue
                ev = {"id": next_id(case["evidence"], "E"), "document_id": known["id"], "source_path": known["path"], "page": f["page"],
                      "locator": f"p. {f['page']}", "kind": "verified_quote" if f["verified"] else "unverified_quote", "party": f["party"],
                      "text": f["quote"], "bbox": f["bbox"], "bbox_basis": "line on the page" if f["bbox"] else None,
                      "verification": "found on cited page" if f["verified"] else "FAILED: not found on cited page",
                      "claim": {"type": "condition" if f["field"] in required else "fact", "topic": f["field"],
                                "value": value}, "confirmed": False}
                case["evidence"].append(ev)
                added.append(ev["id"])
        # saved at once: a later failure keeps this stage, and a parallel upload cannot reuse these numbers
        save(case, "extracted" if added else "already extracted", document_sha256=sha,
             settings=settings if checked["fallback"] != "failed" else None, added=added,
             model=local.model_name(), extraction_check=checked)
    step("Comparing the records")
    began = local.clock()
    notes = {}
    evidence = load(case_id)["evidence"]
    conflict_fields = sorted(local.plausible(evidence))
    if conflict_fields:
        try:
            with MODEL:
                notes = local.conflict_notes(store(), evidence)
        except extraction.Unavailable:
            pass  # the disagreement itself is still shown by the rules
    timings.update(compare_ms=round((local.clock() - began) * 1000), total_ms=round((local.clock() - started) * 1000))
    with WRITE:
        save(load(case_id), "records compared", document_sha256=sha, conflict_notes=notes,
             conflict_fields=conflict_fields, timings=timings)
    if added:
        message = f"Found {len(added)} new fact(s) to review below."
    elif facts:
        message = "No new facts. These findings are already on the case."
    else:
        message = "No supported facts found on these pages. Check the PDF or add a fact by hand."
    job.update(status="done", step=message, timings=timings, added=added)


def run(job: dict, upload: dict):
    try:
        process(job, upload)
    except Exception as exc:  # a background thread must report every failure to the page
        job.update(status="failed", step=str(exc))


def start(upload: dict) -> dict:
    """The same file with the same settings never runs twice at once."""
    key = (upload["case_id"], upload["document"]["sha256"], tuple(upload["pages"]), upload["stop_before"], local.model_name())
    with WRITE:
        for job in jobs.values():
            if job["key"] == key and job["status"] == "running":
                return public(job)
        job = {"job_id": uuid.uuid4().hex, "key": key, "case_id": upload["case_id"], "status": "running", "step": "Starting"}
        jobs[job["job_id"]] = job
    threading.Thread(target=run, args=(job, upload), daemon=True).start()
    return public(job)


def public(job: dict) -> dict:
    return {k: v for k, v in job.items() if k != "key"}


@router.post("/cases/{case_id}/documents", status_code=202)
def attach(case_id: str, file: UploadFile = File(...), pages: str = Form("", max_length=200), stop_before: str = Form("", max_length=200)):
    case = decision.load_case(case_id, store())
    raw = file.file.read(MAX_PDF + 1)
    if len(raw) > MAX_PDF:
        raise HTTPException(413, "PDF is larger than 20 MB.")
    if not raw.startswith(b"%PDF"):
        raise HTTPException(422, "The file is not a PDF.")
    sha = hashlib.sha256(raw).hexdigest()
    documents_dir().mkdir(parents=True, exist_ok=True)
    path = documents_dir() / f"{sha}.pdf"
    path.write_bytes(raw)
    try:
        total = local.page_count(path)
        numbers = sorted({int(p) for p in pages.split(",") if p.strip()}) or list(range(1, total + 1))
    except Exception:
        raise HTTPException(422, "The PDF or the page list could not be read. Pages look like 1,2,3.")
    if len(numbers) > MAX_PAGES or numbers[0] < 1 or numbers[-1] > total:
        raise HTTPException(422, f"Choose up to {MAX_PAGES} pages between 1 and {total}.")
    title = (file.filename or "document.pdf")[:120]
    upload = {"case_id": case.case_id, "pages": numbers, "stop_before": stop_before.strip(),
              "document": {"title": title, "path": f"data/documents/{sha}.pdf", "sha256": sha}}
    store().add("upload", case_id, upload, unique_key=local.cache_key("upload", case_id, sha, numbers, stop_before.strip()))
    return start(upload)


@router.post("/cases/{case_id}/documents/{sha}/retry", status_code=202)
def retry(case_id: str, sha: str):
    found = [u for u in store().find("upload", case_id=case_id) if u["document"]["sha256"] == sha]
    if not found:
        raise HTTPException(404, "That upload is not on file.")
    return start({k: found[-1][k] for k in ("case_id", "pages", "stop_before", "document")})


@router.get("/jobs/{job_id}")
def job_status(job_id: str):
    if job_id not in jobs:
        raise LookupError("The app restarted during this job. Press Retry on the document; finished steps are kept.")
    return public(jobs[job_id])


# ---------- the reviewer's actions ----------

class Signed(Strict):
    reviewer: str = Field(min_length=1, max_length=100)
    confirmed: Literal[True]


class UseRule(Signed):
    policy_id: str = Field(min_length=1, max_length=200)


@router.post("/cases/{case_id}/rule")
def use_rule(case_id: str, data: UseRule):
    with WRITE:
        case = load(case_id)
        policy = next((p for p in decision.load_policies(case["synthetic"]) if p["id"] == data.policy_id and p["verification"] == "verified"), None)
        if not policy:
            raise HTTPException(422, "Pick a saved, verified rule.")
        before = conditions_of(case)
        case["policy_refs"] = [{"id": policy["id"], "title": policy["title"]}]
        after = conditions_of(case)
        for e in case["evidence"]:  # the same finding in the new rule's words, to be checked again
            claim = e.get("claim")
            if not claim or claim["topic"] not in set(before) | set(after):
                continue
            plain = "yes" if claim["value"] in ("yes", before.get(claim["topic"])) else "no" if claim["value"] in ("no", "not_met") else claim["value"]
            value = rule_value(plain, after.get(claim["topic"]))
            kind = "condition" if claim["topic"] in after else "fact"
            if (value, kind) != (claim["value"], claim["type"]):
                claim.update(value=value, type=kind)
                e["confirmed"] = False
        save(case, "rule chosen", reviewer=data.reviewer, reason=policy["id"])
    return view(case_id)


class FactIn(Signed):
    """Confirm or correct one fact, or add a missing one. A new passage must be found on the page it cites."""
    evidence_id: Optional[str] = Field(default=None, pattern=ID)
    document_id: Optional[str] = Field(default=None, max_length=64)
    page: Optional[int] = Field(default=None, ge=1)
    quote: Optional[str] = Field(default=None, min_length=5, max_length=2000)
    party: Literal["applicant", "respondent", "record"]
    field: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=200)


@router.post("/cases/{case_id}/facts")
def save_fact(case_id: str, data: FactIn):
    with WRITE:
        case = load(case_id)
        required = conditions_of(case)
        old = next((e for e in case["evidence"] if e["id"] == data.evidence_id), None)
        if data.evidence_id and not old:
            raise HTTPException(404, "That fact is not in this case.")
        if not old and not (data.document_id and data.page and data.quote):
            raise HTTPException(422, "A new fact needs the document, the page and the words on it.")
        proposed = old and old.get("claim") and dict(old["claim"])
        ev = dict(old) if old else {"id": next_id(case["evidence"], "E"), "kind": "summary", "bbox": None}
        if data.quote and (not old or data.quote != old["text"] or
                           data.document_id not in (None, old["document_id"]) or data.page not in (None, old["page"])):
            doc = next((d for d in case["documents"] if d["id"] == (data.document_id or ev.get("document_id"))), None)
            path = doc and doc["sha256"] and documents_dir() / f"{doc['sha256']}.pdf"
            page = data.page or ev.get("page")
            if not path or not path.exists() or not page or page > local.page_count(path):
                raise HTTPException(422, "Pick an attached document and one of its pages.")
            blocks = local.read_pages(store(), path, doc["sha256"], [page])["blocks"]
            ok, box = extraction.verify_quote(data.quote, page, blocks)
            if blocks and not ok:
                raise HTTPException(422, f"Those words are not on page {page} of {doc['title']}. Copy them as written (at least 12 characters).")
            ev.update(document_id=doc["id"], source_path=doc["path"], page=page, locator=f"p. {page}", text=data.quote, bbox=box,
                      kind="verified_quote" if ok else "summary", bbox_basis="line on the page" if box else None,
                      verification="found on cited page" if ok else "typed by a reviewer from a page the app cannot read")
        elif old and old["kind"] == "unverified_quote":
            raise HTTPException(422, "These words were not found on the page. Replace them with the exact words, or remove the fact.")
        if ev["kind"] == "verified_quote" and data.field in (
            *local.AGENT_TEXT_CUES, *local.DEVICE_EVENT_CUES, "requested_device", "existing_device_problem", "repair_action", "program_mentioned",
        ) and local.clean_value(data.field, data.value, ev["text"]) is None:
            raise HTTPException(422, "The quoted words do not support this answer. Use the words from the source or correct the fact.")
        value = rule_value(data.value.strip(), required.get(data.field))
        ev.update(party=data.party, confirmed=True,
                  claim=Claim(type=reviewed_claim_type(data.field, required, local.kind_of(case["program_family"])),
                              topic=data.field, value=value).model_dump())
        if old:
            case["evidence"][case["evidence"].index(old)] = ev
        else:
            case["evidence"].append(ev)
        save(case, "fact corrected" if old else "fact added", reviewer=data.reviewer, reason=ev["id"])
        example(case, ev, proposed, "corrected" if old and proposed != ev["claim"] else "confirmed" if old else "added")
    return view(case_id)


class Remove(Signed):
    evidence_id: str = Field(pattern=ID)
    reason: str = Field(min_length=5, max_length=1000)


@router.post("/cases/{case_id}/facts/remove")
def remove_fact(case_id: str, data: Remove):
    """Only for something a model proposed that nobody accepted. It stays in the history."""
    with WRITE:
        case = load(case_id)
        ev = next((e for e in case["evidence"] if e["id"] == data.evidence_id), None)
        if not ev or ev.get("confirmed") is not False:
            raise HTTPException(422, "Only an unchecked proposal can be removed.")
        case["evidence"].remove(ev)
        save(case, "proposal removed", reviewer=data.reviewer, reason=f"{ev['id']}: {data.reason}")
    return view(case_id)


class Resolve(Signed):
    topic: str = Field(min_length=1, max_length=80)
    keep_evidence_id: str = Field(pattern=ID)
    reason: str = Field(min_length=10, max_length=1000)


@router.post("/cases/{case_id}/resolve")
def resolve(case_id: str, data: Resolve):
    """The person says which record is right. The other passage stays in the case but no longer states a value."""
    if public_copy():  # one visitor's words must not be shown to the next
        data = data.model_copy(update={"reviewer": "Public visitor", "reason": "Settled on the public demonstration."})
    with WRITE:
        case = load(case_id)
        same = [e for e in case["evidence"] if e.get("claim") and e["claim"]["topic"] == data.topic]
        keep = next((e for e in same if e["id"] == data.keep_evidence_id), None)
        if not keep or len({e["claim"]["value"] for e in same}) < 2:
            raise HTTPException(422, "Pick one of the passages in this disagreement.")
        if keep["kind"] == "unverified_quote":
            raise HTTPException(422, "These words were not found on the page. Correct the passage first.")
        aside = []
        keep["confirmed"] = True
        if case["program_family"] == "exception" and data.topic in ("restriction", "exception_reason"):
            keep["claim"]["type"] = reviewed_claim_type(data.topic, conditions_of(case), "exception")
        for e in same:
            if e["claim"]["value"] != keep["claim"]["value"]:
                aside.append({"evidence_id": e["id"], "claim": e["claim"]})
                e.update(claim=None, confirmed=True, verification=f"set aside by {data.reviewer}: {data.reason}"[:1000])
        save(case, "disagreement settled", reviewer=data.reviewer, reason=data.reason, kept=keep["id"], set_aside=aside)
        for item in aside:
            ev = next(e for e in case["evidence"] if e["id"] == item["evidence_id"])
            example(case, ev, item["claim"], "set aside in a disagreement")
        example(case, keep, keep["claim"], "kept in a disagreement")
    return view(case_id)


class PageChecked(Signed):
    description: str = Field(max_length=500)


@router.post("/cases/{case_id}/page-checked")
def page_checked(case_id: str, data: PageChecked):
    with WRITE:
        case = load(case_id)
        left = [m for m in case["missing_information"] if m["description"] != data.description]
        if len(left) == len(case["missing_information"]) or "could not be read" not in data.description:
            raise HTTPException(422, "Only an unread page can be marked as checked.")
        case["missing_information"] = left
        save(case, "unread page checked by a person", reviewer=data.reviewer, reason=data.description)
    return view(case_id)


@router.get("/examples")
def examples():
    return store().find("example")
