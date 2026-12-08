"use client";

import { FormEvent, useEffect, useState } from "react";
import { name, plain } from "./words";

async function call(path: string, body?: unknown) {
  const res = await fetch("/api" + path, body ? { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : undefined);
  const data = await res.json().catch(() => null);
  if (!res.ok || !data) throw new Error(typeof data?.detail === "string" ? data.detail : `That did not work (${res.status}). Is the app running, and is every box filled in?`);
  return data;
}

type Change = { if: string; recommendation: string; confidence: string; changes_answer: boolean };

/** What record would change the answer? Re-runs the same rules; saves nothing. */
export function WhatIf({ decisionId }: { decisionId: string }) {
  const [changes, setChanges] = useState<Change[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { setChanges(null); setError(""); }, [decisionId]);

  async function ask() {
    setBusy(true); setError("");
    try { setChanges((await call(`/decisions/${decisionId}/whatif`)).changes); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <section aria-live="polite">
      <h2>What would change this answer?</h2>
      <p>The app tries “what if this record existed?” with the same rules. It does not claim the record exists.</p>
      <button onClick={ask} disabled={busy}>{busy ? "Trying…" : "Show me"}</button>
      {changes && !changes.length && <p className="box">Nothing tried changes the answer or the evidence strength.</p>}
      {changes && changes.length > 0 && <ul>{changes.slice(0, 8).map((c) => <li key={c.if}>
        <strong>If:</strong> {plain(c.if)} → {c.changes_answer ? <strong>{name(c.recommendation)}</strong> : "same answer"} <small>(evidence: {name(c.confidence).toLowerCase()})</small></li>)}</ul>}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}

/** A reviewer types what really happened, so the app can compare and learn. */
export function Outcome({ caseId, reviewerName, showEntry, showWithdraw, onSaved, onWithdrawn }: {
  caseId: string;
  reviewerName: string;
  showEntry: boolean;
  showWithdraw: boolean;
  onSaved: () => Promise<void>;
  onWithdrawn: () => Promise<void>;
}) {
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = Object.fromEntries(new FormData(form));
    setError(""); setMessage("");
    try {
      await call(`/cases/${caseId}/outcome`, { ...data, confirmed: data.confirmed === "on" });
      form.reset(); setMessage("Saved. The app has compared it with its suggestion.");
      onSaved();
    } catch (e) { setError((e as Error).message); }
  }

  async function withdraw(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setError(""); setMessage("");
    try {
      await call(`/cases/${caseId}/outcome/withdraw`, Object.fromEntries(new FormData(form)));
      form.reset(); setMessage("Withdrawn. The app no longer learns from it.");
    } catch (e) { setError((e as Error).message); }
  }

  return (
    <section>
      <details key={caseId}>
        <summary><strong>Enter what really happened</strong> (for a case without a checked result)</summary>
        <form onSubmit={save}>
          <div className="cols">
            <label>The real decision<br />
              <select name="label" required defaultValue="">
                <option value="" disabled>Choose…</option>
                {["APPROVE", "DENY", "CONSIDER_EXCEPTION"].map((v) => <option key={v} value={v}>{name(v)}</option>)}
              </select></label>
            <label>Was it paid or delivered?<br />
              <select name="paid_or_delivered" defaultValue="unknown"><option value="unknown">Don&apos;t know</option><option value="yes">Yes</option><option value="no">No</option></select></label>
            <label>Your name<br /><input name="reviewer" required maxLength={100} /></label>
            <label>Where is it written? (document, page, paragraph)<br /><input name="source" required minLength={10} maxLength={1000} /></label>
          </div>
          <label>What was decided, in a sentence<br /><textarea name="what_happened" required minLength={10} maxLength={2000} rows={2} style={{ width: "100%" }} /></label>
          <p><label><input name="confirmed" type="checkbox" required /> I read this in the real document</label></p>
          <button className="primary">Save the real outcome</button>
        </form>
      </details>
      <details key={"w" + caseId}>
        <summary>Typed a wrong outcome? Withdraw it</summary>
        <form onSubmit={withdraw}>
          <div className="cols">
            <label>Your name<br /><input name="reviewer" required maxLength={100} /></label>
            <label>Why was it wrong?<br /><input name="reason" required minLength={5} maxLength={1000} /></label>
          </div>
          <p><button>Withdraw the typed outcome</button> <small>The history keeps it, marked withdrawn, and the app stops learning from it.</small></p>
        </form>
      </details>
      {message && <p className="warn" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}

type Story = { title: string; steps: { title: string; answer: string; confidence: string; note: string }[] };

/** The real learning code, run on made-up cases in a throwaway database. */
export function Practice() {
  const [stories, setStories] = useState<Story[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function run() {
    setBusy(true); setError("");
    try { setStories((await call("/learning-demo")).stories); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <section>
      <h2>Watch it learn</h2>
      <p className="warn">Practice with <strong>made-up cases</strong> in a throwaway space. Your real cases and history are not touched.</p>
      <button className="primary" onClick={run} disabled={busy}>{busy ? "Running…" : "Run the practice"}</button>
      {stories?.map((s) => <div className="box" key={s.title}>
        <h3>{s.title}</h3>
        <ol>{s.steps.map((x) => <li key={x.title}><strong>{x.title}:</strong> {name(x.answer)} <small>(evidence: {name(x.confidence).toLowerCase()})</small><br /><small>{x.note}</small></li>)}</ol>
      </div>)}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}

/** Every saved record is sealed to the one before it. */
export function Seal() {
  const [text, setText] = useState("");
  const [latest, setLatest] = useState("");
  const [receipt, setReceipt] = useState("");
  async function check() {
    try {
      const r = await call("/audit-chain" + (receipt.trim() ? "?receipt=" + encodeURIComponent(receipt.trim()) : ""));
      setLatest(r.latest);
      setText(r.intact ? `Intact: ${r.checked} sealed records, none changed or missing.${r.older_records ? ` ${r.older_records} older records are frozen too, from the first check.` : ""}` : `Problem: ${r.problem}`);
    } catch (e) { setText((e as Error).message); }
  }
  return (
    <section>
      <h2>Has the history been altered?</h2>
      <label>A seal code you noted earlier (optional)<br /><input value={receipt} maxLength={64} onChange={(e) => setReceipt(e.target.value)} style={{ width: "100%" }} /></label>
      <p><button onClick={check}>Check the audit trail</button></p>
      {text && <div className="box" role="status"><p>{text}</p>{latest && <p><small>Today&apos;s seal code (write it down or send it to someone): <code style={{ wordBreak: "break-all" }}>{latest}</code></small></p>}</div>}
    </section>
  );
}
