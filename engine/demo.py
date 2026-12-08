"""MADE-UP hearing-aid dispute for showing the review screen. No real person, office or rule."""
import hashlib

from .models import CaseInput
from .storage import Store

BANNER = "MADE-UP DEMONSTRATION PAPER - not a real record"
PAPERS = [
    ("Specialist prescription (made up)", ["Government Hospital ENT department, prescription dated 10 February 2025.",
                                           "A behind-the-ear digital hearing aid is recommended for the left ear."]),
    ("Office permission register (made up)", ["Extract from the permission register of the office.",
                                              "Prior permission to buy the hearing aid was granted on 20/02/2025."]),
    ("Claim processing note (made up)", ["Note by the claims section on the reimbursement request.",
                                         "No prior permission for the hearing aid is found in the claim file."]),
    ("Shop invoice (made up)", ["Invoice from a hearing aid dealer, date of purchase 05/03/2025.",
                                "Total amount paid Rs. 28,500 for one hearing aid."]),
]
# (paper, line, field, value)
FACTS = [(0, 1, "prescription", "yes"), (1, 1, "prior_permission", "yes"), (2, 1, "prior_permission", "not_met"),
         (3, 0, "purchase_date", "2025-03-05"), (3, 1, "invoice_amount", "28500")]


WHEELCHAIR_PAPERS = [
    ("Wheelchair issue record (made up)", ["Issue register of the district centre.",
                                           "A manual wheelchair was supplied to the claimant on 10/01/2023."]),
    ("Technician note (made up)", ["Workshop note after inspecting the wheelchair.",
                                   "The frame is cracked and the wheelchair cannot be repaired economically."]),
    ("Second workshop estimate (made up)", ["Estimate from another workshop.",
                                            "The wheelchair can be repaired by replacing the side bracket."]),
    ("Therapist assessment (made up)", ["Assessment by an occupational therapist dated 02/02/2025.",
                                        "A fresh assessment finds that a replacement wheelchair is needed."]),
]
WHEELCHAIR_FACTS = [(0, 1, "original_issue_date", "2023-01-10"), (1, 1, "beyond_repair", "yes"), (2, 1, "beyond_repair", "not_met"),
                    (3, 1, "fresh_assessment", "yes")]
DEMOS = {
    "reimbursement": {
        "prefix": "SYN-HEARING-", "papers": PAPERS, "facts": FACTS,
        "case": dict(program_family="medical_reimbursement", device="hearing aid",
                     request="MADE-UP: A claimant asks to be reimbursed Rs. 28,500 for a hearing aid. The office disputes it.",
                     positions={"position_a": "No prior permission is on file.", "position_b": "Permission was granted before buying."},
                     policy_refs=[{"id": "SYN-HEARING-AID", "title": "MADE-UP hearing aid rule"}])},
    "repair_replacement": {
        "prefix": "SYN-WHEELCHAIR-", "papers": WHEELCHAIR_PAPERS, "facts": WHEELCHAIR_FACTS,
        "case": dict(program_family="repair_replacement", device="manual wheelchair",
                     request="MADE-UP: A claimant asks for an early replacement of a cracked wheelchair. The workshops disagree.",
                     positions={"position_a": "It can be repaired.", "position_b": "It is beyond repair."},
                     policy_refs=[{"id": "SYN-WHEELCHAIR", "title": "MADE-UP wheelchair replacement rule"}])},
}


def make_pdf(lines: list) -> bytes:
    """A one-page PDF with real selectable text, written by hand so no extra library is needed."""
    safe = lambda s: s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    body = "".join(f"BT /F1 12 Tf 60 {760 - 40 * i} Td ({safe(t)}) Tj ET\n" for i, t in enumerate(lines)).encode("latin-1")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Length %d >>\nstream\n%sendstream" % (len(body), body)]
    out, offsets = b"%PDF-1.4\n", []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, obj)
    table = b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (
        len(objects) + 1, table, len(objects) + 1, len(out))


def create(store: Store, folder, kind: str = "reimbursement") -> dict:
    """A fresh copy each time, so the demonstration can be repeated."""
    from . import local

    spec = DEMOS[kind]
    number = sum(r["case_id"].startswith(spec["prefix"]) for r in store.find("case")) + 1
    case_id = f"{spec['prefix']}{number}"
    folder.mkdir(parents=True, exist_ok=True)
    documents, blocks = [], []
    for i, (title, lines) in enumerate(spec["papers"], 1):
        raw = make_pdf([BANNER, *lines])
        sha = hashlib.sha256(raw).hexdigest()
        path = folder / f"{sha}.pdf"
        path.write_bytes(raw)
        documents.append({"id": f"D{i}", "title": title, "path": f"data/documents/{sha}.pdf", "sha256": sha})
        blocks.append(local.embedded_text(path, 1))
    evidence = []
    for i, (paper, line, field, value) in enumerate(spec["facts"], 1):
        text = spec["papers"][paper][1][line]
        ok, box = local.extraction.verify_quote(text, 1, blocks[paper])
        evidence.append({"id": f"E{i}", "document_id": documents[paper]["id"], "source_path": documents[paper]["path"], "page": 1,
                         "locator": "p. 1", "kind": "verified_quote" if ok else "unverified_quote", "party": "record", "text": text,
                         "bbox": box, "verification": "found on cited page" if ok else "FAILED: not found on cited page",
                         "claim": {"type": "condition" if field in local.YES_NO else "fact",
                                   "topic": field, "value": value}, "confirmed": True})
    case = CaseInput(case_id=case_id, date="2025-03-20", program="Made-up demonstration scheme", documents=documents,
                     evidence=evidence, split="ingested", synthetic=True, **spec["case"])
    store.add("case", case_id, {"case_id": case_id, "case": case.model_dump()}, unique_key=f"case:{case_id}")
    return case.model_dump()
