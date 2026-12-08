"use client";

import { FormEvent, useState } from "react";

type Report = { test: { n: number; accuracy: number; sure_n: number; sure_accuracy: number }; always_guess_majority: number };
type Signal = { leaning: "relief" | "refusal_stands" | "unclear"; relief_chance: number; report: Report };

const SAYS = {
  relief: "Leans towards the refusal being overturned",
  refusal_stands: "Leans towards the refusal being upheld",
  unclear: "The model is not sure",
};
const pct = (v: number) => `${Math.round(v * 100)}%`;

export default function AppealSignal({ about }: { about: string }) {
  const [signal, setSignal] = useState<Signal | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const background = new FormData(event.currentTarget).get("background");
    setBusy(true); setError(""); setSignal(null);
    try {
      const res = await fetch("/api/appeal-signal", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ background }) });
      const body = await res.json().catch(() => null);
      if (!res.ok || !body) throw new Error(typeof body?.detail === "string" ? body.detail : `Type at least 40 characters, and check the app is running (${res.status}).`);
      setSignal(body);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <h2>Ask the trained model</h2>
      <p>It learned from thousands of real US health-insurance appeals. It is a hint only: it does not know Indian rules and never changes a case recommendation.</p>
      <form onSubmit={submit}>
        <label>Describe a case in English: the patient, what was asked for and why it was refused. Leave out names and the final result.<br />
          <textarea name="background" defaultValue={about} required minLength={40} maxLength={4000} rows={5} style={{ width: "100%" }} placeholder="A child with severe developmental delay needs a supportive wheelchair. The insurer refused it as not medically necessary." />
        </label>
        <p><button className="primary" disabled={busy}>{busy ? "Thinking…" : "Ask the model"}</button></p>
      </form>
      {signal && <div className="box" role="status">
        <p><strong>{SAYS[signal.leaning]}.</strong> Model&apos;s estimate that it would be overturned: {pct(signal.relief_chance)}.</p>
        <p>How far to trust it: on {signal.report.test.n} US appeals it had not seen, it was right {pct(signal.report.test.accuracy)} of the time (always guessing the commoner answer: {pct(signal.report.always_guess_majority)}). It felt sure on {signal.report.test.sure_n} of them and was right {pct(signal.report.test.sure_accuracy)} of those.</p>
      </div>}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}
