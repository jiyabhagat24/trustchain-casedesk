# Assistive-device hybrid AI decision engine

Replays historical Indian disputes about assistive-device funding. For each case it lists the evidence, finds
conflicts and gaps, recommends a next step, saves a JSON trace, and only then compares that with the published
decision. A local model can also predict an outcome from checked evidence and applicable policy. The app shows that
prediction beside the OPA recommendation, flags disagreements for review, and compares both with recorded outcomes.
A human makes the final decision.

## The parts, in plain English

| Part | Role |
|---|---|
| `engine/importer.py` | Splits the dataset into **case inputs** (`data/cases`) and **answer keys** (`data/answer_key`). |
| `data/curated/` | Hand-picked pre-decision passages (`excerpts.json`) and checked outcomes (`references.json`). |
| `policy/decision.rego` | The decision rules, run by **OPA**. These are the prototype's rules, not law. |
| `engine/decision.py` | Loads a case, asks OPA, scores evidence confidence, saves the trace. Never reads answer keys. |
| `engine/audit.py` | Compares a saved decision with the published one and suggests why they differ. |
| `engine/feedback.py` | Reviewer confirmation and the one bounded learning rule. |
| `engine/storage.py` | Append-only SQLite (or PostgreSQL) store. Nothing is updated or deleted. |
| `engine/local.py` | Local PDF reading, Ollama specialists, citation and value checking, and selective second-model review. |
| `engine/opinion.py` | Local outcome prediction from checked citations and applicable policy. |
| `engine/api.py` | **FastAPI** web service over all of the above. |
| `web/` | **Next.js + React Flow** review page. |

## 1. Set up (once)

All commands are PowerShell, run from the project folder.

```powershell
cd D:\assistive-ai
```

```powershell
py -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Install OPA, then open a **new** terminal so `opa` is on your PATH:

```powershell
winget install --id open-policy-agent.opa --exact --source winget
```

```powershell
npm --prefix web install
```

Import the data (safe to repeat):

```powershell
.\.venv\Scripts\python.exe -m engine.importer
```

Create your settings file:

```powershell
Copy-Item .env.example .env
```

Optional PDF reading (large download, includes PyTorch; the first run also downloads models into `HF_HOME`):

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-pdf.txt
```

In VS Code choose **Python: Select Interpreter** and pick `.venv\Scripts\python.exe`.

## 2. Start it (three terminals)

Terminal 1, the policy server:

```powershell
opa run --server --watch --addr 127.0.0.1:8181 policy
```

Terminal 2, the API (interactive docs at http://127.0.0.1:8000/docs):

```powershell
.\.venv\Scripts\python.exe -m uvicorn engine.api:app --reload --env-file .env
```

Terminal 3, the page at http://127.0.0.1:3000:

```powershell
npm --prefix web run dev
```

The API has no login. Keep it on `127.0.0.1`.

## 3. Walk through the first case

The Case desk sidebar links to the decision, evidence graph, specialist agents, audit trail, and outcome feedback on one page.

1. Pick **C02 · Cochlear implant** and press **Save decision trace**, then select **Evidence graph** in the sidebar.
2. Read the recommendation and confidence. Click evidence in the list or the graph to see its source.
3. Press **Download the full record**.
4. Press **Compare with real decision** to reveal the published outcome.

The page shows these codes in everyday words. Expected today: `NEEDS_HUMAN_REVIEW`, low confidence, because no verified copy of the 12 June 2009 memorandum is
on file. The audit reports `referred for review` against `CONSIDER_EXCEPTION`.

Print a case in the terminal:

```powershell
.\.venv\Scripts\python.exe -m engine.read_case C02
```

## 4. Try the learning loop (synthetic test cases)

Set `INCLUDE_FIXTURES=true` in `.env` and restart the API. Then in the page:

1. Run `TEST-F02`: `APPROVE`, medium.
2. Run `TEST-F01`, audit it (mismatch), type a reviewer name, press **Yes, I agree**.
3. Run `TEST-F02` again: `NEEDS_HUMAN_REVIEW`, low, naming the feedback record.
4. Run `TEST-F03`: unaffected.

**The rule:** verified feedback applies to a *different*, later case in the same program family that shows the
same saved features (for example `gap:authorization_record`). Confidence drops one level at most and never
rises. An `APPROVE` or `DENY` left at low confidence goes to human review. Feedback never edits the policy.
Synthetic feedback never touches real cases. A correction adds a new record; the old one stays.

## 5. Tests and evaluation

```powershell
opa test policy
```

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

pytest starts its own OPA server. The next command needs terminal 1 running, and replays only the real cases in a
throwaway database:

```powershell
.\.venv\Scripts\python.exe -m engine.evaluate
```

Audit results: `match`, `mismatch`, `referred_for_review` (engine made no call), `not_evaluable` (the published
disposition fits no engine label, or the source is not verified).

Split: C02 and the synthetic fixtures were used to develop the rules. C01, C03, C04 and G01 are held out from
rule design, although their orders were read to verify the labels, so this is not a strictly blind test. C05 is a
grouped summary and is excluded. The joint Delhi order counts once; CSV rows are unverified leads and never counted.

## 6. Add a policy

On the page, open **Add a rule**, or write the file by hand. `SHOW_SAMPLE_CASES=false` in `.env` lists only the cases you add.

Put one JSON file per verified policy in `data/policies/`. Its `id` must match the one the case cites. Only mark
it `verified` after checking an official copy, and take every field from that text.

```json
{"id": "MOHFW-OM-2009-06-12", "title": "...", "version": "...", "effective_from": "YYYY-MM-DD", "effective_to": null,
 "verification": "verified", "source": "official URL and how you checked it", "allows_exception": false,
 "conditions": [{"topic": "...", "required_value": "..."}]}
```

`allows_exception` and `conditions` decide what the engine can recommend. When you edit `decision.rego`, bump
`policy_version`.

**Find this rule** (needs `TAVILY_API_KEY`) searches by rule name. Policy drafts are generated locally from the selected public document.
In Case Desk, save a decision trace, then use **Run local AI prediction**. Predictions are saved with their evidence IDs
and model name. The outcome comparison updates when a checked real outcome is added.

## 7. Offline tagged-JSON route

No API key or PDF library needed. Send a case shaped like `data/cases/C02.json` (new `case_id`) to
`POST /cases` from the `/docs` page. Quotes you mark verified are downgraded to unverified, because the server
cannot check them. Use `summary` for typed-in text. To add a curated case with checked quotes, edit
`data/curated/excerpts.json` and rerun the importer.

## 8. PDF + AI ingestion

For private files, create or select a case in Case Desk and use **Attach and read**. The app uses local PDF text
extraction, offline Windows OCR for scans, and Ollama. The progress message shows whether it is reading pages
or extracting facts. Low-quality scans may still need Docling or a clearer copy.

The older hosted PDF API is disabled by default. To use it for public documents, set `ENABLE_HOSTED_AI=true`
with `OPENAI_API_KEY` and install `requirements-pdf.txt`. `OPENAI_MODEL` chooses the hosted model.
Give only **pre-decision** pages. If the ruling shares a page, give `stop_before`, a phrase
where the ruling starts; everything from there on is dropped. Text that still reads like a ruling is rejected.
That check is a heuristic, so read your page selection yourself. Excerpts are sent to OpenAI.

```powershell
curl.exe -X POST http://127.0.0.1:8000/cases/ingest-pdf -F "file=@C:\path\order.pdf" -F "case_id=PDF-001" -F "date=2016-04-21" -F "pages=1,2,3" -F "stop_before=On the basis of information on record"
```

AI-tagged cases can be flagged for review or exception, never approved or denied.

### Source pages in the UI

To see the highlighted region of the C02 scan, save the original yourself. The file name is its SHA-256:

```powershell
Invoke-WebRequest "https://cdnbbsr.s3waas.gov.in/s39fb7b048c96d44a0337f049e0a61ff06/uploads/2024/08/202408101601535305.pdf" -OutFile data\documents\855b4c77853ceebd811fb8752a6647732b771d1fb6311b69426e21864407e7c6.pdf
```

Only the cited region is shown; the rest is blanked so the ruling stays hidden until audit.

## 9. PostgreSQL / Supabase

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-postgres.txt
```

In Supabase open **Connect**, copy the **Session pooler** string, and set it as `DATABASE_URL` in `.env`.
The table is created on first start with row level security on, so Supabase's public REST API cannot read it.
This path has not been tested against a live database.

## 10. Langfuse (off by default)

Install `requirements-langfuse.txt`, set the `LANGFUSE_*` values and `LANGFUSE_ENABLED=true`. This traces AI
extraction calls and sends their text to your Langfuse project. Untested without credentials.

## Data and limits

- `data/leads/leads.json`: the 19 CSV rows as unverified research leads, with flags.
- Outcomes were checked against the official orders on 2026-12-03 for C01-C04 and G01. C02 is a scan, so its
  quotes were transcribed by hand (by an AI assistant) and highlight boxes placed by hand. Spot-check them.
- Claim tags (what each passage is about) are manual judgements. A verified quote shows a party said something,
  not that it is true.
- Confidence labels describe evidence strength. They are not probabilities. 
- Payment and device delivery are recorded separately and stay unknown unless a source establishes them.

## Public-case evidence experiment

Run `python -m engine.train_public_evidence` to compare local Naive Bayes and regularized logistic classifiers with word and character features.

- `data/public-evidence/corpus.json` contains source links and labeled factual paraphrases of public orders.
- The training code selects settings using training cases only. Evaluation keeps whole cases together.
- `data/public-evidence/test-outcomes.json` records actual dispositions separately for the held-out cases. The evidence trainer does not load this file.
- `data/public-evidence/report.json` gives held-out precision, recall, and the keyword baseline. The trained model is an experiment and is not used by live case review.
- `data/public-evidence/pdf-evaluation.json` records the local extractor check on selected pages of two public PDFs, with their source fingerprints and verified fields.

## Case review with local specialist agents

The coordinator sends the selected pages, rule requirements, and relevant correction fields to the case specialist.
Each of the seven specialists has a separate brief.

| Specialist | Evidence it looks for |
|---|---|
| New device | Device requested, named scheme, and assessment |
| Reimbursement | Invoice, supplier, dates, prior permission, and limits |
| Repair and replacement | Original issue date, repair history, and changed needs |
| Exception | Restriction, reason, urgency, and suitable alternatives |
| Delivery and fitting | Authorized device, receipt, fitting, and training |
| Appeal | Refusal reason and evidence submitted in response |
| General review | Request, reported need, and barrier |

The checker verifies both the quoted text and the proposed answer. It can ask a second local model to read difficult
pages. The conflict specialist compares differing accounts. Human corrections identify fields that need attention in
future cases. The downloadable decision trace records the checks and local predictions.

Open <http://localhost:3000>, choose **Add a case**, and attach a PDF after creating it. For a developer demo with made-up papers, use `POST /review/demo?kind=reimbursement` or `POST /review/demo?kind=repair_replacement` on the API. Cache reuse and processing timings are recorded by the backend.

The AI that reads papers runs on this laptop through [Ollama](https://ollama.com). No hosted key is used by this
screen. With Ollama stopped, papers are still stored and read, and facts can be typed in by hand.
The reader uses selectable text where available. On Windows it tries the installed offline English OCR for scanned
pages and sends pages with too little readable text to Docling. A one-page reimbursement invoice with an explicit
purchase date and total can propose those cited fields without a model call.

Ollama and its models live in `.ollama\` inside this folder; `start.bat` starts it. No Windows setting is needed.
To set up again on a new computer, install Ollama into `.ollama\app`, run `start.bat`, then:

```powershell
.\.ollama\app\ollama.exe pull qwen3:4b
```

```powershell
.\.ollama\app\ollama.exe pull gemma4:e4b
```

Settings in `.env`: `LOCAL_MODEL` (default `qwen3:4b`), `LOCAL_FALLBACK_MODEL` (default `gemma4:e4b`),
`LOCAL_FALLBACK_ENABLED`, `OLLAMA_URL`, and `CACHE_SCOPE` (keeps one person's or office's saved readings apart).

Rule documents and their wording are in `data\rules\` (read again with `python -m engine.ruletext`). Wording read from
scans can contain mistakes; the page picture is what counts. Requirements typed in by the AI are marked
"please confirm" in each rule's source note.

Measured 2026-12-05 on this laptop (no graphics card), four very small MADE-UP papers, six expected facts:

| Model | Facts right | Right line cited | Model time, 4 papers | Same papers again |
|---|---|---|---|---|
| qwen3:4b | 6 of 6 | 5 of 6 | 174 s | under 0.1 s |
| qwen3:1.7b | 4 of 6 | 4 of 6 | 78 s | under 0.1 s |

This historical run measured a small set of demo fixtures. For public-document extraction results, see
`data/public-evidence/pdf-evaluation.json`. The local benchmark can be run with `.venv\Scripts\python.exe -m engine.localbench qwen3:4b gemma4:e4b`.

Experimental, not used by the app yet: `engine/nli.py` scores whether two passages contradict with the small local model
`cross-encoder/nli-distilroberta-base` (Apache-2.0, 329 MB, CPU, about 30 ms per pair after a slow first load). Download it
with `python -m engine.nli --download`. `python -m engine.nlibench --qwen` compares it with the conflict note from Ollama
on the case files and writes `data/nli-report.json` (ids and scores only, no passage text).

The Case Desk uses the FastAPI backend and Ollama's local HTTP API. `POST /decisions/{decision_id}/prediction`
predicts from a saved trace. The same trace reuses the stored prediction. `GET /decisions/{decision_id}/trace`
exports the OPA result, local prediction, agent checks, audit, and feedback.
`GET /decisions/{decision_id}/replay` re-runs the rules on the trace's own snapshots (does it reproduce?) and on today's
policies (would it change?). `GET /recall?policy_id=...` or `?document_sha256=...` lists every case whose newest decision
relied on that policy or document, replayed the same way, for when a rule copy or paper turns out wrong. Nothing is saved.
The SQLite table refuses edits and deletions; the seal check still catches anyone who removes that guard.

Limits: no sign-in (keep it on this computer); job progress is forgotten on restart (press Retry, finished steps are
reused).
