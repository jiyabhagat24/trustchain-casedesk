"use client";

import { useEffect, useState } from "react";
import { name } from "./words";

type Claim = { type: string; topic: string; value: string };
type Fact = { evidence_id: string; party: string; claim: Claim | null };
type Case = { case_id: string; evidence: { id: string; kind: string; party: string; text: string; locator?: string; claim?: Claim }[];
  policy_refs: { id: string; title: string }[]; reviewed_by?: string; claims_reviewed: boolean; compared_before: boolean };
type Rule = { id: string; title: string; conditions: { topic: string; required_value: string }[] };

const TYPES = ["condition", "fact", "restriction_cited", "exception_ground", "exception_route", "exception_authorized"];
const TYPE_WORDS: Record<string, string> = { condition: "Shows whether a rule condition is met", fact: "A fact",
  restriction_cited: "A reason to refuse", exception_ground: "A reason for an exception", exception_route: "A way to get an exception",
  exception_authorized: "An exception was already approved" };

/** A person compares each key point with its quote. The quote itself cannot be changed. */
export default function Facts({ doc, onSaved }: { doc: Case; onSaved: () => void }) {
  const start = () => doc.evidence.map((e) => ({ evidence_id: e.id, party: e.party, claim: e.claim ?? null }));
  const [facts, setFacts] = useState<Fact[]>(start);
  const [rules, setRules] = useState<Rule[]>([]);
  const [links, setLinks] = useState<Record<string, string>>({});
  const [reviewer, setReviewer] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [message, setMessage] = useState("");
  const [open, setOpen] = useState(false);

  useEffect(() => { setFacts(start()); setLinks({}); setConfirmed(false); setMessage(""); }, [doc]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (open) fetch("/api/policies").then((r) => (r.ok ? r.json() : null)).then((r) => r && setRules(r.policies)).catch(() => {});
  }, [open, doc]);

  const cited = doc.policy_refs.map((r) => rules.find((x) => x.id === (links[r.id] || r.id))).filter(Boolean) as Rule[];
  const conditions = cited.flatMap((r) => r.conditions);
  const change = (id: string, patch: Partial<Fact>) => setFacts((old) => old.map((f) => (f.evidence_id === id ? { ...f, ...patch } : f)));

  async function save() {
    setMessage("");
    if (facts.some((f) => f.claim && (!f.claim.topic.trim() || !f.claim.value.trim()))) {
      setMessage("Fill in both the topic and the answer, or choose “Not a key point”.");
      return;
    }
    const res = await fetch(`/api/cases/${doc.case_id}/review`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reviewer, confirmed, facts, rule_links: Object.fromEntries(Object.entries(links).filter(([, v]) => v)) }) }).catch(() => null);
    const body = await res?.json().catch(() => null);
    if (!res?.ok) setMessage(typeof body?.detail === "string" ? body.detail : "Not saved. Is the app running?");
    else onSaved();
  }

  return (
    <section>
      <details id="facts" onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary><strong>Check the facts</strong> {doc.reviewed_by ? `(last checked by ${doc.reviewed_by})` : doc.claims_reviewed ? "" : "(not checked yet)"}</summary>
        <p>Compare each key point with its quote and correct what is wrong. Only an exact, checked quote from an <strong>official record</strong> can prove a rule condition. What a person claims stays a claim.</p>
        {doc.compared_before && <p className="warn">You have already seen the real decision for this case. Changes saved now will be marked as made afterwards.</p>}
        {doc.policy_refs.filter((r) => !rules.some((x) => x.id === r.id)).map((r) => <p key={r.id}>
          <label>This case mentions <strong>{r.title}</strong>, which isn't saved under that name. Is it one of your rules?<br />
            <select value={links[r.id] ?? ""} onChange={(e) => setLinks({ ...links, [r.id]: e.target.value })}>
              <option value="">No / not sure</option>
              {rules.map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}
            </select></label></p>)}
        {!conditions.length && <p className="warn">The saved rules this case mentions have no conditions yet. Add them under “Add a rule” → Rules saved.</p>}
        {doc.evidence.map((e) => {
          const f = facts.find((x) => x.evidence_id === e.id);
          if (!f) return null;
          const claim = f.claim;
          return <div className="box" id={`fact-${e.id}`} key={e.id} style={{ marginBottom: 8 }}>
            <strong>{e.id}</strong> <span className="tag">{name(e.kind)}</span> <small>{e.locator}</small>
            <blockquote>{e.text}</blockquote>
            <div className="row">
              <label>Said by <select value={f.party} onChange={(x) => change(e.id, { party: x.target.value })}>
                {["applicant", "respondent", "record"].map((p) => <option key={p} value={p}>{name(p)}</option>)}</select></label>
              <label>Kind <select value={claim?.type ?? ""} onChange={(x) => change(e.id, { claim: x.target.value ? { type: x.target.value, topic: claim?.topic ?? "", value: claim?.value ?? "" } : null })}>
                <option value="">Not a key point</option>
                {TYPES.map((t) => <option key={t} value={t}>{TYPE_WORDS[t]}</option>)}</select></label>
              {conditions.length > 0 && <label>Answers a rule condition? <select value="" onChange={(x) => {
                if (!x.target.value) return;
                const [i, met] = x.target.value.split(":");
                const c = conditions[Number(i)];
                change(e.id, { claim: { type: "condition", topic: c.topic, value: met === "1" ? c.required_value : "not_" + c.required_value } });
              }}>
                <option value="">Choose…</option>
                {conditions.flatMap((c, i) => [
                  <option key={i + "y"} value={i + ":1"}>{name(c.topic)}: yes, {name(c.required_value)}</option>,
                  <option key={i + "n"} value={i + ":0"}>{name(c.topic)}: no, not {name(c.required_value)}</option>])}
              </select></label>}
            </div>
            {claim && <div className="row">
              <label>Topic <input value={claim.topic} onChange={(x) => change(e.id, { claim: { ...claim, topic: x.target.value } })} /></label>
              <label>Answer <input value={claim.value} onChange={(x) => change(e.id, { claim: { ...claim, value: x.target.value } })} /></label>
            </div>}
          </div>;
        })}
        <p><label><input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} /> I compared every key point with its quote</label></p>
        <div className="row">
          <input aria-label="Your name" placeholder="Your name" value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
          <button className="primary" type="button" disabled={!confirmed || !reviewer.trim()} onClick={save}>Save checked facts</button>
        </div>
        {message && <p className="error" role="alert">{message}</p>}
      </details>
    </section>
  );
}
