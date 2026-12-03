// In-browser stand-in for the backend, built from the synthetic answer key (scripts/build-fixtures.mjs).
// State lives in memory and resets on reload.
import fixtureJson from '@/fixtures/file_a.json';
import type { Api, UploadTarget } from './api';
import { ApiError } from './errors';
import type { AgentStep, Batch, EvalRun, Finding, Fixture, Run } from './types';

const fixture = fixtureJson as unknown as Fixture;
const clone = <T>(v: T): T => structuredClone(v);
const wait = (ms = 250) => new Promise((r) => setTimeout(r, ms));

// ---- Scripted agent run: ~17 steps over ~12 seconds ----

interface ScriptStep extends Omit<AgentStep, 'seq'> { findingId?: string }

const TOOL_STEPS: ScriptStep[] = [
  { tool: 'get_documents', inputSummary: 'claim file_a', outputSummary: '27 documents, 42 pages in 2 batches; 4 duplicate pages linked', tokens: 1840, ms: 220 },
  { tool: 'get_timeline', inputSummary: 'all batches', outputSummary: '32 events, 5 QME summaries linked to their originals', tokens: 3120, ms: 310 },
  { tool: 'find_missing', inputSummary: 'unmatched references', outputSummary: '2 references not matched (X-ray 02/10, UR decision for 03/18 RFA); MRI 03/14 matched in batch 2', tokens: 1460, ms: 180 },
  { tool: 'compare_statements', inputSummary: 'topic: "mechanism of injury"', outputSummary: '3 accounts disagree: lifting (p. 1), pallet jack (p. 2), slip and fall (p. 3)', tokens: 3980, ms: 1840 },
  { tool: 'get_work_status_history', inputSummary: 'all PR-2s and therapy notes', outputSummary: 'TTD from 04/02; therapy note 04/07 reports modified duty (patient reported)', tokens: 2210, ms: 260 },
  { tool: 'get_payments', inputSummary: 'TD payment log', outputSummary: 'TD 04/03 to 05/08/2026; stop reason cites a return to work per PR-2', tokens: 1320, ms: 150 },
  { tool: 'read_page', inputSummary: 'p. 40', outputSummary: 'QME records reviewed list: 9 items, no family medicine records', tokens: 2640, ms: 420 },
];

const findingStep = (f: Finding): ScriptStep => {
  const pages = f.citations.map((c) => `p. ${c.page}`).join(', ');
  return {
    tool: 'create_finding',
    inputSummary: `${f.kind}: ${f.title}`,
    outputSummary: f.verified
      ? `Quotes verified on ${pages}`
      : `Quote not verified (${f.citations[0]?.reason ?? 'no match'}); sent to Needs check`,
    tokens: 900 + f.title.length * 6,
    ms: 140 + f.citations.length * 40,
    findingId: f.id,
  };
};

const SCRIPT: ScriptStep[] = [...TOOL_STEPS, ...fixture.findings.map(findingStep)];
const RUN_SECONDS = 12;
const stepAt = (i: number) => Math.round(((i + 1) / SCRIPT.length) * RUN_SECONDS * 1000);
const COST_PER_TOKEN = 0.000004;

// ---- Mock evals: three iterations that improve ----

const EVALS: EvalRun[] = [
  {
    id: 'ev-001', at: '2026-08-10T16:20:00Z',
    config: { extraction_model: 'small', reasoning_model: 'small', prompt_version: 'v1', threshold: 0.85 },
    metrics: { event_recall: 0.78, event_precision: 0.81, finding_recall: 0.67, missing_recall: 0.67, citation_accuracy: 0.94, duplicate_rate: 0.09, cost_per_file: 0.31, minutes_per_file: 4.2 },
    misses: {
      events: [
        { expected: '04/07/2026 work status (patient reported)', produced: 'Recorded as modified duty, provenance direct', page: 18 },
        { expected: '03/14/2026 lumbar MRI', produced: 'Not extracted (scanned page)', page: 34 },
      ],
      findings: [
        { expected: 'i04 payment conflict', produced: 'Nothing', page: 23 },
        { expected: 'i09 QME record gap', produced: 'Nothing', page: 40 },
        { expected: 'i03 treatment gap (73 days)', produced: 'Gap of 72 days with wrong end date', page: 19 },
      ],
      missing_records: [{ expected: 'UR decision for 03/18/2026 RFA', produced: 'Nothing', page: 15 }],
    },
  },
  {
    id: 'ev-002', at: '2026-08-12T11:05:00Z',
    config: { extraction_model: 'frontier', reasoning_model: 'frontier', prompt_version: 'v2', threshold: 0.9 },
    metrics: { event_recall: 0.86, event_precision: 0.87, finding_recall: 0.78, missing_recall: 1.0, citation_accuracy: 0.97, duplicate_rate: 0.03, cost_per_file: 1.42, minutes_per_file: 3.1 },
    misses: {
      events: [{ expected: '2021-11-03 family medicine visit', produced: 'Nothing (handwritten page)', page: 28 }],
      findings: [{ expected: 'i09 QME record gap', produced: 'Nothing', page: 40 }],
      missing_records: [],
    },
  },
  {
    id: 'ev-003', at: '2026-08-14T09:40:00Z',
    config: { classification_model: 'small', extraction_model: 'frontier', reasoning_model: 'frontier', prompt_version: 'v3', threshold: 0.9 },
    metrics: { event_recall: 0.93, event_precision: 0.9, finding_recall: 0.89, missing_recall: 1.0, citation_accuracy: 0.99, duplicate_rate: 0.0, cost_per_file: 0.74, minutes_per_file: 2.4 },
    misses: {
      events: [{ expected: '2019-07-01 family medicine follow-up', produced: 'Dated 07/07/2019 (OCR)', page: 26 }],
      findings: [{ expected: 'i09 QME record gap', produced: 'Folded into i08 prior injury', page: 40 }],
      missing_records: [],
    },
  },
];

// ---- State ----

const state = {
  findings: new Map(fixture.findings.map((f) => [f.id, clone(f)])),
  runs: new Map<string, { run: Run; started: number }>(),
  uploads: new Map<string, { started: number; label: string }>(),
};
let runCounter = 0;

function runNow(id: string): { run: Run; elapsed: number } {
  const entry = state.runs.get(id);
  if (!entry) throw new ApiError('Run not found', 404, 'not_found');
  const elapsed = Date.now() - entry.started;
  const done = SCRIPT.filter((_, i) => stepAt(i) <= elapsed);
  const tokens = done.reduce((n, s) => n + s.tokens, 0);
  const finished = done.length === SCRIPT.length;
  entry.run = {
    ...entry.run,
    status: finished ? 'done' : 'running',
    endedAt: finished ? new Date(entry.started + stepAt(SCRIPT.length - 1)).toISOString() : null,
    tokens,
    costUsd: Math.round(tokens * COST_PER_TOKEN * 100) / 100,
  };
  return { run: clone(entry.run), elapsed };
}

const UPLOAD_MS = 1500;
const INGEST_MS = 6000;
const INGEST_PAGES = 42;

function mockBatch(batchId: string): Batch {
  const u = state.uploads.get(batchId);
  if (!u) throw new ApiError('Batch not found', 404, 'not_found');
  const fraction = Math.min(1, (Date.now() - u.started) / INGEST_MS);
  const done = Math.floor(fraction * INGEST_PAGES);
  const failed = fraction > 0.6 ? 1 : 0;
  return {
    id: batchId, label: u.label, received: new Date().toISOString().slice(0, 10),
    firstPage: fixture.claim.pagesTotal + 1, lastPage: fixture.claim.pagesTotal + INGEST_PAGES,
    status: fraction >= 1 ? 'done' : 'processing',
    pagesDone: Math.min(done, INGEST_PAGES - failed), pagesFailed: failed, pdfUrl: '',
    failedPages: failed ? [{ page: 26, reason: 'Could not read the page image (corrupt stream)' }] : [],
  };
}

export const mockApi: Api = {
  mode: 'mock',
  async getClaim(id) {
    await wait();
    if (id !== fixture.claim.id) throw new ApiError('Claim not found', 404, 'not_found');
    return { ...clone(fixture.claim), latestRunId: runCounter ? `run-${runCounter}` : null };
  },
  async getDocuments() { await wait(); return clone(fixture.documents); },
  async getPage(_id, n) {
    await wait(120);
    const p = fixture.pages[n - 1];
    if (!p) throw new ApiError('Page not found', 404, 'not_found');
    return clone(p);
  },
  async getTimeline() { await wait(); return clone([...fixture.timeline, ...fixture.summaries]); },
  async getMissingRecords() { await wait(); return clone(fixture.missingRecords); },
  async getChanges(_id, batchId) {
    await wait();
    return clone(fixture.changes.find((c) => c.batchId === batchId) ?? { batchId, new: [], resolved: [], updated: [] });
  },
  async startRun(claimId) {
    await wait(300);
    const id = `run-${++runCounter}`;
    const run: Run = { id, status: 'running', startedAt: new Date().toISOString(), endedAt: null, tokens: 0, costUsd: 0 };
    state.runs.set(id, { run, started: Date.now() });
    void claimId;
    return clone(run);
  },
  async getRun(id) { await wait(80); return runNow(id).run; },
  async getSteps(id, after) {
    await wait(80);
    const { elapsed } = runNow(id);
    return SCRIPT.map((s, i) => ({ s, i })).filter(({ i }) => stepAt(i) <= elapsed && i + 1 > after)
      .map(({ s, i }) => ({ seq: i + 1, tool: s.tool, inputSummary: s.inputSummary, outputSummary: s.outputSummary, tokens: s.tokens, ms: s.ms }));
  },
  async getFindings(id) {
    await wait(150);
    const { elapsed } = runNow(id);
    const created = new Set(SCRIPT.filter((s, i) => s.findingId && stepAt(i) <= elapsed).map((s) => s.findingId));
    return [...state.findings.values()].filter((f) => created.has(f.id)).map(clone);
  },
  async reviewFinding(id, input) {
    await wait(200);
    const f = state.findings.get(id);
    if (!f) throw new ApiError('Finding not found', 404, 'not_found');
    if (input.decision === 'rejected' && !input.reason) throw new ApiError('A rejection needs a reason', 400, 'invalid');
    if (input.reason === 'other' && !input.note?.trim()) throw new ApiError('Add a note for "Other"', 400, 'invalid');
    f.status = input.decision;
  },
  async createUpload(_claimId, file) {
    await wait(200);
    const batchId = `b-upload-${Date.now()}`;
    state.uploads.set(batchId, { started: Infinity, label: file.label });
    return { batchId, url: 'mock://upload' } satisfies UploadTarget;
  },
  async uploadFile(_target, _file, onProgress) {
    const start = Date.now();
    while (Date.now() - start < UPLOAD_MS) {
      onProgress((Date.now() - start) / UPLOAD_MS);
      await wait(100);
    }
    onProgress(1);
  },
  async startIngest(batchId) {
    await wait(200);
    const u = state.uploads.get(batchId);
    if (!u) throw new ApiError('Batch not found', 404, 'not_found');
    if (u.started === Infinity) u.started = Date.now(); // idempotent: a repeat call does not restart
    return mockBatch(batchId);
  },
  async getBatch(batchId) { await wait(100); return mockBatch(batchId); },
  async listEvalRuns() { await wait(); return clone(EVALS); },
  async getEvalRun(id) {
    await wait();
    const r = EVALS.find((e) => e.id === id);
    if (!r) throw new ApiError('Eval run not found', 404, 'not_found');
    return clone(r);
  },
};
