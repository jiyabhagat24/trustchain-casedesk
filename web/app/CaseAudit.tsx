"use client";

import { Background, Controls, ReactFlow, useNodesState } from "@xyflow/react";
import { useCallback, useEffect, useState } from "react";
import { Outcome, Seal } from "./Learn";
import RulesForm from "./Rules";
import { graphLabel, name, plain, reason, why } from "./words";
import Blockers from "./Blockers";

type Evidence = { id: string; document_id: string; source_url?: string; source_path?: string; page?: number; paragraph?: string;
  locator?: string; kind: string; party: string; text: string; bbox?: number[]; bbox_basis?: string; verification?: string;
  claim?: { type: string; topic: string; value: string } };
type Case = { case_id: string; case_number?: string; date?: string; authority?: string; device?: string; issue_type?: string; request: string;
  positions: Record<string, string>; documents: { id: string; title: string; url?: string }[]; evidence: Evidence[];
  missing_information: { key: string; description: string; blocking: boolean }[]; synthetic: boolean; split: string; evidence_with_image: string[];
  policy_refs: { id: string; title: string }[]; claims_reviewed: boolean; reviewed_by?: string; compared_before: boolean };
type Trace = { policy_issues?: { policy_id: string; issue: string }[]; measured?: { right: number; total: number; score: number | null; low: number | null; high: number | null; unused?: { right: number; total: number } | null }; answer?: { label: string; firm: boolean; basis: string; evidence_ids: string[]; assumes: string[] }; track_record?: { matched: string[]; missed: string[] }; id: string; created_at: string; case_id: string; recommendation: string; rule_id: string; reason: string; next_step: string;
  confidence: string; confidence_reasons: string[]; policy_version: string; evidence_used: string[]; case_snapshot: Case; features: string[];
  conflicts: { topic: string; values: string[]; evidence_ids: string[] }[]; missing_information: Case["missing_information"];
  feedback_applied: { feedback_id: string; from_case: string }[] };
type Audit = { id: string; status: string; explanation: string; predicted: { label: string; source: string; provisional?: boolean };
  published: { label: string; disposition: string; source: string }; implementation_outcome: Record<string, unknown> | null;
  suggested_attributions: { type: string; explanation: string; comparable_features: string[] }[] };
type Feedback = { id: string; decision_id: string; action: string; reviewer: string; attribution_types: string[]; comparable_features: string[]; verified: boolean; supersedes?: string; created_at: string };
type Prediction = { decision_id: string; suggestion: string; reasoning: string; evidence_ids: string[]; disagrees: boolean;
  rule_recommendation: string; outcome_comparison?: { status: string; actual_label?: string } | null };
type History = { actual_outcome_available?: boolean; actual_outcome_recorded?: boolean; decisions: Trace[];
  audits: { decision_id: string; status: string }[]; feedback: Feedback[]; local_predictions?: Prediction[] };
type Graph = { nodes: { id: string; kind: string; label: string; evidence_id?: string }[]; edges: { id: string; source: string; target: string; label: string }[] };

const TYPES = ["wrong_or_superseded_policy", "missing_qualifying_evidence", "unsupported_extraction_or_citation",
  "missed_conflict_or_exception", "remedy_overstated", "insufficient_information"];

async function api<T>(path: string, body?: unknown, method = body ? "POST" : "GET"): Promise<T> {
  const res = await fetch("/api" + path, { method, headers: body ? { "Content-Type": "application/json" } : undefined, body: body ? JSON.stringify(body) : undefined });
  const text = await res.text();
  let data: any;
  try { data = JSON.parse(text); } catch { throw new Error(`The app did not answer (${res.status}). Try double-clicking start.bat.`); }
  if (!res.ok && String(data.detail).startsWith("No reference outcome")) throw new Error("There is no real decision saved for this case, so there is nothing to compare with. This is normal for a case you added.");
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail));
  return data as T;
}

const COLUMN: Record<string, number> = { document: 0, claim: 1, conflict: 2, policy: 2, engine: 3, recommendation: 4 };
const FILL: Record<string, string> = { document: "#fff3c4", claim: "#e0efff", rule: "#ece7ff", conflict: "#ffe0d6", recommendation: "#d8f5e6" };

const ANSWER_FILL = [["APPROVE", "#86efac"], ["DENY", "#fca5a5"], ["CONSIDER_EXCEPTION", "#fcd34d"]];

function layout(graph: Graph, selected?: string) {
  const used: number[] = [];
  return graph.nodes.map((n) => {
    const col = COLUMN[n.id.startsWith("pol:") ? "policy" : n.id === "rule:engine" ? "engine" : n.kind];
    const row = (used[col] = (used[col] ?? -1) + 1);
    const wording = graphLabel(n.kind, n.label);
    return { id: n.id, position: { x: col * 235, y: row * 95 + (col >= 3 ? 150 : 0) },
      data: { label: <span title={n.label}>{wording}</span>, evidence: n.evidence_id },
      sourcePosition: "right" as any, targetPosition: "left" as any, ariaLabel: wording.replaceAll("\n", " — "),
      type: n.kind === "document" ? "input" : n.kind === "recommendation" ? "output" : "default",
      style: { background: n.kind === "recommendation" ? ANSWER_FILL.find(([a]) => n.label.startsWith(a))?.[1] ?? "#e5e7eb" : FILL[n.kind], width: 205, fontSize: 16, lineHeight: 1.25, whiteSpace: "pre-line" as const, border: n.evidence_id && n.evidence_id === selected ? "3px solid #d97706" : "1px solid #64748b" } };
  });
}

// React Flow stores each node's measured size on the node. Replacing the nodes on every render loses it and
// leaves them invisible, so keep them in state and merge updates over the old objects.
function EvidenceGraph({ graph, picked, onPick }: { graph: Graph; picked?: string; onPick: (id: string) => void }) {
  const [nodes, setNodes, onNodesChange] = useNodesState(layout(graph, picked));
  useEffect(() => {
    setNodes((old) => layout(graph, picked).map((n) => ({ ...old.find((o) => o.id === n.id), ...n })));
  }, [graph, picked, setNodes]);
  return (
    <ReactFlow nodes={nodes} onNodesChange={onNodesChange}
      edges={graph.edges.map((e) => ({ id: e.id, source: e.source, target: e.target, animated: e.label === "unresolved" }))}
      fitView nodesDraggable={false} nodesConnectable={false} minZoom={0.2}
      onNodeClick={(_, node) => node.data.evidence && onPick(node.data.evidence as string)}>
      <Background /><Controls showInteractive={false} />
    </ReactFlow>
  );
}

function Source({ doc, ev }: { doc: Case; ev?: Evidence }) {
  if (!ev) return <p>Click a point in the list or the picture to see where it came from.</p>;
  const source = doc.documents.find((d) => d.id === ev.document_id);
  const url = ev.source_url || source?.url;
  return (
    <div aria-live="polite">
      <p><strong>{ev.id}</strong> <span className="tag">{name(ev.kind)}</span> <span className="tag">Said by: {name(ev.party)}</span></p>
      <blockquote>{ev.text}</blockquote>
      <p><strong>Where:</strong> {ev.locator || "not recorded"}<br />
        <strong>Document:</strong> {source?.title ?? ev.document_id}<br />
        {url ? <a href={url} target="_blank" rel="noreferrer">Open the original document (it may show the final decision)</a> : <span>{ev.source_path || "No source link"}</span>}<br />
        {ev.verification && <small>How it was checked: {ev.verification}</small>}</p>
      {ev.bbox && (doc.evidence_with_image?.includes(ev.id)
        ? <img src={`/api/cases/${doc.case_id}/evidence/${ev.id}/image`} alt={`Page ${ev.page} with the cited region highlighted; the rest is hidden`} />
        : <figure style={{ margin: 0 }}>
            <svg viewBox="0 0 100 141" width="150" role="img" aria-label={`Position of the passage on page ${ev.page}`} style={{ border: "1px solid #64748b" }}>
              <rect x={ev.bbox[0] * 100} y={ev.bbox[1] * 141} width={(ev.bbox[2] - ev.bbox[0]) * 100} height={(ev.bbox[3] - ev.bbox[1]) * 141} fill="#fbbf24" stroke="#b45309" />
            </svg>
            <figcaption><small>Where the quote sits on page {ev.page}.</small></figcaption>
          </figure>)}
    </div>
  );
}

export default function CaseAudit({ caseId, decisionId, reviewerName, onPolicyChanged }: {
  caseId: string;
  decisionId?: string;
  reviewerName: string;
  onPolicyChanged: () => void;
}) {
  const [detail, setDetail] = useState<Case | null>(null);
  const [history, setHistory] = useState<History | null>(null);
  const [trace, setTrace] = useState<Trace | null>(null);
  const [graph, setGraph] = useState<Graph | null>(null);
  const [auditResult, setAudit] = useState<Audit | null>(null);
  const [picked, setPicked] = useState<string>();
  const [types, setTypes] = useState<string[]>([]);
  const [reviewer, setReviewer] = useState("");
  const [note, setNote] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [compareError, setCompareError] = useState("");
  const [busy, setBusy] = useState(false);

  const guard = useCallback(async (work: () => Promise<void>, showError = setError) => {
    setBusy(true); setError(""); setMessage("");
    try { await work(); } catch (e) { showError((e as Error).message); } finally { setBusy(false); }
  }, []);

  useEffect(() => {
    if (!caseId) return;
    let active = true;
    setDetail(null); setTrace(null); setGraph(null); setAudit(null); setPicked(undefined); setHistory(null); setCompareError("");
    guard(async () => {
      const [current, past] = await Promise.all([api<Case>(`/cases/${caseId}`), api<History>(`/cases/${caseId}/history`)]);
      if (!active) return;
      setDetail(current);
      setHistory(past);
      const selected = decisionId ? past.decisions.find((d) => d.id === decisionId) : past.decisions.at(-1);
      if (selected) {
        const evidenceGraph = await api<Graph>(`/decisions/${selected.id}/graph`);
        if (!active) return;
        setTrace(selected);
        setGraph(evidenceGraph);
      }
    });
    return () => { active = false; };
  }, [caseId, decisionId, guard]);

  const open = async (saved: Trace) => {
    setTrace(saved); setAudit(null); setTypes([]); setPicked(undefined); setCompareError("");
    setGraph(await api<Graph>(`/decisions/${saved.id}/graph`));
    setHistory(await api<History>(`/cases/${saved.case_id}/history`));
  };
  const refreshOutcome = async () => {
    setHistory(await api<History>(`/cases/${caseId}/history`));
  };
  const runAudit = () => guard(async () => {
    if (!trace) return;
    setCompareError("");
    try {
      const result = await api<Audit>(`/decisions/${trace.id}/audit`, undefined, "POST");
      setAudit(result);
      setTypes(result.suggested_attributions.map((s) => s.type));
    } finally {
      await refreshOutcome();
    }
  }, setCompareError);
  const outcomeWithdrawn = async () => {
    setAudit(null);
    setTypes([]);
    setCompareError("");
    await refreshOutcome();
  };
  const send = (action: "confirm" | "correct") => guard(async () => {
    const saved = await api<Feedback & { created: boolean }>(`/decisions/${trace!.id}/feedback`, { action, reviewer, note, attribution_types: types });
    setHistory(await api<History>(`/cases/${caseId}/history`));
    setMessage(saved.created ? "Feedback saved. It can affect similar cases from now on; this suggestion stays as it is." : "You already saved this. It was not counted twice.");
  });

  const shown: Case | null = detail && trace ? { ...trace.case_snapshot, evidence_with_image: detail.evidence_with_image } : detail;
  const evidence = shown?.evidence.find((e) => e.id === picked);
  const suggested = auditResult?.suggested_attributions.map((s) => s.type) ?? [];
  const canConfirm = types.length > 0 && types.every((t) => suggested.includes(t));
  const feedbackHere = history?.feedback.filter((f) => f.decision_id === trace?.id) ?? [];
  const prediction = history?.local_predictions?.filter((item) => item.decision_id === trace?.id).at(-1);

  return (
    <div className="case-audit">
      {error && <p className="error" role="alert" style={{ position: "sticky", top: 8, zIndex: 5 }}>{error}</p>}

      {!shown && !error && <div className="skeleton" role="status" aria-label="Loading the case"><i /><i /><i /></div>}

      {trace && <div className="box">
        <h3>Compare the rule result with a local AI prediction</h3>
        {prediction ? <>
          <div className="cols">
            <p><strong>Rule recommendation</strong><br />{name(prediction.rule_recommendation)}</p>
            <p><strong>Local AI prediction</strong><br />{name(prediction.suggestion)}</p>
          </div>
          <p>{prediction.reasoning}</p>
          {prediction.evidence_ids.length > 0 && <p>Evidence cited <strong>{prediction.evidence_ids.join(", ")}</strong></p>}
          {prediction.disagrees && <p className="warn">The two recommendations differ. A reviewer should check the evidence.</p>}
          {prediction.outcome_comparison && <p>Compared with the actual outcome <strong>{name(prediction.outcome_comparison.status)}</strong>
            {prediction.outcome_comparison.actual_label && ` · ${name(prediction.outcome_comparison.actual_label)}`}</p>}
        </> : <button type="button" disabled={busy} onClick={() => guard(async () => {
          await api<Prediction>(`/decisions/${trace.id}/prediction`, undefined, "POST");
          await refreshOutcome();
        })}>Run local AI prediction</button>}
      </div>}

      <div id="outcome-feedback">
        {!trace && <p>Save the decision above to enter or compare the actual outcome.</p>}
        {trace && history && <>
          {history.actual_outcome_available && !auditResult && <p>
            <button type="button" className="primary" disabled={busy} onClick={runAudit}>Compare with real decision</button>
          </p>}
          <Outcome caseId={caseId} reviewerName={reviewerName}
            showEntry={!history.actual_outcome_available} showWithdraw={!!history.actual_outcome_recorded}
            onSaved={runAudit} onWithdrawn={outcomeWithdrawn} />
        </>}
        {compareError && <p className="error" role="alert">{compareError}</p>}
      </div>

      {auditResult && <section aria-live="polite">
        <h2>Compared with the real decision: {name(auditResult.status)}</h2>
        <p>{plain(auditResult.explanation).replaceAll("The engine", "The app").replace("carry the same label", "give the same answer").replace("maps to", "was, in the app's terms:").replace("; counted separately from matches and mismatches", "")}</p>
        <div className="cols">
          <div className="box"><h3>What the app suggested</h3><p className="big">{name(auditResult.predicted.label)}</p>{auditResult.predicted.provisional && <small>Provisional, not proven</small>}</div>
          <div className="box"><h3>What was actually decided</h3><p className="big">{name(auditResult.published.label)}</p><p>{auditResult.published.disposition}</p><small>{auditResult.published.source}</small></div>
        </div>
        <h3>Was it actually paid or delivered?</h3>
        <p>{auditResult.implementation_outcome ? Object.entries(auditResult.implementation_outcome).map(([k, v]) => `${name(k)}: ${v === null ? "unknown" : plain(String(v))}`).join("; ") : "Unknown"}</p>
        {auditResult.status === "mismatch" && <>
          <h3>Error attribution</h3>
          <ul>{auditResult.suggested_attributions.map((s) => <li key={s.type}><strong>{name(s.type)}</strong>: {plain(s.explanation)} <small>Similar cases share: {s.comparable_features.map(plain).join(", ") || "nothing"}</small></li>)}</ul>
          <fieldset><legend>Your view as reviewer</legend>
            {TYPES.map((t) => <label key={t} style={{ display: "block" }}>
              <input type="checkbox" checked={types.includes(t)} onChange={(e) => setTypes(e.target.checked ? [...types, t] : types.filter((x) => x !== t))} /> {name(t)}{suggested.includes(t) && " (suggested)"}
            </label>)}
            <div className="row">
              <input aria-label="Reviewer name" placeholder="Reviewer name" value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
              <input aria-label="Note" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
              <button className="primary" disabled={busy || !reviewer.trim() || !canConfirm} onClick={() => send("confirm")}>Yes, I agree</button>
              <button disabled={busy || !reviewer.trim() || !types.length} onClick={() => send("correct")}>Save my own reason</button>
            </div>
          </fieldset>
        </>}
        {message && <p className="warn" role="status">{message}</p>}
        {feedbackHere.length > 0 && <><h3>Past feedback</h3><ul>{feedbackHere.map((f) => <li key={f.id}>{f.reviewer} {f.action === "confirm" ? "agreed" : "gave another reason"}: {f.attribution_types.map(name).join(", ")}{f.supersedes && " (replaces earlier feedback)"}</li>)}</ul></>}
      </section>}



      {busy && <p role="status" className="working">Loading decision records…</p>}

      {trace && <details>
        <summary>Saved decision and confidence details</summary>
        <p><strong>{name(trace.answer?.label ?? trace.recommendation)}</strong>{trace.answer && !trace.answer.firm && " (needs further review)"}</p>
        {trace.answer && !trace.answer.firm && <div className="warn">
          <p><strong>Decided because:</strong> {trace.answer.basis}{trace.answer.evidence_ids.length > 0 && ` (see ${trace.answer.evidence_ids.join(", ")})`}</p>
          {trace.answer.assumes.length > 0 && <ul>{trace.answer.assumes.map((a) => <li key={a}>{plain(a)}</li>)}</ul>}
        </div>}
        <p><strong>{trace.answer && !trace.answer.firm ? "Proof check:" : "Why:"}</strong> {why(trace.rule_id, trace.reason, trace.next_step)[0]}</p>
        {(trace.answer?.firm ?? true) && <p><strong>What to do next:</strong> {why(trace.rule_id, trace.reason, trace.next_step)[1]}</p>}
        <div className="cols">
          <div className="box"><h3>How strong is the evidence? {name(trace.confidence)}</h3>
            <div className="meter" data-level={trace.confidence} aria-hidden="true"><i /><i /><i /></div><ul>{trace.confidence_reasons.map((r) => <li key={r}>{reason(r)}</li>)}</ul>
            <small>This is not the chance that the suggestion is right.</small>
            {trace.measured && <p><strong>Measured score: </strong>{trace.measured.score === null ? "not measured yet. No unused case answered this way has a real result to compare."
              : `${Math.round(trace.measured.score * 100)}% (right ${trace.measured.right} of ${trace.measured.total}; likely between ${Math.round(trace.measured.low! * 100)}% and ${Math.round(trace.measured.high! * 100)}%)`}</p>}
            {trace.measured?.unused && <p className="warn">On unused test orders, this kind of answer was right <strong>{trace.measured.unused.right} of {trace.measured.unused.total}</strong> times.{trace.measured.unused.right * 2 < trace.measured.unused.total && " Do not rely on it."}</p>}
            {trace.track_record && <p><small>Track record of this rule on other cases: {trace.track_record.matched.length} matched the real outcome, {trace.track_record.missed.length} missed.</small></p>}</div>
        </div>
        <p><a href={`/api/decisions/${trace.id}/trace`} download>Download the full record</a> <small>(technical file, rule {trace.rule_id})</small></p>
      </details>}

      {trace && <details><summary>Conflicts and gaps in the saved decision</summary><Blockers conflicts={trace.conflicts} missing={trace.missing_information} rules={trace.policy_issues ?? []}
        evidence={trace.case_snapshot.evidence} documents={trace.case_snapshot.documents} checked={trace.case_snapshot.claims_reviewed} /></details>}

      <section id="evidence-graph">
        <h2>Evidence graph</h2>
        {graph ? <>
        {trace && <p><strong>Suggestion:</strong> {graphLabel("recommendation", `${trace.answer?.label ?? trace.recommendation} ${trace.answer && !trace.answer.firm ? "(provisional)" : ""}`.trim())}{trace.answer && !trace.answer.firm && " (a reviewer still needs to check it)"}</p>}
        <p>Select a statement to see the exact words and where they came from.</p>
        <div className="graph">
          <EvidenceGraph key={graph.nodes.map((n) => n.id + n.label).join()} graph={graph} picked={picked} onPick={setPicked} />
        </div>
        </> : <p>Save a decision trace to see how the documents, evidence, and policy connect.</p>}
      </section>


      {trace && shown && <section>
        <h2>Evidence in this decision</h2>
        <div className="cols">
          <ul className="evidence" aria-label="Decision evidence">
            {shown.evidence.map((e) => <li key={e.id}>
              <button aria-pressed={picked === e.id} onClick={() => setPicked(e.id)}>
                <strong>{e.id}</strong> · {name(e.party)}{e.claim && ` · ${name(e.claim.topic)}: ${name(e.claim.value)}`} <small>({name(e.kind)})</small>
              </button>
            </li>)}
          </ul>
          <div>
            <Source doc={shown} ev={evidence} />
          </div>
        </div>
      </section>}

      <details>
        <summary>Earlier decisions</summary>
        {!history?.decisions.length && <p>None yet.</p>}
        <ul>{history?.decisions.slice().reverse().map((d) => <li key={d.id}>
          <button onClick={() => guard(() => open(d))} aria-current={trace?.id === d.id}>{new Date(d.created_at).toLocaleString()} · {name(d.answer?.label ?? d.recommendation)}{d.answer && !d.answer.firm ? " (provisional)" : ""} · evidence: {name(d.confidence).toLowerCase()}{d.feedback_applied.length ? " · uses reviewer feedback" : ""}</button>{" "}
          <a href={`/api/decisions/${d.id}/trace`} download>record</a>
        </li>)}</ul>
      </details>

      <details id="add"><summary>Manage policies</summary>
      <RulesForm refresh={0} onChange={onPolicyChanged} />

        <Seal />
      </details>
    </div>
  );
}
