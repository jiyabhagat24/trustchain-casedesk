"use client";

import { FormEvent, useEffect, useState } from "react";
import Confirm from "./Confirm";

type Saved = { id: string; title: string; effective_from: string; verification: string; source: string; allows_exception: boolean;
  conditions: { topic: string; required_value: string }[] };
type Rules = { policies: Saved[];
  wanted: { id: string; title: string; cases: string[] }[] };

// government PDFs open as page pictures inside the app, because many of those sites force a download
const open = (url: string) => /^https:\/\/([\w-]+\.)*(gov|nic)\.in\//i.test(url) ? "/api/rule-view?url=" + encodeURIComponent(url) : url;

export default function RulesForm({ refresh, onChange }: { refresh: number; onChange: () => void }) {
  const [rules, setRules] = useState<Rules>({ policies: [], wanted: [] });
  const [ref, setRef] = useState({ id: "", title: "" });
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<{ title: string; url: string; government: boolean }[] | null>(null);
  const [searching, setSearching] = useState(false);

  async function post(path: string) {
    const res = await fetch("/api" + path, { method: "POST" });
    const body = await res.json().catch(() => null);
    if (!res.ok) throw new Error(typeof body?.detail === "string" ? body.detail : "That did not work. Is the app running?");
    return body;
  }

  const [report, setReport] = useState<string[]>([]);
  const [importing, setImporting] = useState(false);
  async function importAll() {
    setImporting(true); setReport([]); setError("");
    for (const r of (found ?? []).filter((x) => x.government)) {
      let line = "";
      try { line = "Added, not yet checked: " + (await post("/rule-import?url=" + encodeURIComponent(r.url))).title; }
      catch (e) { line = `Skipped ${r.url}: ${(e as Error).message}`; }
      setReport((old) => [...old, line]);
      load();
    }
    setImporting(false);
  }

  async function markChecked(id: string) {
    setError("");
    try { await post("/rule-checked?id=" + encodeURIComponent(id)); load(); } catch (e) { setError((e as Error).message); }
  }

  const parse = (text: string) => {
    const parts = text.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => l.split("=").map((part) => part.trim()));
    return parts.some((c) => c.length !== 2 || !c[0] || !c[1]) ? null : parts.map(([topic, required_value]) => ({ topic, required_value }));
  };
  const BAD_LINES = "Write each condition on its own line, like: prescription = valid";

  async function saveConditions(event: FormEvent<HTMLFormElement>, id: string) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const conditions = parse(String(data.get("conditions") ?? ""));
    setError(""); setMessage("");
    if (!conditions) { setError(BAD_LINES); return; }
    const res = await fetch("/api/rule-conditions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
      id, conditions, allows_exception: !!data.get("exception"), basis: String(data.get("basis") ?? "").trim() }) }).catch(() => null);
    const body = await res?.json().catch(() => null);
    if (!res?.ok) { setError(typeof body?.detail === "string" ? body.detail : "Conditions not saved. Say where the rule says this (at least 10 characters)."); return; }
    setMessage("Conditions saved. Check the facts of your case, then press Get suggestion.");
    load(); onChange();
  }

  async function find(event: FormEvent) {
    event.preventDefault();
    setSearching(true); setFound(null); setError("");
    try {
      const res = await fetch("/api/rule-search?name=" + encodeURIComponent(query.trim()));
      const body = await res.json().catch(() => null);
      if (!res.ok || !body) throw new Error(typeof body?.detail === "string" ? body.detail : "The search did not work. Is the app running?");
      setFound(body);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSearching(false);
    }
  }

  const load = () => fetch("/api/policies").then((r) => (r.ok ? r.json() : null)).then((r) => r && setRules(r)).catch(() => {});
  useEffect(() => { load(); }, [refresh]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const text = (key: string) => String(data.get(key) ?? "").trim();
    setError(""); setMessage("");
    const conditions = parse(text("conditions"));
    if (!conditions) { setError(BAD_LINES); return; }
    try {
      const res = await fetch("/api/policies", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
        id: ref.id.trim(), title: ref.title.trim(), version: text("version"), effective_from: text("from"), effective_to: text("to") || null,
        source: text("source"), verification: data.get("checked") ? "verified" : "unverified", allows_exception: !!data.get("exception"),
        conditions,
      }) });
      const body = await res.json().catch(() => null);
      if (!res.ok) throw new Error(typeof body?.detail === "string" ? body.detail : "The rule was not saved. Check the fields and that the app is running.");
      form.reset(); setRef({ id: "", title: "" });
      setMessage("Rule saved. Press Get suggestion again to use it.");
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <section>
      <details>
        <summary><strong>Add a rule</strong>{rules.wanted.length > 0 && ` (${rules.wanted.length} needed by your cases)`}</summary>
        <p>Copy this from the official document. The app uses exactly what you type and cannot tell if it is wrong.</p>
        <form onSubmit={find} className="box">
          <label>Find this rule on the web (only these words are sent to the search service)<br />
            <input required minLength={3} maxLength={300} style={{ width: "100%" }} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Name, number and date of the rule" /></label>
          <p><button disabled={searching}>{searching ? "Searching…" : "Find this rule"}</button></p>
          {found && !found.length && <p>Nothing found. Try the rule's number or date.</p>}
          {found && found.length > 0 && <>
            {!found.some((r) => r.government) && <p className="warn">None of these is a government website. Don't treat them as the official text.</p>}
            <ul>{found.map((r) => <li key={r.url}><a href={open(r.url)} target="_blank" rel="noreferrer">{r.title}</a>{" "}
              <span className="tag">{r.government ? "Government website" : "Not a government website"}</span><br /><small>{r.url}</small></li>)}</ul>
            {found.some((r) => r.government) && <p><button type="button" onClick={importAll} disabled={importing}>{importing ? "Importing…" : "Import all government results"}</button><br />
              <small>Ollama drafts each linked public policy on this computer. Check the draft before applying it.</small></p>}
            <ul>{report.map((line) => <li key={line}>{line}</li>)}</ul>
            <p><small>Open each document and check it is the right rule and version.</small></p>
          </>}
        </form>
        <form onSubmit={submit}>
          {rules.wanted.length > 0 && <p><label>Fill in from a rule your cases mention<br />
            <select value="" onChange={(e) => { const w = rules.wanted.find((x) => x.id === e.target.value); if (w) { setRef({ id: w.id, title: w.title }); setQuery(w.title); } }}>
              <option value="">Choose…</option>
              {rules.wanted.map((w) => <option key={w.id} value={w.id}>{w.title} (case {w.cases.join(", ")})</option>)}
            </select></label></p>}
          <div className="cols">
            <label>Rule reference (must match what the case mentions)<br /><input required maxLength={200} value={ref.id} onChange={(e) => setRef({ ...ref, id: e.target.value })} /></label>
            <label>Title<br /><input required value={ref.title} onChange={(e) => setRef({ ...ref, title: e.target.value })} /></label>
            <label>Version<br /><input name="version" required placeholder="original" /></label>
            <label>Applies from<br /><input name="from" type="date" required /></label>
            <label>Applies until (leave empty if still in force)<br /><input name="to" type="date" /></label>
            <label>Where you got the official text<br /><input name="source" required placeholder="Website link or office, and the date" /></label>
          </div>
          <p><label>Conditions the rule requires, one per line (optional)<br />
            <textarea name="conditions" rows={3} style={{ width: "100%" }} placeholder="prescription = valid" /></label><br />
            <small>A condition only counts when an official record in the case uses the same words.</small></p>
          <p><label><input name="exception" type="checkbox" /> This rule allows exceptions</label><br />
            <label><input name="checked" type="checkbox" /> I checked every field against the official original (if not ticked, the app will not rely on this rule)</label></p>
          <button className="primary">Save rule</button>
        </form>
        {message && <p className="warn" role="status">{message}</p>}
        {error && <p className="error" role="alert">{error}</p>}
        <h3>Rules saved</h3>
        {!rules.policies.length && <p>None yet.</p>}
        <ul>{rules.policies.map((p) => <li key={p.id}>{p.title} — from {p.effective_from} {p.verification !== "verified" && <><span className="tag">not checked, not relied on</span>{" "}
          <a href={open(p.source.split(" ")[0])} target="_blank" rel="noreferrer">Open original</a>{" "}<Confirm label="I checked it" question="Have you opened the original document and compared the number, title and dates? The app will rely on this rule." onYes={() => markChecked(p.id)} /></>}
          <details><summary>Conditions ({p.conditions.length})</summary>
            <form key={JSON.stringify(p.conditions)} onSubmit={(e) => saveConditions(e, p.id)} className="box">
              <p><a href={open(p.source.split(" ")[0])} target="_blank" rel="noreferrer">Open the rule</a> and copy only what it really requires.</p>
              <label>One condition per line, as topic = value<br />
                <textarea name="conditions" rows={3} style={{ width: "100%" }} placeholder="prior_permission = obtained" defaultValue={p.conditions.map((c) => `${c.topic} = ${c.required_value}`).join("\n")} /></label>
              <p><label><input name="exception" type="checkbox" defaultChecked={p.allows_exception} /> The rule itself allows exceptions</label></p>
              <label>Where does the rule say this? (paragraph and words)<br /><input name="basis" required minLength={10} maxLength={1000} style={{ width: "100%" }} /></label>
              <p><button>Save conditions</button></p>
            </form>
          </details></li>)}</ul>
      </details>
    </section>
  );
}
