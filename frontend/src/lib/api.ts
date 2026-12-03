// The only module that talks to the network. Components use `api` (or useApi) and never call fetch.
import type {
  AgentStep, Batch, Changes, Claim, DocumentInfo, EvalRun, Finding, MissingRecord, PageInfo,
  ReviewInput, Run, TimelineEvent,
} from './types';
import { ApiError } from './errors';
import { mockApi } from './mockApi';

export { ApiError };

export interface UploadTarget {
  batchId: string;
  url: string;
  /** Present for a presigned S3 POST; absent means PUT the file body to `url`. */
  fields?: Record<string, string>;
}

export interface Api {
  mode: 'mock' | 'http';
  getClaim(claimId: string): Promise<Claim>;
  getDocuments(claimId: string): Promise<DocumentInfo[]>;
  getPage(claimId: string, n: number): Promise<PageInfo>;
  getTimeline(claimId: string): Promise<TimelineEvent[]>;
  getMissingRecords(claimId: string): Promise<MissingRecord[]>;
  getChanges(claimId: string, batchId: string): Promise<Changes>;
  startRun(claimId: string, batchId?: string): Promise<Run>;
  getRun(runId: string): Promise<Run>;
  getSteps(runId: string, after: number): Promise<AgentStep[]>;
  getFindings(runId: string): Promise<Finding[]>;
  reviewFinding(findingId: string, input: ReviewInput): Promise<void>;
  createUpload(claimId: string, file: { name: string; size: number; label: string }): Promise<UploadTarget>;
  uploadFile(target: UploadTarget, file: File, onProgress: (fraction: number) => void): Promise<void>;
  startIngest(batchId: string, idempotencyKey: string): Promise<Batch>;
  getBatch(batchId: string): Promise<Batch>;
  listEvalRuns(): Promise<EvalRun[]>;
  getEvalRun(id: string): Promise<EvalRun>;
}


/** The backend's /api root. Set NEXT_PUBLIC_API_BASE=/api where the site and the API share an origin (CloudFront). */
const BASE = (process.env.NEXT_PUBLIC_API_BASE || 'http://localhost:8000/api').replace(/\/+$/, '');

/** The API returns links as /api/... paths; make them point at BASE. */
export const apiUrl = (path: string, base = BASE) => (path.startsWith('/api/') ? base + path.slice(4) : path);
const withPdfUrl = (b: Batch): Batch => ({ ...b, pdfUrl: b.pdfUrl && apiUrl(b.pdfUrl) });

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...init.headers },
    });
  } catch {
    throw new ApiError('Could not reach the server. Check your connection and try again.', 0);
  }
  if (!res.ok) {
    // Backend errors are { error, message, requestId } (REQUIREMENTS.md section 7).
    const body = await res.json().catch(() => null) as { error?: string; message?: string } | null;
    throw new ApiError(body?.message ?? `Request failed (${res.status})`, res.status, body?.error);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

const post = <T>(path: string, body?: unknown, headers?: Record<string, string>) =>
  request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body), headers });
const enc = encodeURIComponent;

export const httpApi: Api = {
  mode: 'http',
  getClaim: (id) => request<Claim>(`/claims/${enc(id)}`).then((c) => ({ ...c, batches: c.batches.map(withPdfUrl) })),
  getDocuments: (id) => request(`/claims/${enc(id)}/documents`),
  getPage: (id, n) => request(`/claims/${enc(id)}/pages/${n}`),
  // Summaries (a QME's record review) come too; the timeline nests them under their originals.
  getTimeline: (id) => request(`/claims/${enc(id)}/timeline?includeSummarized=true`),
  // Not in REQUIREMENTS.md section 7 yet; see frontend/README.md.
  getMissingRecords: (id) => request(`/claims/${enc(id)}/missing-records`),
  getChanges: (id, batch) => request(`/claims/${enc(id)}/changes?batch=${enc(batch)}`),
  startRun: (id, batchId) => post(`/claims/${enc(id)}/runs`, batchId ? { batchId } : {}),
  getRun: (id) => request(`/runs/${enc(id)}`),
  getSteps: (id, after) => request(`/runs/${enc(id)}/steps?after=${after}`),
  getFindings: (id) => request(`/runs/${enc(id)}/findings`),
  reviewFinding: (id, input) => post(`/findings/${enc(id)}/review`, input),
  createUpload: (id, f) => post(`/claims/${enc(id)}/batches/upload-url`, { filename: f.name, size: f.size, label: f.label }),
  uploadFile: (target, file, onProgress) =>
    new Promise<void>((resolve, reject) => {
      // XMLHttpRequest because fetch has no upload progress events.
      const xhr = new XMLHttpRequest();
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
      xhr.onload = () => (xhr.status >= 200 && xhr.status < 300
        ? resolve()
        : reject(new ApiError(`Upload failed (${xhr.status})`, xhr.status)));
      xhr.onerror = () => reject(new ApiError('Upload failed. Check your connection and try again.', 0));
      if (target.fields) {
        const form = new FormData();
        for (const [k, v] of Object.entries(target.fields)) form.append(k, v);
        form.append('file', file);
        xhr.open('POST', target.url);
        xhr.send(form);
      } else {
        xhr.open('PUT', target.url);
        xhr.setRequestHeader('Content-Type', 'application/pdf');
        xhr.send(file);
      }
    }),
  startIngest: (batchId, key) => post(`/batches/${enc(batchId)}/ingest`, undefined, { 'Idempotency-Key': key }),
  getBatch: (batchId) => request<Batch>(`/batches/${enc(batchId)}`).then(withPdfUrl),
  listEvalRuns: () => request('/evals/runs'),
  getEvalRun: (id) => request(`/evals/runs/${enc(id)}`),
};

export const api: Api = process.env.NEXT_PUBLIC_API_MODE === 'http' ? httpApi : mockApi;
