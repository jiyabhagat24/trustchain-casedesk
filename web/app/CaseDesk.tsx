"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { name, reason } from "./words";
import CaseAudit from "./CaseAudit";

type Claim = { type: string; topic: string; value: string };
type Ev = { id: string; document_id: string; page?: number; kind: string; party: string; text: string; claim?: Claim; confirmed?: boolean; verification?: string };
type Rule = { clause?: { page: number; text: string; ocr: boolean } | null; id: string; title: string; version: string; effective_from: string; effective_to?: string; source: string; conditions: { topic: string; required_value: string }[] };
type View = {
  case: { case_id: string; request: string; date?: string; synthetic: boolean; documents: { id: string; title: string; sha256?: string }[]; evidence: Ev[]; claims_reviewed: boolean };
  policies: Rule[]; candidates: (Rule & { score: number })[]; all_rules: { id: string; title: string; conditions: number }[];
  confidence?: string; confidence_reasons?: string[];
  exception_allowed?: boolean | null;
  result: { relied_on: string[]; recommendation: string; rule_id: string; reason: string; next_step: string; checklist: { policy_id: string; topic: string; required_value: string; status: string; evidence_ids: string[] }[];
    policy_issues: { policy_id: string; issue: string }[]; open_gaps: { key: string; description: string; blocking: boolean }[]; flagged_citations: string[] };
  conflicts: { topic: string; values: string[]; why_it_matters: string; model_note?: { really_disagree: boolean; why: string }; passages: Ev[] }[];
  uploads: { document: { sha256: string; title: string }; extracted: boolean }[]; local_files: string[]; evidence_with_image: string[];
  history: { created_at: string; what: string; reviewer?: string; reason?: string }[];
  kind: string; fields: string[]; required: Record<string, string>; model: { available: boolean; model: string; detail: string };
};
type Job = { job_id: string; status: string; step: string };
type SavedDecision = { id: string; confidence: string; recommendation: string };

const OUTCOME: Record<string, [string, string]> = {
  APPROVE: ["Recommend reimbursement", "APPROVE"], DENY: ["Recommend denial", "DENY"],
  CONSIDER_EXCEPTION: ["Refer for exception", "CONSIDER_EXCEPTION"], NEEDS_HUMAN_REVIEW: ["Needs review", "NEEDS_HUMAN_REVIEW"],
};
const AGENTS: Record<string, { label: string; name: string; task: string }> = {
  new_device: { label: "Request a new device", name: "New device agent", task: "Finds the device requested, any named program, and the assessment or prescription." },
  reimbursement: { label: "Reimbursement", name: "Reimbursement agent", task: "Checks the invoice, provider, purchase date, prior approval, and any stated reimbursement limit." },
  repair_replacement: { label: "Repair or replacement", name: "Repair and replacement agent", task: "Checks the type of request, issue date, repair history, and changes in needs." },
  exception: { label: "Ask for an exception", name: "Exception agent", task: "Finds the restriction and documents any urgency or lack of a suitable alternative." },
  delivery_fitting: { label: "Delivery or fitting", name: "Delivery and fitting agent", task: "Checks which device was authorized, what arrived, and whether fitting or training is pending." },
  appeal: { label: "Appeal a refusal", name: "Appeal agent", task: "Finds the original refusal reason and evidence submitted in response." },
  general_review: { label: "Other case", name: "General review", task: "Finds what support the person needs, what they requested, and what got in the way." },
};
const words = (kind: string, code: string) => kind !== "reimbursement" && code === "APPROVE" ? "Recommend approval" : OUTCOME[code][0];
const MARK: Record<string, string> = { met: "✓ Met", not_met: "✗ Not met", missing: "No proof yet", conflicting: "⚠ Conflicting" };
const label = (code: string) => (code === "yes" ? "yes" : code === "not_met" || code === "no" ? "no" : name(code));

async function api<T>(path: string, body?: unknown, method = body ? "POST" : "GET"): Promise<T> {
  const form = body instanceof FormData;
  const res = await fetch("/api" + path, { method, headers: body && !form ? { "Content-Type": "application/json" } : undefined, body: form ? body : body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => null);
  if (!res.ok || !data) throw new Error(typeof data?.detail === "string" ? data.detail : `The app did not answer (${res.status}). Check what you typed, or start the app again.`);
  return data as T;
}

export default function CaseDesk({ creating = false }: { creating?: boolean }) {
  const router = useRouter();
  const [cases, setCases] = useState<{ case_id: string; synthetic: boolean; device?: string }[]>([]);
  const [view, setView] = useState<View | null>(null);
  const [who, setWho] = useState("");
  const [pendingRule, setPendingRule] = useState<string>();
  const [ruleFilter, setRuleFilter] = useState("");
  const [openFacts, setOpenFacts] = useState<Record<string, boolean>>({});
  const [ruleError, setRuleError] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [auditDecision, setAuditDecision] = useState<string>();
  const [saved, setSaved] = useState<SavedDecision | null>(null);
  const currentSearch = useRef<string | null>(null);
  const id = view?.case.case_id;
  const confidence = saved?.confidence ?? view?.confidence;
  // decision.confidence() runs nine checks and gives one reason per failed check ("high" has one, saying all passed)
  const checksPassed = view?.confidence && view.confidence_reasons ? 9 - (view.confidence === "high" ? 0 : view.confidence_reasons.length) : null;
  const appliedRule = view?.policies[0];
  const selectedRule = pendingRule ?? appliedRule?.id ?? "";
  const ruleOptions = view?.all_rules.filter((r) => r.id === selectedRule ||
    `${r.title} ${r.id}`.toLowerCase().includes(ruleFilter.trim().toLowerCase()));
  const approvedDevices = new Set(view?.case.evidence.filter((e) => e.kind === "verified_quote" && e.claim?.topic === "authorized_device")
    .map((e) => e.claim!.value.trim().toLowerCase()));
  const deliveredDevices = new Set(view?.case.evidence.filter((e) => e.kind === "verified_quote" && e.claim?.topic === "delivered_device")
    .map((e) => e.claim!.value.trim().toLowerCase()));
  const deliveryMismatch = approvedDevices.size === 1 && deliveredDevices.size === 1 &&
    !deliveredDevices.has([...approvedDevices][0]);
  const passages = new Map<string, Ev[]>();
  for (const evidence of view?.case.evidence ?? []) {
    const key = JSON.stringify([evidence.document_id, evidence.page, evidence.text.replace(/\s+/g, " ").trim()]);
    const existing = passages.get(key);
    if (existing) existing.push(evidence);
    else passages.set(key, [evidence]);
  }

  const list = useCallback(async () => {
    const cases = await api<{ case_id: string; synthetic: boolean; device?: string }[]>("/cases");
    setCases(cases);
    return cases;
  }, []);
  const open = useCallback(async (caseId: string) => { setView(await api<View>(`/review/cases/${caseId}`)); setSaved(null); setPendingRule(undefined); setRuleError(""); setOpenFacts({}); }, []);
  useEffect(() => {
    const sync = () => {
      const search = window.location.search;
      if (currentSearch.current === search) return;
      currentSearch.current = search;
      const params = new URLSearchParams(search);
      const caseId = params.get("case");
      setJob(null);
      setError("");
      setAuditDecision(params.get("decision") ?? undefined);
      setBusy(true);
      const loadPage = async () => {
        if (creating) {
          await list();
        } else if (caseId) {
          await Promise.all([list(), open(caseId)]);
        } else {
          const [first] = await list();
          if (first) await open(first.case_id);
          else setView(null);
        }
      };
      loadPage()
        .catch((e) => { setView(null); setError(e.message); })
        .finally(() => setBusy(false));
    };
    sync();
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, [creating, list, open]);

  const work = async (task: () => Promise<void>, showError = setError) => {
    setBusy(true); setError("");
    try { await task(); } catch (e) { showError((e as Error).message); } finally { setBusy(false); }
  };
  const selectCase = async (caseId: string) => {
    const url = `/?case=${encodeURIComponent(caseId)}`;
    if (creating) {
      router.push(url);
      return;
    }
    setJob(null);
    setAuditDecision(undefined);
    await open(caseId);
    window.history.pushState(null, "", url);
    currentSearch.current = window.location.search;
    window.scrollTo({ top: 0 });
  };
  // every reviewer action goes through here: sign, send, rerun the rules, say what moved
  const act = (path: string, body: Record<string, unknown>, showError?: (message: string) => void, onSaved?: () => void) => work(async () => {
    if (!who.trim()) throw new Error("Enter your reviewer name to save changes.");
    const after = await api<View>(`/review/cases/${id}/${path}`, { ...body, reviewer: who, confirmed: true });
    setView(after); setSaved(null);
    if (path === "rule") setPendingRule(undefined);
    onSaved?.();
  }, showError);
  const saveFact: FactSender = (body, showError, onSaved) => act("facts", body, showError, () => {
    const evidenceId = body.evidence_id;
    if (typeof evidenceId === "string") setOpenFacts((previous) => ({ ...previous, [evidenceId]: true }));
    onSaved();
  });

  const removeCase = (caseId: string) => {
    if (!window.confirm(`Delete case ${caseId} from the case desk? Its audit history will be kept.`)) return;
    void work(async () => {
      await api(`/review/cases/${encodeURIComponent(caseId)}`, undefined, "DELETE");
      setCases((previous) => previous.filter((entry) => entry.case_id !== caseId));
      if (id === caseId) {
        setView(null); setJob(null); setSaved(null); setAuditDecision(undefined);
        const url = new URL(window.location.href);
        url.searchParams.delete("case");
        url.searchParams.delete("decision");
        url.hash = "";
        window.history.replaceState(null, "", url);
        currentSearch.current = window.location.search;
      }
    });
  };

  useEffect(() => {
    if (!job || job.status !== "running" || !id) return;
    let active = true;
    const timer = setTimeout(async () => {
      try {
        const next = await api<Job>(`/review/jobs/${job.job_id}`);
        if (!active) return;
        if (next.status !== "running") { const after = await api<View>(`/review/cases/${id}`); if (!active) return; setView(after); setSaved(null); }
        setJob(next);
      } catch (e) { if (active) { setJob(null); setError((e as Error).message); } }
    }, 600);
    return () => { active = false; clearTimeout(timer); };
  }, [job, id]); // eslint-disable-line react-hooks/exhaustive-deps

  const pdf = (e: Ev) => (view!.local_files.includes(e.document_id) ? `/api/review/cases/${id}/documents/${e.document_id}#page=${e.page ?? 1}` : null);
  const title = (docId: string) => view!.case.documents.find((d) => d.id === docId)?.title ?? docId;
  const cite = (e: Ev) => {
    const href = pdf(e), words = `${e.id}: ${title(e.document_id)}, page ${e.page ?? "?"}`;
    if (href) return <a href={href} target="_blank" rel="noreferrer">{words} (open)</a>;
    if (view!.evidence_with_image.includes(e.id)) return <a href={`/api/cases/${id}/evidence/${e.id}/image`} target="_blank" rel="noreferrer">{words} (see the lines)</a>;
    return <span>{e.page ? words : `${e.id}: ${title(e.document_id)}`} <small>(no picture)</small></span>;
  };

  const saveTrace = async (caseId: string) => {
    const trace = await api<SavedDecision>(`/cases/${caseId}/decisions`, undefined, "POST");
    setSaved(trace);
    setAuditDecision(trace.id);
  };

  const caseList = (
    <ul className="cases">
      {cases.map((c) => <li key={c.case_id} className="case-row">
        <button disabled={busy} aria-current={c.case_id === id} onClick={() => work(() => selectCase(c.case_id))}>
          <strong>{c.case_id}</strong>
          <span>{c.synthetic ? "Made-up test case" : c.device ?? "Uploaded case"}</span>
        </button>
        <button type="button" className="case-trash" disabled={busy || (c.case_id === id && job?.status === "running")}
          aria-label={`Delete case ${c.case_id}`} title={`Delete case ${c.case_id}`} onClick={() => removeCase(c.case_id)}>
          <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5m4-5v5" />
          </svg>
        </button>
      </li>)}
    </ul>
  );

  return (
    <div className="shell">
      <aside className="menu">
        <div className="brand">
          <span className="logo" aria-hidden="true">✓</span>
          <div><strong>Case desk</strong><small>Assistive-device funding · India</small></div>
        </div>
        <nav aria-label="Cases">
          <p className="menu-title">Cases</p>
          {caseList}
          <Link className="add" href="/new-case" aria-current={creating ? "page" : undefined}>+ Add a case</Link>
          <Link className="add" href="/metrics">Metrics</Link>
        </nav>
        {view && <nav aria-label="Case tools" className="cases case-tools">
          <a href="#case-documents">1. Documents</a>
          <a href="#evidence">2. Evidence</a>
          <a href="#case-rule">3. Rule</a>
          <a href="#decision">4. Decision and confidence</a>
          <a href="#audit-details">5. Compare outcomes</a>
          <a href="#evidence-graph">Evidence graph and audit trail</a>
        </nav>}
      </aside>
      <main>
      <header className="top">
        <p className="eyebrow">Assistive-device funding</p>
        <h1>{creating ? "Add a case" : id ? `Case ${id}` : "Case desk"}</h1>
      </header>
      {busy && <p role="status" className="working">Working…</p>}
      {error && <p className="error" role="alert">{error}</p>}

      {creating && <section id="new-case" aria-label="New case details">
        <p>Enter a few details. You can upload your PDF after creating the case.</p>
        <form onSubmit={(ev) => { ev.preventDefault(); const f = Object.fromEntries(new FormData(ev.currentTarget)); work(async () => {
          await api("/review/cases", f);
          await selectCase(String(f.case_id));
        }); }}>
          <p><label>Case ID <input name="case_id" required pattern="[A-Za-z0-9_\-]{1,64}" /></label> <label>Date of the claim <input name="date" type="date" required /></label></p>
          <p><label>Kind of case <select name="kind" defaultValue="reimbursement">
            {Object.entries(AGENTS).map(([kind, agent]) => <option key={kind} value={kind}>{agent.label}</option>)}
          </select></label></p>
          <p><label>Scheme (for example CGHS) <input name="program" maxLength={100} /></label></p>
          <p><label>What is being asked? <textarea name="request" required minLength={10} maxLength={2000} style={{ width: "100%" }} /></label></p>
          <button className="primary" disabled={busy}>Create case</button>
        </form>
      </section>}
      {!creating && !view && !busy && !error && <p>Choose a case or select Add a case in the sidebar.</p>}

      {view && <>
        {view.case.synthetic && <p className="warn">This is a made-up demonstration. No real person or rule.</p>}
        <section><h2>The request</h2><p className="question">{view.case.request}</p></section>

        <section id="case-documents">
          <h2>1. Add your documents</h2>
          <p><small>Document reading runs on this computer with Ollama.</small></p>
          <details>
            <summary>Agents for this case</summary>
            <ul>
              <li><strong>Case coordinator</strong> selects the specialist, passes it the selected pages and rule requirements, and tracks progress.</li>
              <li><strong>{(AGENTS[view.kind] ?? AGENTS.general_review).name}</strong> · {(AGENTS[view.kind] ?? AGENTS.general_review).task}</li>
              <li><strong>Evidence checker</strong> checks quotes and page numbers, and asks a second reader about difficult evidence when one is enabled.</li>
              <li><strong>Conflict reviewer</strong> compares passages that give different answers and explains the disagreement.</li>
              <li><strong>Reviewer feedback</strong> helps the specialist look for fields people have corrected in similar cases.</li>
            </ul>
          </details>
          <ul>{view.case.documents.map((d) => {
            const up = view.uploads.find((u) => u.document.sha256 === d.sha256);
            return <li key={d.id}>{view.local_files.includes(d.id) ? <a href={`/api/review/cases/${id}/documents/${d.id}`} target="_blank" rel="noreferrer">{d.title}</a> : d.title}
              {up && <> <button type="button" disabled={busy || job?.status === "running"} onClick={() => work(async () => setJob(await api<Job>(`/review/cases/${id}/documents/${up.document.sha256}/retry`, undefined, "POST")))}>{up.extracted ? "Read again" : "Retry reading"}</button></>}</li>;
          })}</ul>
          {!view.model.available && <p role="status">Automatic reading is unavailable. You can attach the PDF and add facts by hand.</p>}
          <form onSubmit={(ev) => { ev.preventDefault(); const data = new FormData(ev.currentTarget); work(async () => setJob(await api<Job>(`/review/cases/${id}/documents`, data))); }}>
            <p><label>Attach a PDF <input type="file" name="file" accept="application/pdf" required /></label></p>
            <p><label>Pages (leave blank for all) <input name="pages" placeholder="1,2" /></label></p>
            <p><label>Stop before (optional) <input name="stop_before" placeholder="First words of the ruling" /></label></p>
            <button disabled={busy || job?.status === "running"}>Attach and read</button>
          </form>
          {job && <p role="status" className={job.status === "failed" ? "error" : ""}>{job.step}</p>}
        </section>

        <section id="evidence">
          <h2>2. Facts and where they are written</h2>
          {view.kind === "delivery_fitting" && deliveryMismatch && <p className="warn">The papers name different devices for authorization and delivery. Check both passages below.</p>}
          {!view.case.evidence.length && <p>No facts yet.</p>}
          {[...passages.values()].map((group) => <div className="box" key={`${id}-${group[0].id}`} style={{ marginBottom: 8 }}>
            <blockquote>{group[0].text}</blockquote>
            {group.map((e) => <div className="passage-fact" key={e.id}>
            <p>{cite(e)} <span className="tag">{e.kind === "unverified_quote" ? "Quote NOT found on the page" : e.confirmed === false ? "Needs your check" : e.claim ? "Checked" : "Set aside"}</span></p>
            {e.claim ? <details open={openFacts[e.id] ?? (e.confirmed === false)} onToggle={(event) => {
              const isOpen = event.currentTarget.open;
              setOpenFacts((previous) => previous[e.id] === isOpen ? previous : { ...previous, [e.id]: isOpen });
            }}><summary>{name(e.claim.topic)}: {label(e.claim.value)} — {e.confirmed === false ? "check or correct" : "correct"}</summary>
              <FactForm view={view} ev={e} busy={busy} reviewer={who} setReviewer={setWho} send={saveFact} />
              {e.confirmed === false && <form onSubmit={(ev) => { ev.preventDefault(); act("facts/remove", { evidence_id: e.id, reason: new FormData(ev.currentTarget).get("reason") }); }}>
                <label>Not a real fact? Say why <input name="reason" required minLength={5} /></label> <button disabled={busy}>Remove it</button></form>}
            </details> : <p><small>{e.verification}</small></p>}
            </div>)}
          </div>)}
          <details><summary>Add a missing fact by hand</summary>
            {view.local_files.length ? <FactForm key={id} view={view} busy={busy} reviewer={who} setReviewer={setWho} send={saveFact} /> : <p>Attach a PDF in step 1 so the words can be checked against its page.</p>}
          </details>
        </section>

        <section id="case-rule">
          <h2>3. Apply the rule</h2>
          {!appliedRule && <p className="warn">No rule has been applied to this case yet.</p>}
          <p><label>Reviewer name <input id="case-reviewer" value={who} maxLength={100} onChange={(event) => setWho(event.target.value)} /></label></p>
          {view.all_rules.length > 0 ? <form onSubmit={(event) => {
            event.preventDefault();
            setRuleError("");
            if (selectedRule !== appliedRule?.id) act("rule", { policy_id: selectedRule }, setRuleError);
          }}>
            <p><label>Find a rule by name or ID <input value={ruleFilter} onChange={(event) => setRuleFilter(event.target.value)} /></label></p>
            <p><label>Choose a verified rule<br />
              <select id="rule-picker" required value={selectedRule} disabled={busy} onChange={(event) => {
                setPendingRule(event.target.value); setRuleError("");
              }}>
                <option value="" disabled>Choose a rule</option>
                {ruleOptions?.map((r) => <option key={r.id} value={r.id}>{r.title} ({r.id})</option>)}
              </select>
            </label></p>
            {!ruleOptions?.length && <p role="status">No rules match that search.</p>}
            <button type="submit" className="primary" disabled={busy || !selectedRule || selectedRule === appliedRule?.id}>Apply rule</button>
            {ruleError && <p className="error" role="alert">{ruleError}</p>}
          </form> : <p>No verified rules are available.</p>}
          {appliedRule && <p role="status"><strong>Applied to this case:</strong> {appliedRule.title}</p>}
          {view.kind === "exception" && <p>{view.exception_allowed == null ? "Apply a rule that covers this case to check whether it allows an exception."
            : view.exception_allowed ? "The applicable rule allows exceptions. Review the stated reason below."
            : "The applicable rule does not show an exception option."}</p>}
          {view.policies.map((p) => <details key={p.id}>
            <summary>Rule source and dates</summary>
            <p><small>{p.id} · version {p.version} · applies from {p.effective_from}{p.effective_to ? ` to ${p.effective_to}` : ""}</small></p>
            <p><small>Where it comes from: {p.source}</small></p>
            {!p.conditions.length && <p className="warn">Nobody has typed in what this rule requires, so it cannot settle a claim.</p>}
          </details>)}
          {view.result.policy_issues.map((i) => <p className="warn" key={i.policy_id}>{i.policy_id}: {name(i.issue)}</p>)}
          {view.candidates.length > 0 && <details><summary>Suggested rules</summary><ul>{view.candidates.map((c) => <li key={c.id}>{c.title} <small>({c.conditions.length} requirement(s))</small>{" "}
            <button type="button" disabled={busy || selectedRule === c.id} onClick={() => {
              setPendingRule(c.id); setRuleError("");
            }}>{selectedRule === c.id ? "Selected" : "Choose this rule"}</button>
            {c.clause && <details><summary>Closest wording, page {c.clause.page}{c.clause.ocr && " (read from a scan, may have mistakes)"}</summary>
              <blockquote>{c.clause.text}</blockquote><a href={`/api/review/rules/${encodeURI(c.id)}/document#page=${c.clause.page}`} target="_blank" rel="noreferrer">Open the official document</a></details>}</li>)}</ul></details>}
        </section>

        <section>
          <h2>What the rule needs</h2>
          <p><small>Only an official record counts as proof. A statement by either side does not.</small></p>
          {!view.result.checklist.length ? <p>Pick a rule with requirements to get a checklist.</p> :
            <table><thead><tr><th scope="col">The rule requires</th><th scope="col">Now</th><th scope="col">Evidence</th></tr></thead>
              <tbody>{view.result.checklist.map((c) => <tr key={c.policy_id + c.topic}>
                <th scope="row">{name(c.topic)}: {label(c.required_value)}</th><td><strong>{c.status === "missing" && c.evidence_ids.length ? "Said, but not proven" : MARK[c.status]}</strong></td>
                <td>{c.evidence_ids.length ? c.evidence_ids.map((i) => <div key={i}>{cite(view.case.evidence.find((e) => e.id === i)!)}</div>) : "Not found in the papers so far. Attach a paper that shows it, or add the fact in step 2."}</td>
              </tr>)}</tbody></table>}
          {view.result.open_gaps.length > 0 && <h3>Also needed</h3>}
          {view.result.open_gaps.map((g) => <p key={g.description} className={g.blocking ? "warn" : ""}>{g.description}{" "}
            {g.description.includes("could not be read") && <button type="button" onClick={() => act("page-checked", { description: g.description })}>I checked that page myself</button>}</p>)}
        </section>

        {view.conflicts.map((c) => <section key={c.topic}>
          <h2>The records disagree: {name(c.topic)}</h2>
          <p><strong>Why it matters:</strong> {c.why_it_matters}</p>
          {c.model_note && <p><small>Local model&apos;s view (advice only): {c.model_note.really_disagree ? "these do disagree." : "these may not disagree."} {c.model_note.why}</small></p>}
          <form onSubmit={(ev) => { ev.preventDefault(); const f = new FormData(ev.currentTarget); act("resolve", { topic: c.topic, keep_evidence_id: f.get("keep"), reason: f.get("reason") }); }}>
            <div className="cols">{c.passages.map((e) => <div className="box" key={e.id}>
              <p>{cite(e)}</p>
              <blockquote>{e.text}</blockquote>
              <p><small>{name(e.party)} · {name(e.kind)} · says: {label(e.claim!.value)}</small></p>
              <label><input type="radio" name="keep" value={e.id} required /> This one is right</label>
            </div>)}</div>
            <p><label>What did you check? <textarea name="reason" required minLength={10} maxLength={1000} style={{ width: "100%" }} /></label></p>
            <button className="primary" disabled={busy}>Settle it and run the rules again</button> <small>Or leave it open.</small>
          </form>
        </section>)}

        <section id="decision" className="verdict" data-v={OUTCOME[view.result.recommendation][1]} aria-live="polite">
          <h2>4. Save the decision</h2>
          <p className="stamp">{words(view.kind, view.result.recommendation)}</p>
          <p><strong>Why:</strong> {view.result.reason} <small>({view.result.rule_id})</small></p>
          <p><strong>Next:</strong> {view.conflicts.length ? "Check the passages in the disagreement section and settle the difference." : view.result.next_step}</p>
          <p><small>This is advice from fixed rules. A person makes the decision.{!view.case.claims_reviewed && " Some facts still need checking, so it cannot recommend paying or refusing."}</small></p>
          <div className="box">
            <h3>Evidence confidence: {confidence ? name(confidence) : "Unavailable"}</h3>
            {confidence && <div className="meter" data-level={confidence} aria-hidden="true"><i /><i /><i /></div>}
            {checksPassed !== null && <p><strong>{checksPassed} of 9 evidence checks passed.</strong> <small>This measures the evidence. It is not the chance that the suggestion is right.</small></p>}
            {!saved && !!view.confidence_reasons?.length && <ul>{view.confidence_reasons.map((r) => <li key={r}>{reason(r)}</li>)}</ul>}
            {!confidence && <p>Save a decision trace to see its confidence estimate.</p>}
            {saved && <p>Saved recommendation: {words(view.kind, saved.recommendation)}</p>}
          </div>
          <h3>Evidence relied on</h3>
          {view.result.relied_on.length ? <ul>{view.case.evidence.filter((e) => view.result.relied_on.includes(e.id))
            .map((e) => <li key={e.id}>{cite(e)}</li>)}</ul> : <p>No passage settled the recommendation.</p>}
          <button type="button" className="primary" disabled={busy || job?.status === "running"}
            onClick={() => work(() => saveTrace(view.case.case_id))}>Save decision trace</button>
          {saved && <>{" · "}<a href={`/api/decisions/${saved.id}/trace`} download>Download decision trace</a></>}
        </section>


        <section id="audit-details">
          <h2>5. Compare with the actual outcome</h2>
          <CaseAudit
            key={view.case.case_id}
            caseId={view.case.case_id}
            decisionId={auditDecision}
            reviewerName={who}
            onPolicyChanged={() => work(() => open(view.case.case_id))}
          />
        </section>
        {view.history.length > 0 && <details><summary>Case activity</summary><ul>{view.history.map((h) => <li key={h.created_at}><small>{h.created_at.slice(0, 19).replace("T", " ")}</small> {h.what}{h.reviewer && ` by ${h.reviewer}`}{h.reason && `: ${h.reason}`}</li>)}</ul></details>}
      </>}
      </main>
    </div>
  );
}

type FactSender = (body: Record<string, unknown>, showError: (message: string) => void, onSaved: () => void) => Promise<void>;

function FactForm({ view, ev, busy, reviewer, setReviewer, send }: {
  view: View; ev?: Ev; busy: boolean; reviewer: string; setReviewer: (name: string) => void; send: FactSender;
}) {
  const [field, setField] = useState(ev?.claim?.topic ?? view.fields[0]);
  const [showReviewer, setShowReviewer] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);
  const need = view.required[field];
  const start = ev?.claim?.value ?? "";
  return (
    <form onChange={() => { setSaved(false); setError(""); }} onSubmit={(event) => {
      event.preventDefault();
      setSaved(false); setError("");
      if (!reviewer.trim()) {
        setShowReviewer(true);
        setError("Enter your reviewer name here, then save the fact again.");
        return;
      }
      const f = Object.fromEntries(new FormData(event.currentTarget));
      const body: Record<string, unknown> = { party: f.party, field, value: f.value, quote: f.quote, page: Number(f.page), document_id: f.document_id };
      if (ev) body.evidence_id = ev.id;
      setSaving(true);
      void send(body, setError, () => setSaved(true)).finally(() => setSaving(false));
    }}>
      <p><label>About <select value={field} onChange={(e) => setField(e.target.value)}>{view.fields.map((x) => <option key={x} value={x}>{name(x)}</option>)}</select></label>{" "}
        <label>It says {need ? <select name="value" key={field} required defaultValue={start === need ? "yes" : start === "not_met" || start === "no" ? "no" : ""}>
          <option value="" disabled>Choose…</option><option value="yes">yes, the requirement is shown</option><option value="no">no, it is not met</option></select>
          : <input name="value" key={field} required maxLength={200} defaultValue={start} />}</label>{" "}
        <label>Written by <select name="party" defaultValue={ev?.party ?? "record"}><option value="record">an official record</option><option value="applicant">the person asking</option><option value="respondent">the other side</option></select></label></p>
      <p><label>Paper <select name="document_id" defaultValue={ev?.document_id}>{view.case.documents.filter((d) => view.local_files.includes(d.id) || d.id === ev?.document_id).map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}</select></label>{" "}
        <label>Page <input name="page" type="number" min={1} required defaultValue={ev?.page ?? 1} style={{ width: 90 }} /></label></p>
      <p><label>The exact words on that page <textarea name="quote" required minLength={5} maxLength={2000} defaultValue={ev?.text} style={{ width: "100%" }} /></label></p>
      {showReviewer && <p><label>Reviewer name <input required value={reviewer} maxLength={100} onChange={(event) => setReviewer(event.target.value)} /></label></p>}
      <button className="primary" disabled={busy}>{saving ? "Saving…" : ev ? "I checked this. Save" : "Check the words and add"}</button>
      {saved && <p role="status">Fact saved.</p>}
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  );
}
