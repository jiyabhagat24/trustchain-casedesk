"""Validated shapes. `extra="forbid"` means a stray `reference_outcome` in case input is rejected."""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

ID = r"^[A-Za-z0-9_-]{1,64}$"
Label = Literal["APPROVE", "DENY", "CONSIDER_EXCEPTION", "NEEDS_HUMAN_REVIEW"]
ClaimType = Literal["restriction_cited", "exception_ground", "exception_route", "exception_authorized", "condition", "fact"]
GapKey = Literal["operative_policy", "authorization_record", "assessment", "original_decision", "unclassified"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Claim(Strict):
    type: ClaimType
    topic: str = Field(min_length=1)
    value: str = Field(min_length=1)


class Evidence(Strict):
    id: str = Field(pattern=ID)
    document_id: str
    source_url: Optional[str] = None
    source_path: Optional[str] = None
    page: Optional[int] = Field(default=None, ge=1)
    paragraph: Optional[str] = None
    locator: Optional[str] = None
    kind: Literal["summary", "verified_quote", "unverified_quote"]
    party: Literal["applicant", "respondent", "record"]
    text: str = Field(min_length=1)
    bbox: Optional[list[float]] = Field(default=None, min_length=4, max_length=4)  # fractions of page: x0,y0,x1,y1 from top-left
    bbox_basis: Optional[str] = None
    verification: Optional[str] = None
    claim: Optional[Claim] = None
    confirmed: Optional[bool] = None  # False: proposed by a model, no person has checked it yet


class Document(Strict):
    id: str
    title: str
    url: Optional[str] = None
    path: Optional[str] = None
    sha256: Optional[str] = None


class MissingItem(Strict):
    key: GapKey
    description: str
    blocking: bool


class PolicyRef(Strict):
    id: str
    title: str


class CaseInput(Strict):
    case_id: str = Field(pattern=ID)
    case_number: Optional[str] = None
    date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_basis: Optional[str] = None
    authority: Optional[str] = None
    program: Optional[str] = None
    program_family: str
    category: str = "individual_reimbursement"
    device: Optional[str] = None
    issue_type: Optional[str] = None
    request: str
    positions: dict[str, str]
    documents: list[Document] = []
    evidence: list[Evidence]
    policy_refs: list[PolicyRef] = []
    missing_information: list[MissingItem] = []
    split: Literal["development", "blind", "excluded", "test", "ingested"] = "ingested"
    synthetic: bool = False
    claims_reviewed: bool = True  # False for AI-extracted claim tags: such a case cannot be approved or denied


class Condition(Strict):
    topic: str
    required_value: str


class Policy(Strict):
    id: str
    title: str
    version: str
    effective_from: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    effective_to: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    verification: Literal["verified", "unverified"]
    source: str
    allows_exception: bool = False
    conditions: list[Condition] = []
    synthetic: bool = False


class RuleConditions(Strict):
    id: str = Field(max_length=200)
    conditions: list[Condition] = Field(max_length=30)
    allows_exception: bool = False
    basis: str = Field(min_length=10, max_length=1000)  # where the rule says this


class OutcomeIn(Strict):
    """What really happened, typed by a person who says where it is written."""
    reviewer: str = Field(min_length=1, max_length=100)
    label: Literal["APPROVE", "DENY", "CONSIDER_EXCEPTION"]
    what_happened: str = Field(min_length=10, max_length=2000)
    source: str = Field(min_length=10, max_length=1000)
    paid_or_delivered: Literal["yes", "no", "unknown"] = "unknown"
    confirmed: Literal[True]


class WithdrawIn(Strict):
    reviewer: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=5, max_length=1000)


class AppealText(Strict):
    background: str = Field(min_length=40, max_length=4000)


class NeedText(Strict):
    text: str = Field(min_length=5, max_length=2000)


class HelperRequest(Strict):
    types: list[Literal["new_device", "reimbursement", "repair_replacement", "exception", "delivery_fitting", "appeal",
                        "general_review"]] = Field(min_length=1, max_length=7)


class CheckedFact(Strict):
    evidence_id: str = Field(pattern=ID)
    party: Literal["applicant", "respondent", "record"]
    claim: Optional[Claim] = None


class ReviewIn(Strict):
    """What a person may correct. The quote, its source and whether it was found on the page cannot be changed here."""
    reviewer: str = Field(min_length=1, max_length=100)
    confirmed: Literal[True]
    facts: list[CheckedFact]
    rule_links: dict[str, str] = {}  # rule reference in the case -> the saved rule it means


class Reference(Strict):
    case_id: str = Field(pattern=ID)
    case_number: Optional[str] = None
    published_disposition: str
    disposition_type: str
    normalized_label: Optional[Label] = None
    label_status: Literal["MAPPED", "OUT_OF_SCOPE", "UNMAPPED", "UNKNOWN"]
    verification: Literal["source_verified", "reviewer_checked", "summary_only", "unverified", "synthetic"]
    evaluation_eligible: bool
    source_url: Optional[str] = None
    source_sha256: Optional[str] = None
    locator: Optional[str] = None
    verified_quote: Optional[str] = None
    date: Optional[str] = None
    note: Optional[str] = None
    joint_case_numbers: list[str] = []
    implementation_outcome: Optional[dict] = None
    synthetic: bool = False


AttributionType = Literal[
    "wrong_or_superseded_policy",
    "missing_qualifying_evidence",
    "unsupported_extraction_or_citation",
    "missed_conflict_or_exception",
    "remedy_overstated",
    "insufficient_information",
]


class FeedbackIn(Strict):
    action: Literal["confirm", "correct"]
    reviewer: str = Field(min_length=1, max_length=100)
    attribution_types: list[AttributionType] = []  # required for "correct"
    comparable_features: Optional[list[str]] = None  # defaults to the suggested ones
    note: str = Field(default="", max_length=2000)
