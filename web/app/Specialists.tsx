"use client";

import { useState } from "react";
import Confirm from "./Confirm";
import { name, plain } from "./words";

type Fact = { item: string; label: string; value: string; evidence_id: string; where: string; quote: string; said_by: string; exact_quote: boolean };
type Helper = { name: string; subtype: string; facts: Fact[]; missing: string[]; needs_reviewer: string[]; next_action: string };

const HELPERS = [["reimbursement", "Reimbursement (money back)"], ["repair_replacement", "Repair or replacement"]];

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch("/api" + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => null);
  if (!res.ok || !data) throw new Error(typeof data?.detail === "string" ? data.detail : `The app did not answer (${res.status}).`);
  return data as T;
}

/** The person says what they need; the app suggests a helper and the person can change it. */
export default function Specialists({ caseId }: { caseId: string }) {
  const [text, setText] = useState("");
  const [types, setTypes] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const [result, setResult] = useState<{ helpers: Helper[]; checklist: string[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const work = async (job: () => Promise<void>) => {
    setBusy(true); setNote("");
    try { await job(); } catch (e) { setNote((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <section>
      <h2>Ask a specialist helper</h2>
      <p>Say what you need in your own words. The app suggests a helper, and you can change it.</p>
      <p><textarea aria-label="What do you need?" rows={3} maxLength={2000} style={{ width: "100%" }} value={text}
        placeholder="I bought a replacement wheelchair early and want my money back" onChange={(e) => setText(e.target.value)} /></p>
      <p><button type="button" disabled={busy || text.trim().length < 5} onClick={() => work(async () => {
        const found = await post<{ types: string[] }>("/suggest-helper", { text });
        setTypes(found.types); setResult(null);
        setNote(found.types.length ? "Ticked below. Change it if that is wrong." : "Couldn't tell. Tick the helper yourself.");
      })}>Suggest a helper</button></p>
      <p>{HELPERS.map(([key, label]) => <label key={key} style={{ marginRight: 16 }}><input type="checkbox" checked={types.includes(key)}
        onChange={(e) => { setTypes(e.target.checked ? [...types, key] : types.filter((t) => t !== key)); setResult(null); }} /> {label}</label>)}</p>
      <Confirm label={`Check case ${caseId} with the helper`} question="This sends the case text to an online AI service. Continue?"
        disabled={busy || !types.length} onYes={() => work(async () => setResult(await post(`/cases/${caseId}/specialists`, { types })))} />
      {busy && <span role="status" className="working"> Working…</span>}
      {note && <p role="status">{note}</p>}
      {result && <div aria-live="polite">
        {result.helpers.map((h) => <div className="box" key={h.name} style={{ marginTop: 8 }}>
          <h3>{h.name}: {name(h.subtype)}</h3>
          {!h.facts.length && <p>The case shows none of the checklist items.</p>}
          <ul>{h.facts.map((f) => <li key={f.item + f.evidence_id}><strong>{f.label}:</strong> {f.value}{" "}
            <small>({f.evidence_id}, {f.where}, said by {name(f.said_by).toLowerCase()}{!f.exact_quote && ", not an exact checked quote"})</small>
            <details><summary>See the words</summary><blockquote>{f.quote}</blockquote></details></li>)}</ul>
          {h.needs_reviewer.length > 0 && <p className="warn">Send to a reviewer: {h.needs_reviewer.map(plain).join("; ")}.</p>}
        </div>)}
        <h3>One combined list of what is still needed</h3>
        {result.checklist.length ? <ul>{result.checklist.map((m) => <li key={m}>{m}</li>)}</ul> : <p>Nothing on the checklists is missing.</p>}
        <p><small>A helper gathers facts. It does not decide, and nothing here is saved or changes the app&apos;s decision.</small></p>
      </div>}
    </section>
  );
}
