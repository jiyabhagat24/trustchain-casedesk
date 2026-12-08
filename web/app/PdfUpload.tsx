"use client";

import { FormEvent, useState } from "react";

type Job = { job_id: string; case_id: string; status: "running" | "done" | "failed"; step: string };

async function read(res: Response) {
  const body = await res.json().catch(() => null);
  if (!body) throw new Error(`The app did not answer (${res.status}). Is it running?`);
  if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail));
  return body as Job;
}

export default function PdfUpload({ ready, onDone }: { ready: boolean; onDone: (caseId: string) => void }) {
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState("");
  const [seconds, setSeconds] = useState(0);
  const running = job?.status === "running";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    data.delete("consent");
    setError(""); setSeconds(0);
    setJob({ job_id: "", case_id: String(data.get("case_id")), status: "running", step: "Uploading" });
    const started = Date.now();
    const timer = setInterval(() => setSeconds(Math.round((Date.now() - started) / 1000)), 1000);
    try {
      let current = await read(await fetch("/api/ingest-jobs", { method: "POST", body: data }));
      setJob(current);
      while (current.status === "running") {
        await new Promise((resolve) => setTimeout(resolve, 3000));
        current = await read(await fetch(`/api/ingest-jobs/${current.job_id}`));
        setJob(current);
      }
      if (current.status === "done") onDone(current.case_id);
    } catch (e) {
      setError((e as Error).message); setJob(null);
    } finally {
      clearInterval(timer);
    }
  }

  return (
    <section>
      <details>
        <summary><strong>Add a case from a PDF with hosted OpenAI</strong></summary>
        {!ready && <p className="warn">PDF upload is not set up yet.</p>}
        <form onSubmit={submit}>
          <div className="cols">
            <label>PDF file<br /><input name="file" type="file" accept="application/pdf" required /></label>
            <label>A short name for this case<br /><input name="case_id" required pattern="[A-Za-z0-9_\-]{1,64}" placeholder="PDF-TEST-01" title="Letters, numbers, - and _ only" /></label>
            <label>Case date<br /><input name="date" type="date" required /></label>
            <label>Kind of case<br />
              <select name="program_family" defaultValue="medical_reimbursement">
                <option value="medical_reimbursement">Medical reimbursement</option>
                <option value="adip_scheme">Government device scheme (ADIP)</option>
                <option value="procurement">Buying or supplying devices</option>
              </select>
            </label>
            <label>Pages to read (leave out the final decision)<br /><input name="pages" required pattern="\s*\d+(\s*,\s*\d+)*\s*" placeholder="1,2,3" title="Page numbers separated by commas" /></label>
            <label>If a page includes the final decision, type its first words<br /><input name="stop_before" placeholder="Exact first words of the decision" /></label>
          </div>
          <p><label><input name="consent" type="checkbox" required /> I left out the final decision and agree to send the selected text to OpenAI. This can incur API charges.</label></p>
          <button className="primary" disabled={!ready || running}>Read PDF</button>
        </form>
        {job && <p className={job.status === "failed" ? "error" : "box"} role="status">
          {job.status === "running" && `${job.step}… ${seconds}s. Keep this page open.`}
          {job.status === "done" && `Added ${job.case_id} and selected it below. Check its quotes, then press Get suggestion.`}
          {job.status === "failed" && `Could not add ${job.case_id}: ${job.step}`}
        </p>}
        {error && <p className="error" role="alert">{error}</p>}
      </details>
    </section>
  );
}
