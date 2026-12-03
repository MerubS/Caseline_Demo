// Shapes the backend returns (backend/firstpass/models.py, REQUIREMENTS.md section 7).

export type DocType =
  | 'dwc1' | 'employer_report' | 'doctor_first_report' | 'pr2' | 'pr4' | 'rfa' | 'ur_decision'
  | 'imaging_report' | 'pt_note' | 'office_visit' | 'qme_report' | 'bill' | 'eor' | 'payment_log'
  | 'custodian_declaration' | 'letter' | 'other';
export type WorkStatus = 'full_duty' | 'modified_duty' | 'ttd' | 'ps' | 'unknown';
export type Provenance = 'direct' | 'summarized' | 'reported';
export type FindingKind =
  | 'inconsistency' | 'work_status_conflict' | 'treatment_gap' | 'prior_injury'
  | 'missing_record' | 'payment_conflict' | 'qme_record_gap';
export type FindingStatus = 'pending' | 'accepted' | 'rejected' | 'unverified' | 'resolved';

export interface Claim {
  id: string; title: string; claimant: string; claimNumber: string; adjNumber: string;
  injuryDate: string; bodyParts: string[]; batches: Batch[]; pagesTotal: number;
  /** The most recent run of any type, or null before the first run. */
  latestRunId: string | null;
}
export interface Batch {
  id: string; label: string; received: string; firstPage: number; lastPage: number;
  status: 'pending' | 'processing' | 'done' | 'failed'; pagesDone: number; pagesFailed: number;
  pdfUrl: string;
  /** Assumption: ING-3 says failed pages are listed with a reason; not in models.py yet. */
  failedPages?: { page: number; reason: string }[];
}
export interface DocumentInfo {
  id: string; batchId: string; docType: DocType; date: string; author: string;
  firstPage: number; lastPage: number; duplicateOf: string | null;
}
export interface PageInfo {
  n: number; batchId: string; pageInBatch: number; documentId: string | null; text: string; scanned: boolean;
}
export interface Citation {
  page: number; quote: string; spanStart: number | null; spanEnd: number | null;
  verified: boolean; reason?: string;
}
export interface TimelineEvent {
  id: string; date: string; type: string; provider: string | null; workStatus: WorkStatus | null;
  summary: string; provenance: Provenance; page: number; quote: string; originalEventId?: string;
}
export interface Finding {
  id: string; kind: FindingKind; title: string; rationale: string; suggestedAction: string;
  citations: Citation[]; verified: boolean; status: FindingStatus; batchId: string;
}
export interface MissingRecord {
  id: string; refType: DocType; refDate: string | null; provider: string | null; citation: Citation;
  resolvedBy: { documentId: string; page: number; batchId: string } | null;
}
export interface Changes { batchId: string; new: string[]; resolved: string[]; updated: string[]; }
export interface Run {
  id: string; status: 'running' | 'done' | 'limited' | 'failed' | 'cancelled';
  startedAt: string; endedAt: string | null; tokens: number; costUsd: number;
}
export interface AgentStep {
  seq: number; tool: string; inputSummary: string; outputSummary: string; tokens: number; ms: number;
}
export interface EvalRun {
  id: string; at: string; config: Record<string, unknown>; metrics: Record<string, number>;
  misses: Record<string, unknown[]>;
}

export type RejectReason = 'wrong_date' | 'not_supported' | 'duplicate' | 'not_relevant' | 'other';
export interface ReviewInput { decision: 'accepted' | 'rejected'; reason?: RejectReason; note?: string; }

/** Everything the mock needs, produced by scripts/build-fixtures.mjs. */
export interface Fixture {
  claim: Claim;
  documents: DocumentInfo[];
  pages: PageInfo[];
  timeline: TimelineEvent[];
  summaries: TimelineEvent[];
  findings: Finding[];
  missingRecords: MissingRecord[];
  changes: Changes[];
}
