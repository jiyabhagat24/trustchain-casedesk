// Everyday wording for what the engine stores as codes. Display only: saved records keep the original codes.
const NAMES: Record<string, string> = {
  APPROVE: "Looks like it can be approved",
  DENY: "Looks like it should be refused",
  CONSIDER_EXCEPTION: "Worth considering as a special case",
  NEEDS_HUMAN_REVIEW: "A person needs to look at this",
  OUT_OF_SCOPE: "A kind of outcome this app doesn't cover",
  UNMAPPED: "Doesn't fit any of the app's answers",
  low: "Weak", medium: "Fair", high: "Strong",
  applicant: "Person asking", respondent: "Other side", record: "Official record",
  verified_quote: "Exact quote, checked", unverified_quote: "Quote not confirmed", summary: "Summary, not exact words",
  operative_policy: "a copy of the rule", authorization_record: "permission papers", assessment: "a medical assessment",
  original_decision: "the original decision letter", unclassified: "other information",
  requested_device: "Device requested", requested_amount: "Amount requested", existing_device_problem: "Problem with the existing device",
  employee_with_benchmark_disability: "Employee with benchmark disability", secretary_approval: "Secretary’s approval",
  program_mentioned: "Program named in the papers", assessment_recorded: "Assessment on record", provider: "Provider or supplier",
  stated_ceiling: "Stated funding limit", amount_above_cap: "Amount above the limit", repair_action: "Repair or replacement requested",
  restriction: "Restriction cited", exception_reason: "Reason for an exception", urgency_documented: "Urgency documented",
  suitable_alternative: "Suitable alternative", authorized_device: "Device authorized", delivered_device: "Device delivered",
  delivery_date: "Date received", device_received: "Device received", fitting_pending: "Fitting pending", training_pending: "Training pending",
  refusal_reason: "Reason given for refusal", refusal_date: "Date of refusal", appeal_evidence: "Evidence for the appeal",
  new_evidence_after_refusal: "Evidence submitted after refusal", reported_need: "Need described", requested_support: "Support requested",
  stated_barrier: "Problem reported",
  match: "same answer", mismatch: "different answer", referred_for_review: "the app left it to a person", not_evaluable: "can't be compared",
  wrong_or_superseded_policy: "The wrong or an outdated rule was used",
  missing_qualifying_evidence: "Some proof was missing",
  unsupported_extraction_or_citation: "A quote or fact wasn't backed by the document",
  missed_conflict_or_exception: "A disagreement or special circumstance was missed",
  remedy_overstated: "The app offered more than the real decision did",
  insufficient_information: "Not enough information to say why",
  not_on_file: "we don't have a copy", unverified_copy: "our copy isn't checked", date_not_applicable: "not shown to apply on that date",
};

export const name = (code: string | null | undefined) =>
  code ? NAMES[code] ?? code.replaceAll("_", " ") : "Unknown";

/** Swaps any codes inside an engine sentence for everyday words. */
export const plain = (text: string) =>
  text.replace("Model flagged a possible conflict on", "The AI noticed a possible disagreement about")
    .replace(/\b(?:policy|gap|conflict|signal):/g, "")
    .replace(/\b(?:[A-Z]+(?:_[A-Z]+)+|APPROVE|DENY|[a-z]+(?:_[a-z]+)+|not on file|unverified copy|date not applicable)\b/g,
      (code) => name(code.replaceAll(" ", "_")));

const WHY: Record<string, [string, string]> = {
  "R-CITATION": ["At least one quote doesn't match the original document.", "Check that quote against the original page, then try again."],
  "R-POLICY": ["We don't have a checked copy of the rule this case depends on, so the app won't guess what it says.", "Get an official copy of the rule and check the dates it applied."],
  "R-POLICY-CLASH": ["Two rules that both apply ask for different things, so the app won't pick one.", "A person should decide which rule governs this case."],
  "R-GAP": ["Something essential is missing.", "Collect the items listed under \"What's missing\"."],
  "R-ALREADY-AUTHORIZED": ["The papers show a special approval was already given. What's left is to carry it out.", "Check whether it was actually carried out."],
  "R-APPROVE": ["The official records show every condition of the rule is met.", "A person should confirm this and process it."],
  "R-EXCEPTION": ["A rule stands in the way, but there is a stated reason to make an exception, and the rule allows that.", "Send it to someone with the authority to allow an exception. This is not an approval to pay."],
  "R-DENY": ["The official records show a required condition is not met, and no reason for an exception was given.", "A person should confirm this and explain the reasons in writing."],
  "R-UNREVIEWED": ["AI picked out the key points and nobody has checked them yet, so the app won't approve or refuse.", "Compare each point with its quote."],
  "R-FEEDBACK": ["A reviewer's feedback on a similar case lowered our trust in the evidence here.", "A person should check the points the two cases share."],
  "R-DEFAULT": ["The checked evidence doesn't settle the question.", "A person should weigh the points that are disputed or unproven."],
};

export const why = (rule: string, reason: string, next: string): [string, string] => WHY[rule] ?? [plain(reason), plain(next)];

export const reason = (text: string) => {
  const known: [string, string][] = [
    ["No verified policy", "We don't have a checked copy of the rule that applies."],
    ["No claim is backed", "None of the key points is backed by a checked quote."],
    ["Some claims rest on summaries", "Some points are summaries rather than exact quotes."],
    ["A verified applicable policy", "The rule is checked, the quotes are checked, nothing conflicts and nothing is missing."],
  ];
  const hit = known.find(([start]) => text.startsWith(start));
  if (hit) return hit[1];
  const list = text.match(/^(Blocking information is|Supporting records are) missing: (.+)\.$/);
  if (list) return `${list[1].startsWith("Blocking") ? "Essential information is" : "Supporting papers are"} missing: ${[...new Set(list[2].split(", "))].map(name).join(", ")}.`;
  const unproven = text.match(/^Rule requirements are not proven yet: (.+)\.$/);
  if (unproven) return `Not proven yet: ${unproven[1].split(", ").map(name).join(", ")}.`;
  return plain(text.replace("Citations failed the source check", "These quotes don't match the document")
    .replace("Evidence conflicts on", "The two sides disagree about"));
};

const QUESTIONS: Record<string, string> = {
  reimbursement_eligibility: "Should the person get their money back?",
  prior_permission: "Was permission given before the purchase?",
  public_provision: "Could they get the device through a government service?",
  department_record: "Is the department’s file complete?",
  referral: "Could the person be referred to another provider?",
};

const CLAIM_TEXT: Record<string, string> = {
  "reimbursement_eligibility:not_eligible": "They should not get their money back.",
  "reimbursement_eligibility:should_be_reimbursed": "They should get their money back.",
  "public_provision:unavailable": "A government service could not provide the device.",
  "prior_permission:refused_by_department": "The department refused permission.",
  "prior_permission:granted_by_health_ministry": "The health ministry gave permission.",
  "prior_permission:yes": "Permission was given before the purchase.",
  "prior_permission:no": "Permission was not given before the purchase.",
  "department_record:incomplete": "The department’s file is incomplete.",
  "referral:available_after_documents": "A referral was possible after the papers were submitted.",
};

const GRAPH_OUTCOMES: Record<string, [string, string]> = {
  APPROVE: ["Recommend approval", "Approval may be possible"],
  DENY: ["Recommend refusing the request", "The request may be refused"],
  CONSIDER_EXCEPTION: ["Ask for an exception", "An exception may be possible"],
  NEEDS_HUMAN_REVIEW: ["A person needs to review this", "A person needs to review this"],
};

export const graphLabel = (kind: string, label: string) => {
  if (kind === "recommendation") {
    const [code] = label.split(" ");
    const outcome = GRAPH_OUTCOMES[code];
    if (outcome) return label.endsWith("(provisional)") ? outcome[1] : outcome[0];
  }
  if (kind === "claim") {
    return label.replace(/^\S+ (\w+): (.+?) = (.+)$/, (_, who, topic, value) => {
      const speaker = who === "applicant" ? "Person asking" : name(who);
      return `${speaker}\n${CLAIM_TEXT[`${topic}:${value}`] ?? `${name(topic)}: ${name(value)}`}`;
    });
  }
  if (kind === "conflict") {
    const topic = label.replace(/^Conflict: /, "");
    return `Still disputed\n${QUESTIONS[topic] ?? name(topic)}`;
  }
  if (kind === "document") {
    if (/^annotated dataset summaries$/i.test(label)) return "Case summaries";
    if (/order file|order copy/i.test(label)) return "Official case record";
  }
  if (kind === "rule") {
    if (label.startsWith("R-")) return "What the app checked";
    const status = label.match(/\[([^\]]+)\]$/)?.[1];
    return status === "applies" ? "Government rule used here" : "Government rule to check";
  }
  return label;
};
