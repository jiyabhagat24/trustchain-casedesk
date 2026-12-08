"use client";

import { name, plain } from "./words";

type Point = { id: string; party: string; kind: string; text: string; locator?: string; document_id: string };
type Props = {
  conflicts: { topic: string; values: string[]; evidence_ids: string[] }[];
  missing: { key: string; description: string; blocking: boolean }[];
  rules: { policy_id: string; issue: string }[];
  evidence: Point[];
  documents: { id: string; title: string }[];
  checked: boolean;
};

export default function Blockers({ conflicts, missing, rules, evidence, documents, checked }: Props) {
  const doubtful = evidence.filter((e) => e.kind === "unverified_quote");
  const gaps = [...missing].sort((a, b) => Number(b.blocking) - Number(a.blocking));
  const count = conflicts.length + rules.length + gaps.length + doubtful.length + (checked ? 0 : 1);
  return (
    <section aria-labelledby="blocking">
      <h2 id="blocking">What is holding this case back {count > 0 && <small>({count})</small>}</h2>
      {!count && <p>Nothing the app can see.</p>}
      {!checked && <p>The facts still need to be checked against their quotes.</p>}

      {conflicts.map((c) => <div className="box" key={c.topic} style={{ marginBottom: 8 }}>
        <p><strong>Disagreement:</strong> {name(c.topic)}: {c.values.map(name).join(" vs ")}</p>
        <div className="cols">
          {c.evidence_ids.map((id) => {
            const e = evidence.find((x) => x.id === id);
            return e && <figure key={id} style={{ margin: 0 }}>
              <figcaption><strong>{id}</strong> · {name(e.party)} · {documents.find((d) => d.id === e.document_id)?.title ?? e.document_id}{e.locator && `, ${e.locator}`} <small>({name(e.kind)})</small></figcaption>
              <blockquote>{e.text}</blockquote>
            </figure>;
          })}
        </div>
        <p><small>If both are right as written, leave it open: a person has to settle it.</small></p>
      </div>)}

      <ul>
        {rules.map((r) => <li key={r.policy_id + r.issue}><strong>Rule {r.policy_id}:</strong> {name(r.issue)}</li>)}
        {doubtful.map((e) => <li key={e.id}><strong>{e.id}:</strong> this quote could not be found in the document.</li>)}
        {gaps.map((m, i) => <li key={m.key + i}><strong>{m.blocking ? "Needed before deciding" : "Missing"}:</strong> {plain(m.description)}</li>)}
      </ul>
    </section>
  );
}
