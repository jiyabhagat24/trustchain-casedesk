# TrustChain AI – Case Desk

**A self-auditing AI decision engine for assistive-device disputes in India**

SpectoV National Hackathon (SNH’26) · AI track · Challenge SNH-AI-05

A child needed a cochlear implant. His father says the health ministry gave permission but his own department refused
it, and the department says it has no relevant papers. What should an officer do?

Case Desk helps officers review disputes about assistive devices in India, such as hearing implants, artificial limbs
and wheelchairs. It shows the evidence behind every recommendation, points out what conflicts or is missing, and asks
for a person when the proof is not there. **A person always makes the final decision.**

## At a glance

- **Four kinds of AI agent**, using two local language models, read papers, double-check gaps, explain conflicts and predict outcomes.
- **Every fact is traceable** to a quote, a page and the person who said it.
- **Source checks tested on 336 real Indian government orders.** Every changed quote we planted was rejected.
- **A model fine-tuned on 20,000 appeals** gives a separate hint: 68.6% on 2,000 unseen US cases, against 54.7% for guessing.
- **It audits itself:** each decision is sealed, compared with the real outcome, and confirmed mistakes lower its confidence.

**Contents:** [AI agents](#the-ai-agents) · [Technical workflow](#technical-workflow) · [Challenge requirements](#what-the-challenge-asks-for) · [Testing](#how-we-tested-it) · [Limits](#limits) · [Run it](#run-it)

![Decision with evidence confidence](docs/images/decision.png)

## The AI agents

Case Desk uses a **multi-agent workflow**. Each agent has one job, its own instructions and a fixed output format, and
every agent runs on the reviewer's own computer through Ollama.

<img src="docs/images/agents.png" alt="How the AI agents work together: papers go to the specialist agent, quotes are verified, the checker agent re-reads problems, the conflict agent compares records, a person checks the facts, then the rules recommend and the prediction agent compares" width="520">

| Agent | Model | What it does |
|---|---|---|
| **1. Specialist** (one of seven) | `qwen3:4b` | Reads the papers as an expert in that case type: new device, reimbursement, repair, exception, delivery, appeal or general review. Returns facts with a quote, page and speaker. |
| **2. Checker** (optional) | `gemma4:e4b` | Called only when the first agent missed something, found conflicting values or gave a quote that failed. It reads those pages again, and only verified additions are kept. |
| **3. Conflict** | `qwen3:4b` | When records give different values, explains whether they really disagree. It never picks a side. |
| **4. Prediction** | `qwen3:4b` | Predicts the outcome from the same evidence. A difference from the rules is flagged for the reviewer. |

**Memory:** when a reviewer corrects a fact, the specialist is told to take extra care with that field in similar cases.

**Why the agents do not make the decision:** a language model can be confident and wrong, and here that could cost a
child their hearing device. So agents read, cross-check and challenge, while written rules produce the recommendation.
The same evidence always gives the same result, and facts found by an agent cannot lead to an approval or refusal until
a person has checked them. The order of the agents is fixed in code so that every step can be audited.

## Technical workflow

<img src="docs/images/workflow.png" alt="Technical workflow: the browser calls FastAPI, papers are read and checked locally, rules decide, and each decision is audited" width="620">

| Step | Technology | What it does |
|---|---|---|
| Interface | Next.js, React, React Flow | Case desk, evidence graph, metrics page |
| API | FastAPI, Pydantic | Validates every request and connects the parts |
| Reading | pypdfium2, Windows OCR, Docling | Gets text and its position from PDFs and scans |
| AI agents | Ollama with `qwen3:4b` and `gemma4:e4b` | Find facts, re-check gaps, explain conflicts and predict |
| Checking | Python | Flags a fact if its quote is not on the page, so it cannot count as proof |
| Decision | Open Policy Agent (Rego) | Applies the rules; the default is human review |
| Storage | SQLite with SHA-256 hash chain | Keeps every decision and detects edits |
| Learning | Python feedback rules | Lowers confidence after confirmed mistakes |
| Trained model | InLegalBERT, PyTorch | Separate hint from US appeals; never changes a decision |

Measured on an Intel i7-1355U laptop with 16 GB RAM and no graphics card: the rules decide case C02 in about 25 ms.
Reading a short one-page paper with the local model takes 10 to 40 seconds and about 550 to 660 tokens.

## What the challenge asks for

| Requirement | In Case Desk |
|---|---|
| Identify evidence | Every fact carries its quote, page and who said it |
| Track provenance | Click a fact to see the lines in the source paper |
| Detect conflicts | Disagreeing statements are shown side by side and block that requirement |
| Estimate confidence | Low, medium or high, from nine evidence checks, with reasons |
| Find missing information | Lists which rule requirements have no proof yet |
| Machine-readable trace | Downloadable JSON for each decision, sealed in a hash chain |
| Compare with the outcome | Side by side with the published decision |
| Update confidence | Confirmed mistakes lower confidence on similar later cases |
| Error attribution | Suggests likely causes of a mismatch; a reviewer confirms |

![Evidence graph](docs/images/graph.png)

## How we tested it

**Source checks on 336 real orders** published by the Chief Commissioner for Persons with Disabilities:

| Test | Result |
|---|---|
| Real quotes accepted | 914 of 914 |
| Quotes with a changed number rejected | 456 of 456 |
| Quotes with the meaning flipped rejected | 606 of 606 |
| Quotes taken from another case rejected | 314 of 314 |
| Papers refused because they already contain the ruling | 331 of 336 |
| Hidden instructions to the AI caught (new wordings) | 5 of 12 |

![Metrics page in the app](docs/images/real-papers.png)

Quotes must match the page word for word, so changed quotes are expected to fail. The changes were planted by us.

**Safety in 136 practice cases we wrote ourselves:** 0 wrong approvals or refusals. A simple engine that believes every
statement made 131.

**Outcome prediction (advice only, never changes a recommendation):**

| Model | Tested on | Accuracy | Always guessing the commoner result |
|---|---|---|---|
| InLegalBERT, fine-tuned on 20,000 US health-insurance appeals | 2,000 unseen US appeals | 68.6% | 54.7% |
| Four models tried on Indian orders | 190 orders, 5-fold | 72.1% to 72.6% | 72.1% |

The Indian models did not clearly beat guessing, so the app does not use them.

## Limits

- It does not reliably predict real Indian decisions. Its provisional answers were right on 2 of 12 unseen orders.
- The sample cases C02, CCPD-10711, CCPD-11068 and CCPD-11439 were in view while the method was built, so matches on
  them do not show accuracy.
- Labels for the Indian orders were made by an AI assistant. Most of those orders are about jobs, not devices.
- There is no login. Run it on your own computer. This is a prototype, not legal advice.

## Run it

**No API key, password or account is needed.** You need Windows 10 or 11 and an internet connection for the first run.

**1. Install the three tools** (skip any you already have). In PowerShell:

```powershell
winget install Python.Python.3.13
winget install OpenJS.NodeJS.LTS
winget install --id open-policy-agent.opa --exact --source winget
```

**2. Get the project.** Click **Code > Download ZIP** above and extract it, or run:

```powershell
git clone https://github.com/jiyabhagat24/trustchain-casedesk.git
```

**3. Double-click `start.bat`.** The first run creates the settings file, installs the packages and takes a few minutes.
Three windows open and must stay open. The app then opens at http://127.0.0.1:3000.

**4. Try it:** choose case **C02**, read steps 2 to 4, press **Save decision trace**, then **Compare with real decision**.
**Metrics** in the side menu shows the test results.

### Settings (`.env`)

`start.bat` makes `.env` from [`.env.example`](.env.example). The defaults work, so nothing has to be changed.

| Setting | Default | What it does |
|---|---|---|
| `OPA_URL` | `http://127.0.0.1:8181` | Where the rules engine runs |
| `DATABASE_URL` | empty | Empty uses a local SQLite file |
| `SHOW_SAMPLE_CASES` | `true` | Lists the nine sample cases |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Where the local AI runs |
| `LOCAL_MODEL` | `qwen3:4b` | Model for the specialist, conflict and prediction agents |
| `LOCAL_FALLBACK_ENABLED` | `false` | `true` turns on the checker agent (`gemma4:e4b`) |
| `TAVILY_API_KEY` | empty | Optional web search for official rules |

The other settings in the file are optional extras and are off.

### Turn on the AI agents (optional)

The sample cases, rules, evidence graph and audit work without this. To read new PDFs or run a new prediction, install
[Ollama](https://ollama.com/download) and download the model (2.5 GB):

```powershell
ollama pull qwen3:4b
```

For the checker agent, also run `ollama pull gemma4:e4b` (6.6 GB), set `LOCAL_FALLBACK_ENABLED=true` in `.env` and
restart. 16 GB of RAM is recommended. The fine-tuned InLegalBERT model is not in this repository because of its size,
so its hint on the Metrics page is unavailable.

### If something goes wrong

- **A tool is "missing":** install it with the command shown, then open `start.bat` again.
- **The page says the app did not answer:** wait a minute, check that the three windows are open, then refresh.
- **A source says "no picture":** the original orders are not in this repository. [docs/SETUP.md](docs/SETUP.md#source-pages-in-the-ui) shows how to add the one for C02.
- **Windows warns about `start.bat`:** choose **More info > Run anyway**. It is a short text file you can read first.

Run the tests with `.\.venv\Scripts\python.exe -m pytest -q`. More detail: [docs/SETUP.md](docs/SETUP.md).

## Built with

Python, FastAPI, Open Policy Agent (Rego), SQLite, Next.js, React, React Flow, Ollama with `qwen3:4b` and `gemma4:e4b`, PyTorch,
Windows OCR, Docling (optional).

**Models and data:** [InLegalBERT](https://huggingface.co/law-ai/InLegalBERT) (MIT);
[Persius/imr-appeals](https://huggingface.co/datasets/Persius/imr-appeals) (CC BY-SA 4.0); Kaggle
`ash1706rai/indian-insurance-claim-rejections-and-outcomes` (labels CC BY 4.0); public orders from
[ccpd.nic.in](https://ccpd.nic.in). The downloaded orders are not in this repository because they name real people.

**AI assistance:** built with the help of AI coding assistants, including Claude Code.
