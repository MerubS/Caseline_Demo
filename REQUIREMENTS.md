# First Pass: requirements

A first-pass reviewer for California workers' compensation claim files. It ingests messy records in batches, builds a cited medical timeline, flags red flags and missing records, and turns accepted findings into a worklist. A human reviewer approves every finding. Every finding links to the exact page and passage it came from.

Working name: **First Pass**. All data is synthetic. This project is not affiliated with any company.

---

## 1. Goals

| # | Goal | How we know |
|---|------|-------------|
| G1 | Show an agent that reasons across a large, messy document set and finishes a real workflow | A full run on a 60-page file produces a timeline, flags, missing records, a worklist and a draft records request |
| G2 | Make every finding checkable | 100% of displayed findings carry a verified quote and page link |
| G3 | Prove quality with numbers, not anecdotes | Eval report with recall, precision and citation accuracy against hand-built answer keys, plus an iteration history |
| G4 | Mirror the real workflow, including repeat review | A second batch upload produces a "what changed since last review" view |
| G5 | Be easy to evaluate in 5 minutes | Hosted demo, 2-minute video, README that answers: contribution, hard decision, how I knew it worked |

### Non-goals
- Real patient data or PHI of any kind.
- Multi-tenant auth, billing, user management beyond a single access code.
- Healthcare revenue-cycle (remits/denials) workflows.
- Legal advice, settlement valuation or disability rating math.
- Mobile-first UI (must not break on mobile, but it is designed for desktop review).

---

## 2. Traceability to the job description

| Job description line | Requirements |
|----------------------|--------------|
| Agents that reason across documents, use tools, complete workflows | AGT-1 to AGT-9, DOC-1 to DOC-3 |
| Retrieval and context systems | EXT-1 to EXT-10, RET-1 to RET-4, AGT-3 |
| Evaluations and feedback systems that drive measurable improvement | EVAL-1 to EVAL-10, REV-4 |
| Translate model and tooling advances into product capabilities | MOD-1 to MOD-4 |
| Ship features; performance, reliability, customer experience | NFR-*, UI-*, ING-* |
| Work with customers and domain experts | DOM-1 to DOM-3 |
| Owned substantial technical decisions | ENG-6 (decision records), DEL-2 |
| Use AI coding tools fluently; review, debug, explain | ENG-7, DEL-2 |
| Tradeoffs between quality, speed, cost, complexity | MOD-3, NFR-3, ENG-6 |
| Regulated-industry workflows | SEC-*, REV-3 (audit log) |

---

## 3. Users and scenarios

**Primary user: reviewer at a California workers' comp defense firm** (paralegal or associate attorney).

- **S1, first review.** A new 60-page claim file arrives. The reviewer uploads it, starts a first-pass review, watches the agent work, then accepts or rejects each finding while checking the cited page. Accepted findings become worklist tasks.
- **S2, new records.** Three weeks later, subpoenaed records and a QME report arrive (about 40 pages). The reviewer uploads the batch and sees only what changed: new events, a newly found prior injury, a missing record now resolved, a new conflict. Findings already handled are not raised again.
- **S3, follow-up question.** The reviewer asks "When was the worker first returned to modified duty?" and gets a cited answer.

**Secondary user: the evaluator** (a hiring founder). Opens the demo, runs the sample file, clicks citations, opens the eval page. Needs it to work in one try with no setup.

---

## 4. Synthetic data (DATA)

| ID | Requirement | Priority |
|----|-------------|----------|
| DATA-1 | Three synthetic claim files: **A** (42 pages, low back, used in the demo), **B** (about 45 pages, shoulder), **C** (about 80 pages, cumulative trauma to wrists). Each is split into two batches (initial and later records). | Must |
| DATA-2 | Each file includes realistic California document types: DWC-1, Employer's Report (5020), Doctor's First Report (5021), PR-2s, RFAs, UR decisions, imaging and PT notes, a QME report, a PR-4, subpoenaed records from a prior provider, bills with explanations of review, and a temporary disability payment log. | Must |
| DATA-3 | Planted issues for every file, at least: 3 inconsistent accounts of how the injury happened; 1 work status conflict; 1 treatment gap over 60 days; 1 prior injury to the same body part inside subpoenaed records; 2 referenced-but-missing documents; 1 RFA with no UR decision; 1 TD payment period that conflicts with work status; 1 QME report that omits a prior-injury record from its reviewed list. | Must |
| DATA-4 | Messiness: at least 15% of pages rendered as scanned images with noise and skew; 2 or more handwritten-style notes; duplicate pages across batches; fax headers; pages that summarize other records (QME). | Must |
| DATA-5 | An answer key (`answer_key.json`) per file: every true event (date, provider, type, body part, work status, page), every planted flag and missing document, with pages. | Must |
| DATA-6 | Generated reproducibly by a script with a fixed seed (`scripts/generate_data.py`): structured case facts → rendered PDFs → answer key, so the key is right by construction. | Must |
| DATA-7 | Every page carries a small "SYNTHETIC — NOT REAL PATIENT DATA" footer. Names, addresses, claim numbers are fictional. | Must |

---

## 5. Functional requirements

### 5.1 Ingest (ING)

| ID | Requirement | Priority |
|----|-------------|----------|
| ING-1 | Upload PDFs up to 1,500 pages and 100 MB through a temporary signed S3 upload URL. Uploads are attached to a claim and a batch. | Must |
| ING-2 | Validate real PDF bytes and page count before any paid processing. | Must |
| ING-3 | Process pages in parallel with per-page retries; one bad page never fails the batch. Failed pages are listed with a reason. | Must |
| ING-4 | Text extraction with pypdf; pages with too little text go to OCR (Textract). Store OCR confidence per page, where the text came from (text layer, OCR or failed) and Textract's lines with their bounding boxes, so scanned pages can be highlighted. OCR results are cached by the SHA-256 of the page image, so re-runs make no Textract calls. | Must |
| ING-5 | Render a page image for the viewer and store it in S3. | Must |
| ING-6 | Detect duplicate and near-duplicate pages (within and across batches) by normalized-text hash and similarity; link duplicates to the first copy instead of extracting twice. | Must |
| ING-7 | Progress is visible while processing: pages done, pages failed, current stage. | Must |
| ING-8 | Re-running ingest for the same batch (same idempotency key) does not reprocess or double-charge. | Should |

### 5.2 Extraction and index (EXT)

| ID | Requirement | Priority |
|----|-------------|----------|
| EXT-1 | Classify every page: document type (from a fixed list including "other"), author or provider, and document date. Uses the small model. | Must |
| EXT-2 | Group consecutive pages into documents (a 12-page QME report is one document). | Must |
| EXT-3 | Extract events into a fixed JSON schema validated with Pydantic: date of service, provider, event type, body part, diagnosis, treatment, work status (full duty, modified, TTD, P&S), and an exact quote. | Must |
| EXT-4 | Distinguish date types: date of service, report date, received or fax date, date of injury. Timeline uses date of service. | Must |
| EXT-5 | Mark provenance: `direct` (the author observed it) vs `summarized` (the author is summarizing another record, as in a QME). Summarized events link to the original event when it exists and never appear as duplicates in the timeline. | Must |
| EXT-6 | Extract document references ("MRI of 3/14 reviewed", "per Dr. Lee's 2/3 report") with type, date and source quote. | Must |
| EXT-7 | Match references to documents in the file; unmatched references become missing-record candidates. Matching is code, not a model call. | Must |
| EXT-8 | Extract work status per PR-2 including restrictions and effective dates. | Must |
| EXT-9 | Extract TD payment periods from the payment log and bills with paid amounts from explanations of review. | Should |
| EXT-10 | Schema-invalid model output is retried once with the validation error, then stored as a failed extraction with the raw output for debugging. | Must |

### 5.3 Citation verification (CIT)

| ID | Requirement | Priority |
|----|-------------|----------|
| CIT-1 | Every event and finding carries at least one citation: page number and exact quote. | Must |
| CIT-2 | Code verifies each quote against the page text (normalized whitespace and case, fuzzy match threshold 0.90 to allow OCR noise) and stores character offsets. | Must |
| CIT-3 | Unverified findings never appear as fact. They go to a separate "needs check" queue with the reason. | Must |
| CIT-4 | Clicking a citation opens the page in the viewer with the passage highlighted. | Must |
| CIT-5 | The verification threshold is configurable and its effect is measured in evals (held-back correct findings vs blocked wrong ones). | Must |

### 5.4 Retrieval (RET)

| ID | Requirement | Priority |
|----|-------------|----------|
| RET-1 | Chunk page text (start at 500 characters, 150 overlap, tuned by eval) and embed into pgvector with claim, batch, page and document type as filterable columns. | Must |
| RET-2 | Hybrid search: vector similarity plus Postgres full-text, merged by reciprocal rank fusion. Exact terms like claim numbers and drug names must be findable. | Should |
| RET-3 | Search can be filtered by document type, date range and batch. | Must |
| RET-4 | Retrieval latency logged per query. | Must |

### 5.5 Agent (AGT)

| ID | Requirement | Priority |
|----|-------------|----------|
| AGT-1 | "Run first-pass review" starts an agent run on a claim (or on a new batch). Runs in the background and returns a run ID immediately. | Must |
| AGT-2 | Tools: `get_documents`, `get_timeline(filters)`, `search_file(query, filters)`, `read_page(n)`, `compare_statements(topic)`, `find_missing()`, `get_work_status_history()`, `get_payments()`, `draft_records_request(items)`, `create_finding(...)`. Tools call the same service functions as the API. | Must |
| AGT-3 | Context design: the agent starts with a compact claim summary (documents, date range, providers, counts), not raw pages. It pulls pages only when needed. The context sent per step is logged with its token count. | Must |
| AGT-4 | Produces findings of seven kinds: `inconsistency`, `work_status_conflict`, `treatment_gap`, `prior_injury`, `missing_record`, `payment_conflict`, `qme_record_gap`. Each has a title, short rationale, citations and a suggested action. | Must |
| AGT-5 | Every finding passes citation verification (CIT-2) before it is shown. | Must |
| AGT-6 | Limits: maximum steps, maximum tokens and a wall-clock timeout per run. Hitting a limit ends the run gracefully with partial results and a clear status. | Must |
| AGT-7 | Every step is recorded (tool, input, short output summary, tokens, milliseconds) for the live trace and the audit log. | Must |
| AGT-8 | Runs can be cancelled. | Could |
| AGT-9 | Deterministic checks (gaps, unmatched references, work status vs payment overlaps) are computed in code and handed to the agent to explain and cite; the model is not asked to do date arithmetic. | Must |

### 5.6 Repeat review (INC)

| ID | Requirement | Priority |
|----|-------------|----------|
| INC-1 | A new batch on an existing claim triggers ingest and a review scoped to what changed. | Must |
| INC-2 | "What changed" view: new events, new findings, findings resolved by the new batch (a missing MRI now present), and findings whose evidence changed. | Must |
| INC-3 | Findings a reviewer already accepted or rejected are not raised again unless new evidence changes them; if so, they are shown as "updated" with the new citation. | Must |
| INC-4 | Each finding has a stable fingerprint (kind + key entities + dates) used for matching across runs. | Must |

### 5.7 Reviewer UI (UI) and review (REV)

| ID | Requirement | Priority |
|----|-------------|----------|
| UI-1 | Claim page with a PDF viewer on one side and tabs for Timeline, Findings, Missing records, Worklist, What changed, Ask. | Must |
| UI-2 | Timeline sorted by date of service, filterable by provider, body part and document type; each row links to its page. | Must |
| UI-3 | Live agent trace panel during a run, polling for new steps. | Must |
| UI-4 | Keyboard review: J/K to move, A to accept, R to reject (with one-key reason), O to open the citation. | Should |
| UI-5 | Empty, loading, partial and error states for every view. | Must |
| UI-6 | A "Load sample claim" button so the evaluator needs no files. | Must |
| UI-7 | Works in light and dark mode; usable at 1280 px wide; does not break on a phone. | Must |
| REV-1 | Accept or reject each finding. Rejection requires a reason: wrong date, not supported, duplicate, not relevant, other (with note). | Must |
| REV-2 | Unverified findings appear only in the "needs check" queue. | Must |
| REV-3 | Audit log: every agent action and reviewer decision with who, what and when, viewable per claim. | Must |
| REV-4 | Each rejection is added as a regression case to the eval set (EVAL-8). | Must |

### 5.8 Worklist (WL) and records request (DOC)

| ID | Requirement | Priority |
|----|-------------|----------|
| WL-1 | Accepting a finding creates a task with a suggested action, owner and due date (editable). | Must |
| WL-2 | Tasks have status (open, done) and link back to their finding and citations. | Must |
| DOC-1 | From missing-record findings, draft a records request letter grouped by provider, listing each item with the reference that shows it should exist. | Should |
| DOC-2 | The draft is editable and copyable. | Should |
| DOC-3 | Every item in the letter cites the page that references the missing record. | Should |

### 5.9 Ask (ASK)

| ID | Requirement | Priority |
|----|-------------|----------|
| ASK-1 | Natural-language question about a claim returns an answer with numbered, verified citations (reuses retrieval and citation verification). | Should |

### 5.10 Domain grounding (DOM)

| ID | Requirement | Priority |
|----|-------------|----------|
| DOM-1 | A glossary in the docs explaining each document type and finding kind in plain language. | Must |
| DOM-2 | Talk to at least one claims professional (adjuster, paralegal or defense attorney) for 15 minutes; record what changed in the product because of it in `docs/domain-notes.md`. | Should |
| DOM-3 | Finding kinds and suggested actions use the terms a defense reviewer uses. | Must |

---

## 6. Evaluation (EVAL) and models (MOD)

| ID | Requirement | Priority |
|----|-------------|----------|
| EVAL-1 | Eval runner (`evals/run.py`) runs the full pipeline on files A, B, C and scores against the answer keys. Runnable locally and as a scheduled job. | Must |
| EVAL-2 | Event matching: same date of service (±1 day), same event type, same page. Report recall, precision and F1. | Must |
| EVAL-3 | Finding matching by kind and key entities; report recall per finding kind. | Must |
| EVAL-4 | Missing-record recall and precision. | Must |
| EVAL-5 | Citation accuracy: share of displayed findings whose cited page actually supports them (by answer key). | Must |
| EVAL-6 | Duplicate rate: share of timeline events that are duplicates (tests EXT-5 and ING-6). | Must |
| EVAL-7 | Cost per file (tokens and dollars), minutes per file, failed pages. | Must |
| EVAL-8 | Regression set built from reviewer rejections; included in every run. | Must |
| EVAL-9 | Results stored per run with the full config (models, prompts version, chunk size, thresholds) and shown on an Evals page with the iteration history table. | Must |
| EVAL-10 | Per-item miss lists so a run shows *what* was missed, not only the score. | Must |
| MOD-1 | Model choice is configuration, not code. | Must |
| MOD-2 | Compare at least two configurations: small model everywhere vs small for classification and a frontier model for extraction and reasoning. | Must |
| MOD-3 | Report a quality, cost and latency table and record the chosen configuration with reasoning. | Must |
| MOD-4 | Unit tests run with a fake model client; no paid calls in CI. | Must |

### Targets (to be confirmed by the first eval run, then tightened)

| Metric | Target |
|--------|--------|
| Event recall | ≥ 0.90 |
| Event precision | ≥ 0.85 |
| Flag recall (planted issues) | ≥ 0.80 |
| Missing-record recall | ≥ 0.90 |
| Citation accuracy of displayed findings | ≥ 0.98 |
| Timeline duplicate rate | ≤ 0.03 |
| Cost per 60-page file | ≤ $1.00 |

---

## 7. API

All under `/api`, JSON, behind CloudFront. Slow operations return `202` with an ID and are polled.

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/claims` | Create a claim |
| POST | `/claims/{id}/batches/upload-url` | Temporary signed upload URL and batch ID |
| POST | `/batches/{id}/ingest` | Start ingest (`Idempotency-Key` supported) |
| GET | `/batches/{id}` | Ingest status and progress |
| GET | `/claims/{id}` | Claim summary and counts |
| GET | `/claims/{id}/documents` | Documents with type, date, author, page range |
| GET | `/claims/{id}/pages/{n}` | Page text, metadata and image URL |
| GET | `/claims/{id}/timeline` | Events with filters |
| GET | `/claims/{id}/missing-records` | Referenced documents not in the file, and those a later batch resolved (with batch and page) |
| POST | `/claims/{id}/ask` | Cited question and answer |
| POST | `/claims/{id}/runs` | Start an agent run (whole claim or one batch) |
| GET | `/runs/{id}` | Status, tokens, cost, counts |
| GET | `/runs/{id}/steps?after=` | Trace steps since the given sequence number |
| POST | `/runs/{id}/cancel` | Cancel a run |
| GET | `/runs/{id}/findings` | Filter by kind and status |
| GET | `/claims/{id}/changes?batch=` | What changed with a batch |
| POST | `/findings/{id}/review` | Accept or reject with reason |
| GET | `/claims/{id}/worklist` | Tasks |
| PATCH | `/tasks/{id}` | Edit owner, due date, status |
| GET, PUT | `/runs/{id}/records-request` | Draft letter |
| GET | `/claims/{id}/audit` | Audit log |
| POST, GET | `/evals/runs` | Start or list eval runs |
| GET | `/evals/runs/{id}` | Metrics and per-item misses |
| GET | `/health` | Database, storage and model provider checks |

Errors: `{ "error": "code", "message": "...", "requestId": "..." }`. Details go to logs, never to the browser.

---

## 8. Data model (Postgres)

```
claims        (id, name, title, claimant, claim_number, adj_number, injury_date, body_parts text[], created_at)
batches       (id, claim_id, label, status, received, pdf_key, first_page, last_page,
               pages_total, pages_done, pages_failed, idempotency_key, created_at)
pages         (id, batch_id, claim_id, n, page_in_batch, text, text_hash, text_source, duplicate_of,
               ocr_conf, ocr_lines jsonb, image_key, document_id, failed_reason)
documents     (id, claim_id, doc_type, author, doc_date, first_page_id, last_page_id)
chunks        (id, page_id, claim_id, doc_type, text, embedding vector)
events        (id, claim_id, page_id, document_id, service_date, provider, event_type,
               body_part, dx, treatment, work_status, provenance, original_event_id,
               quote, span_start, span_end, verified)
doc_refs      (id, claim_id, page_id, ref_type, ref_date, ref_provider, quote, span_start, span_end,
               verified, matched_document_id, matched_page)
runs          (id, claim_id, batch_id, status, tokens, cost_usd, started_at, ended_at, config jsonb)
agent_steps   (id, run_id, seq, tool, input jsonb, output_summary, tokens, ms)
findings      (id, run_id, claim_id, kind, fingerprint, title, rationale, suggested_action,
               citations jsonb, verified, status, supersedes_id, batch_id, resolved_batch_id, created_at)
reviews       (id, finding_id, decision, reason, note, reviewer, at)
tasks         (id, finding_id, claim_id, action, owner, due_date, status)
audit_log     (id, claim_id, actor, action, target_type, target_id, detail jsonb, at)
eval_runs     (id, config jsonb, metrics jsonb, misses jsonb, at)
eval_cases    (id, source, claim_ref, expected jsonb, created_at)
```

---

## 9. Non-functional requirements

### Performance and cost (NFR)
| ID | Requirement |
|----|-------------|
| NFR-1 | 60-page batch ingested in under 3 minutes; 1,200 pages in under 20 minutes (parallel pages). |
| NFR-2 | Agent run on a 60-page claim in under 3 minutes. Timeline and findings views load in under 1 second. |
| NFR-3 | Cost per run is tracked and shown; hard per-run token cap. |
| NFR-4 | Hosted demo idles at under $15 per month (serverless Postgres, no always-on servers). |

### Reliability
| ID | Requirement |
|----|-------------|
| REL-1 | Retries with backoff on model and OCR calls; per-page isolation of failures. |
| REL-2 | All jobs are safe to re-run. |
| REL-3 | Structured logs with request and run IDs; metrics for latency, failures, tokens and cost; alarm when the nightly eval drops below target. |

### Security and privacy (SEC)
| ID | Requirement |
|----|-------------|
| SEC-1 | Synthetic data only; the README states it. |
| SEC-2 | Access code required for any action that costs money; rate limits per IP. |
| SEC-3 | Uploaded files and page images expire after 24 hours in the public demo; the sample claim is preloaded. |
| SEC-4 | Least-privilege IAM; secrets in Secrets Manager; the API is reachable only through CloudFront. |
| SEC-5 | Generic errors to clients; no document text in logs. |

### Accessibility
| ID | Requirement |
|----|-------------|
| A11Y-1 | Keyboard-operable review flow, visible focus, labels on all controls, sufficient contrast in both themes. |

---

## 10. Engineering (ENG)

| ID | Requirement |
|----|-------------|
| ENG-1 | **Stack:** Python 3.12 + FastAPI on Lambda (container image); Step Functions for ingest; Bedrock for models; Textract for OCR; Postgres with pgvector (Neon serverless for the demo); S3; Next.js 15 static export on CloudFront; AWS CDK for infrastructure. |
| ENG-2 | **Local mode:** `docker compose up` runs Postgres with pgvector and the API; the pipeline runs in-process instead of Step Functions behind the same interface. |
| ENG-3 | **Repo layout:** `backend/` (app, pipeline, agent, evals, tests), `frontend/`, `infra/`, `data/` (generator and answer keys), `docs/` (decisions, glossary, domain notes, eval reports). |
| ENG-4 | **Tests:** pytest for services, tools, citation verification, matching, fingerprinting and the eval scorer (fake model client, moto for S3); frontend tests for citation highlighting and review shortcuts. |
| ENG-5 | **CI (GitHub Actions):** lint (ruff, eslint), type check (mypy, tsc), tests, and an eval smoke run on file A with recorded model responses. |
| ENG-6 | **Decision records** in `docs/decisions/`: one short record per major choice (read every page vs top-k search; code-based citation check; pgvector vs Pinecone; Step Functions vs single Lambda; deterministic checks in code; model split). Each states the options, the choice, and the evidence. |
| ENG-7 | **AI coding log** in `docs/ai-coding.md`: where AI tools wrote code, where it was wrong, and how it was caught (tests, evals, review). |
| ENG-8 | Prompts versioned as files; prompt version recorded with every run and eval. |

---

## 11. Deliverables (DEL)

| ID | Deliverable |
|----|-------------|
| DEL-1 | Public GitHub repo with this file, a README, decision records and eval reports. |
| DEL-2 | README sections: what it does (one screenshot), **my contribution**, **the hard technical decision** (code-verified citations, with numbers), **how I knew it worked** (eval table and iteration history), where AI coding helped and where I overrode it, architecture diagram, how to run. |
| DEL-3 | Hosted demo with the sample claim preloaded and an access code for runs. |
| DEL-4 | Two-minute screen recording: upload, run with live trace, click a citation, accept/reject, second batch and "what changed", eval page. |
| DEL-5 | A three-paragraph message to the founder answering the posting's three questions, with links. |

---

## 12. Milestones

| Day | Scope | Done when |
|-----|-------|-----------|
| 1 | Repo, CI, local mode, data model; data generator for file A | `make test` passes in CI; file A PDFs and answer key generated |
| 2 | Files B and C; ingest (extract, OCR, duplicate detection, page images) | All three files ingest locally with page progress |
| 3 | Classification, document grouping, event and reference extraction, citation verification | Timeline for file A with verified citations; first eval numbers for events |
| 4 | Deterministic checks, agent with tools, findings, trace | Full run on file A produces findings of every kind |
| 5 | Reviewer UI, review, audit log, worklist | S1 works end to end in the browser |
| 6 | Repeat review and "what changed"; records request; model comparison; eval iterations | S2 works; eval page shows at least 3 iterations and the model table |
| 7 | Deploy, harden, README, decision records, video | Hosted demo works from a clean browser; DEL-1 to DEL-5 complete |

**If time runs short, cut in this order:** ASK-1, DOC-1 to DOC-3, AGT-8, RET-2, UI-4. Never cut citation verification, evals, or repeat review.

---

## 13. Risks and open questions

| Risk | Mitigation |
|------|------------|
| Bedrock model access or quotas delay work | Request access on day 1; model client is swappable |
| OCR cost or latency on large files | OCR only pages under a text threshold; cache results by page hash |
| Synthetic data too clean to be convincing | DATA-4 messiness requirements; include scanned and handwritten-style pages |
| Answer keys wrong | Generate keys from the same structured facts that render the PDFs (DATA-6) |
| Agent loops or overspends | AGT-6 limits and per-run cost display |
| Scope creep | Section 12 cut order |
