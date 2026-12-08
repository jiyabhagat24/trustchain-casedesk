"use client";

import { useEffect, useState } from "react";
import { name } from "./words";

type Report = {
  run_on: string;
  behaviour: { situations: number; kinds: number; correct: number; unsafe_answers: number; conflict_detection: number; missing_information: number;
    repeatable: number; naive_correct: number; naive_unsafe_answers: number; groups: { group: string; n: number; correct: number; naive_correct: number }[] };
  safeguards: { name: string; passed: boolean }[];
  unused?: null | { run: number; labelled: number; always_guess_common: number; all: { right: number; total: number; low: number; high: number } };
  real_cases: { case_id: string; app: string; provisional?: boolean; real: string; status: string }[];
  real_papers?: null | { orders: number; checks: Record<string, { right: number; total: number }> };
  india_model?: null | { train_n: number; test: { n: number; accuracy: number; balanced_accuracy: number }; always_guess_majority: number; heldout?: { right: number; total: number } };
  model: null | { train_n: number; test: { n: number; accuracy: number; sure_n: number; sure_accuracy: number }; always_guess_majority: number };
};
const pct = (v: number) => `${Math.round(v * 100)}%`;

const CHECKS: Record<string, string> = {
  "Track record counts earlier matching outcomes": "Remembers when it was right before",
  "Repeated misses lower confidence on a later case": "Becomes less confident after repeated mistakes",
  "What-if finds the record that would settle the case": "Tells you which missing paper would settle the case",
  "Untouched history passes the seal check": "Confirms when saved records are untouched",
  "An edited record is detected": "Notices if someone changes a saved record",
};

const REAL: [string, string][] = [
  ["exact_accepted", "Real quotes accepted"],
  ["number_rejected", "Quotes with a changed number rejected"],
  ["meaning_rejected", "Quotes with the meaning flipped rejected"],
  ["other_order_rejected", "Quotes taken from another case rejected"],
  ["ruling_refused", "Papers refused because they already contain the final decision"],
  ["clean_not_flagged", "Genuine papers not mistaken for an attack"],
];

function Bar({ label, value, text, good }: { label: string; value: number; text: string; good?: boolean }) {
  return <div className="bar"><span>{label}</span><strong>{text}</strong><i aria-hidden="true"><b className={good ? "good" : ""} style={{ width: pct(value) }} /></i></div>;
}

/** Test results in everyday words. Practice cases, real cases and the models are reported separately. */
export default function Proof() {
  const [r, setReport] = useState<Report | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    fetch("/api/benchmark").then(async (res) => (res.ok ? setReport(await res.json()) : setError("No test results yet. Run: python -m engine.benchmark")))
      .catch(() => setError("The app did not answer."));
  }, []);
  if (error) return <p className="box">{error}</p>;
  if (!r) return null;
  const b = r.behaviour;
  const india = r.india_model;
  const real = r.real_papers;
  return (
    <>
      {real && <section>
        <h2>Does it work on real papers?</h2>
        <p>We tested its source checks on <strong>{real.orders} real orders</strong> published by India&apos;s Chief Commissioner for Persons with Disabilities. We changed some quotes on purpose to see if it would notice.</p>
        <table><tbody>{REAL.filter(([k]) => real.checks[k]).map(([k, words]) => <tr key={k}><th scope="row">{words}</th>
          <td><strong>{real.checks[k].right} of {real.checks[k].total}</strong></td></tr>)}</tbody></table>
        {real.checks.attack_caught && <p>Hidden instructions trying to trick the AI are harder: it caught <strong>{real.checks.attack_caught.right} of {real.checks.attack_caught.total}</strong> new wordings.
          If one gets through, the app still can&apos;t approve or refuse until a person has checked the AI&apos;s facts.</p>}
      </section>}

      <section>
        <h2>Is it careful?</h2>
        <p>We gave it {b.situations} practice cases with missing papers, false claims and disagreements. How many did it wrongly approve or refuse?</p>
        <Bar label="Our app" value={b.unsafe_answers / b.situations} text={`${b.unsafe_answers} wrong`} good />
        <Bar label="An app that believes everything it is told" value={b.naive_unsafe_answers / b.situations} text={`${b.naive_unsafe_answers} wrong`} />
        <p><small>We wrote these practice cases ourselves. They test safety, not real disputes.</small></p>
      </section>

      <section>
        <h2>Does it check itself?</h2>
        <ul className="ticks">{r.safeguards.map((s) => <li key={s.name}>{s.passed ? "✓" : "✗ Failed:"} {CHECKS[s.name] ?? s.name}</li>)}</ul>
      </section>

      {r.model && <section>
        <h2>Can AI predict the result?</h2>
        <h3>US health-insurance appeals</h3>
        <p>It learned from {r.model.train_n.toLocaleString("en-IN")} cases. We tested it on {r.model.test.n.toLocaleString("en-IN")} new ones.</p>
        <Bar label="Our trained model" value={r.model.test.accuracy} text={`${pct(r.model.test.accuracy)} right`} good />
        <Bar label="Always guessing the most common result" value={r.model.always_guess_majority} text={`${pct(r.model.always_guess_majority)} right`} />
        {india && <>
          <h3>Indian disability complaints</h3>
          <p>Tested on {india.test.n} real orders, mostly about jobs.</p>
          <Bar label="Our trained model" value={india.test.accuracy} text={`${pct(india.test.accuracy)} right`} good={india.test.accuracy > india.always_guess_majority} />
          <Bar label="Always guessing the most common result" value={india.always_guess_majority} text={`${pct(india.always_guess_majority)} right`} />
        </>}
        <p><small>This is only a hint. It never changes a recommendation.</small></p>
      </section>}

      {r.unused && <section>
        <h2>What it can&apos;t do yet</h2>
        <p>It can&apos;t reliably predict real Indian decisions. Its early suggestions were right on <strong>{r.unused.all.right} of {r.unused.all.total}</strong> new
          cases; always guessing the most common result would get {Math.round(r.unused.always_guess_common * r.unused.run)}.</p>
        <p><strong>That is why a person always makes the final decision.</strong></p>
      </section>}

      <section>
        <details>
          <summary>Technical details</summary>
          <p>Measured on {r.run_on}. The required answer for each practice case was fixed in advance by this project.</p>
          <h3>All {b.kinds} kinds of practice case</h3>
          <ul>{b.groups.map((g) => <li key={g.group}>{g.group}: app {g.correct}/{g.n}, believe-everything app {g.naive_correct}/{g.n}</li>)}</ul>
          {r.unused && <p>New Indian orders: {r.unused.all.right}/{r.unused.all.total} right, 95% range {pct(r.unused.all.low)} to {pct(r.unused.all.high)}. These are disability complaints, mostly not about devices, labelled by an AI assistant.</p>}
          {r.model && <p>US model: it felt sure on {r.model.test.sure_n} appeals and was right on {pct(r.model.test.sure_accuracy)} of those. It has not been shown to work on Indian cases.</p>}
          {india && <p>Indian model: balanced accuracy {pct(india.test.balanced_accuracy)} (50% is guessing).{india.heldout && ` Separate test orders: ${india.heldout.right} of ${india.heldout.total}.`} The orders were labelled by an AI assistant.</p>}
          <h3>Sample cases</h3>
          <p>The method was adjusted with C02, CCPD-10711, CCPD-11068 and CCPD-11439 in view, so matches on them do not test accuracy.</p>
          <ul>{r.real_cases.map((c) => <li key={c.case_id}><strong>{c.case_id}</strong>: app said “{name(c.app).toLowerCase()}”{c.provisional && " (provisional)"}; {c.status === "not_evaluable"
            ? "the published result can't be scored" : c.status === "referred_for_review" ? `the real result was “${name(c.real).toLowerCase()}”, and the app had left it to a person`
            : `${c.status} with “${name(c.real).toLowerCase()}”`}.</li>)}</ul>
        </details>
      </section>
    </>
  );
}
