-- First Pass schema (REQUIREMENTS.md section 8). Postgres 16 + pgvector.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS claims (
  id           text PRIMARY KEY,
  name         text NOT NULL,
  injury_date  date,
  created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS batches (
  id            text PRIMARY KEY,
  claim_id      text NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  label         text NOT NULL,
  status        text NOT NULL DEFAULT 'pending',  -- pending | processing | done | failed
  pages_total   int  NOT NULL DEFAULT 0,
  pages_done    int  NOT NULL DEFAULT 0,
  pages_failed  int  NOT NULL DEFAULT 0,
  idempotency_key text UNIQUE,
  created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS documents (
  id             text PRIMARY KEY,
  claim_id       text NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  batch_id       text NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
  doc_type       text NOT NULL,
  author         text,
  doc_date       date,
  first_page     int NOT NULL,
  last_page      int NOT NULL
);

CREATE TABLE IF NOT EXISTS pages (
  id            text PRIMARY KEY,
  batch_id      text NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
  claim_id      text NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  n             int  NOT NULL,             -- page number within the claim, across batches
  text          text NOT NULL DEFAULT '',
  text_hash     text,
  duplicate_of  text REFERENCES pages(id),
  ocr_conf      real,
  image_key     text,
  document_id   text REFERENCES documents(id),
  failed_reason text,
  UNIQUE (claim_id, n)
);
-- OCR (ING-4): where the text came from, and Textract's lines [{text, confidence, bbox}] for highlighting scans.
-- ALTER so databases created before these columns pick them up; safe to run again.
ALTER TABLE pages ADD COLUMN IF NOT EXISTS text_source text;  -- text_layer | ocr | failed
ALTER TABLE pages ADD COLUMN IF NOT EXISTS ocr_lines jsonb;
CREATE INDEX IF NOT EXISTS pages_hash ON pages (claim_id, text_hash);

CREATE TABLE IF NOT EXISTS chunks (
  id         bigserial PRIMARY KEY,
  page_id    text NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
  claim_id   text NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  doc_type   text,
  text       text NOT NULL,
  tsv        tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
  embedding  vector(1024)
);
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS events (
  id                text PRIMARY KEY,
  claim_id          text NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  page_id           text NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
  document_id       text REFERENCES documents(id),
  service_date      date,
  provider          text,
  event_type        text NOT NULL,
  body_part         text,
  dx                text,
  treatment         text,
  work_status       text,
  restrictions      text,
  summary           text NOT NULL,
  provenance        text NOT NULL DEFAULT 'direct',  -- direct | summarized | reported
  original_event_id text REFERENCES events(id),
  quote             text NOT NULL,
  span_start        int,
  span_end          int,
  verified          boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS events_timeline ON events (claim_id, service_date);

CREATE TABLE IF NOT EXISTS doc_refs (
  id                   text PRIMARY KEY,
  claim_id             text NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  page_id              text NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
  ref_type             text NOT NULL,
  ref_date             date,
  ref_provider         text,
  quote                text NOT NULL,
  matched_document_id  text REFERENCES documents(id)
);

CREATE TABLE IF NOT EXISTS runs (
  id          text PRIMARY KEY,
  claim_id    text NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  batch_id    text REFERENCES batches(id),
  status      text NOT NULL DEFAULT 'running',  -- running | done | limited | failed | cancelled
  tokens      int  NOT NULL DEFAULT 0,
  cost_usd    numeric(10,4) NOT NULL DEFAULT 0,
  config      jsonb NOT NULL DEFAULT '{}',
  started_at  timestamptz NOT NULL DEFAULT now(),
  ended_at    timestamptz
);

CREATE TABLE IF NOT EXISTS agent_steps (
  id              bigserial PRIMARY KEY,
  run_id          text NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  seq             int  NOT NULL,
  tool            text NOT NULL,
  input           jsonb NOT NULL DEFAULT '{}',
  output_summary  text,
  tokens          int NOT NULL DEFAULT 0,
  ms              int NOT NULL DEFAULT 0,
  UNIQUE (run_id, seq)
);

CREATE TABLE IF NOT EXISTS findings (
  id               text PRIMARY KEY,
  run_id           text NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  claim_id         text NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  kind             text NOT NULL,
  fingerprint      text NOT NULL,
  title            text NOT NULL,
  rationale        text NOT NULL,
  suggested_action text,
  citations        jsonb NOT NULL,
  verified         boolean NOT NULL DEFAULT false,
  status           text NOT NULL DEFAULT 'pending',  -- pending | accepted | rejected | unverified | resolved
  supersedes_id    text REFERENCES findings(id)
);
CREATE INDEX IF NOT EXISTS findings_fingerprint ON findings (claim_id, fingerprint);

CREATE TABLE IF NOT EXISTS reviews (
  id          bigserial PRIMARY KEY,
  finding_id  text NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
  decision    text NOT NULL,  -- accepted | rejected
  reason      text,
  note        text,
  reviewer    text NOT NULL,
  at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS tasks (
  id          bigserial PRIMARY KEY,
  finding_id  text NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
  claim_id    text NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  action      text NOT NULL,
  owner       text,
  due_date    date,
  status      text NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS audit_log (
  id           bigserial PRIMARY KEY,
  claim_id     text REFERENCES claims(id) ON DELETE CASCADE,
  actor        text NOT NULL,
  action       text NOT NULL,
  target_type  text,
  target_id    text,
  detail       jsonb NOT NULL DEFAULT '{}',
  at           timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS eval_runs (
  id       bigserial PRIMARY KEY,
  config   jsonb NOT NULL,
  metrics  jsonb NOT NULL,
  misses   jsonb NOT NULL DEFAULT '{}',
  at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS eval_cases (
  id          bigserial PRIMARY KEY,
  source      text NOT NULL,  -- answer_key | review
  claim_ref   text NOT NULL,
  expected    jsonb NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------------------------
-- Columns and indexes added after the first schema. ADD COLUMN IF NOT EXISTS keeps this file safe to
-- run on a database created by an earlier version, and safe to run twice.

-- What the reviewer UI shows in the claim header (frontend Claim type).
ALTER TABLE claims ADD COLUMN IF NOT EXISTS title text;
ALTER TABLE claims ADD COLUMN IF NOT EXISTS claimant text;
ALTER TABLE claims ADD COLUMN IF NOT EXISTS claim_number text;
ALTER TABLE claims ADD COLUMN IF NOT EXISTS adj_number text;
ALTER TABLE claims ADD COLUMN IF NOT EXISTS body_parts text[] NOT NULL DEFAULT '{}';

ALTER TABLE batches ADD COLUMN IF NOT EXISTS received date;
ALTER TABLE batches ADD COLUMN IF NOT EXISTS pdf_key text;      -- where the batch PDF is stored
ALTER TABLE batches ADD COLUMN IF NOT EXISTS first_page int;    -- claim-level page range
ALTER TABLE batches ADD COLUMN IF NOT EXISTS last_page int;

ALTER TABLE pages ADD COLUMN IF NOT EXISTS page_in_batch int;

-- The batch whose run first raised the finding, and the batch whose records resolved it (what changed).
ALTER TABLE findings ADD COLUMN IF NOT EXISTS batch_id text REFERENCES batches(id);
ALTER TABLE findings ADD COLUMN IF NOT EXISTS resolved_batch_id text REFERENCES batches(id);
ALTER TABLE findings ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();

-- First page of the matched document ("Arrived in Batch 2, p. 34"), and the quote's verification.
ALTER TABLE doc_refs ADD COLUMN IF NOT EXISTS matched_page int;
ALTER TABLE doc_refs ADD COLUMN IF NOT EXISTS span_start int;
ALTER TABLE doc_refs ADD COLUMN IF NOT EXISTS span_end int;
ALTER TABLE doc_refs ADD COLUMN IF NOT EXISTS verified boolean NOT NULL DEFAULT false;

-- Hot paths
CREATE INDEX IF NOT EXISTS events_claim_provenance_date ON events (claim_id, provenance, service_date);
CREATE INDEX IF NOT EXISTS findings_run_status ON findings (run_id, status);
CREATE INDEX IF NOT EXISTS agent_steps_run_seq ON agent_steps (run_id, seq);
CREATE INDEX IF NOT EXISTS doc_refs_unmatched ON doc_refs (claim_id) WHERE matched_document_id IS NULL;
CREATE INDEX IF NOT EXISTS findings_claim_batch ON findings (claim_id, batch_id);

-- Ingest (ING-7, ING-8): current stage and per-batch statistics.
ALTER TABLE batches ADD COLUMN IF NOT EXISTS stage text;
ALTER TABLE batches ADD COLUMN IF NOT EXISTS stats jsonb;
-- A run of rescanned duplicate pages is a document pointing at the original's document (ING-6).
ALTER TABLE documents ADD COLUMN IF NOT EXISTS duplicate_of_document_id text REFERENCES documents(id);
ALTER TABLE documents ADD COLUMN IF NOT EXISTS author_facility text;
-- Why a quote did not verify, and the date of the record a summarized event summarizes.
ALTER TABLE events ADD COLUMN IF NOT EXISTS verify_reason text;
ALTER TABLE events ADD COLUMN IF NOT EXISTS summarized_date date;
ALTER TABLE doc_refs ADD COLUMN IF NOT EXISTS verify_reason text;
CREATE INDEX IF NOT EXISTS events_page ON events (page_id);
CREATE INDEX IF NOT EXISTS doc_refs_page ON doc_refs (page_id);
CREATE INDEX IF NOT EXISTS chunks_page ON chunks (page_id);
-- Repeat review (INC-1): who raised a finding. Rule-based findings are resolved by the rules; agent findings by the agent.
ALTER TABLE findings ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'rules';
