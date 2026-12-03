import type { Batch, DocType, FindingKind, FindingStatus, RejectReason, WorkStatus } from './types';

/** ISO date (YYYY-MM-DD or a full timestamp) to MM/DD/YYYY, without time zone shifts. */
export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  return m ? `${m[2]}/${m[3]}/${m[1]}` : iso;
}

export const fmtPage = (n: number) => `p. ${n}`;

export function fmtMonth(iso: string): string {
  const [y, m] = iso.split('-');
  const name = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
    'October', 'November', 'December'][Number(m) - 1];
  return `${name} ${y}`;
}

export function fmtDuration(ms: number): string {
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(1)} s`;
  return `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
}

export const fmtInt = (n: number) => n.toLocaleString('en-US');
export const fmtUsd = (n: number) => `$${n.toFixed(2)}`;

/** Pages in a batch, or null before ingest has numbered them (the API sends no page range until then). */
export function batchPages(b: Batch): number | null {
  return b.firstPage && b.lastPage ? b.lastPage - b.firstPage + 1 : null;
}

/** The one label for a batch's ingest status, wherever a batch is shown. */
export function batchStatusLabel(b: Batch): string {
  const total = batchPages(b);
  const failed = b.pagesFailed > 0 ? ` · ${fmtInt(b.pagesFailed)} failed` : '';
  switch (b.status) {
    case 'pending': return 'Waiting to read';
    case 'processing': return `Reading ${fmtInt(b.pagesDone + b.pagesFailed)}${total ? ` of ${fmtInt(total)}` : ''} pages${failed}`;
    case 'done': return `Ready${failed}`;
    case 'failed': return `Could not be read${failed}`;
  }
}

export const KIND_LABEL: Record<FindingKind, string> = {
  inconsistency: 'Inconsistency',
  work_status_conflict: 'Work status conflict',
  treatment_gap: 'Treatment gap',
  prior_injury: 'Prior injury',
  missing_record: 'Missing record',
  payment_conflict: 'Payment conflict',
  qme_record_gap: 'QME record gap',
};

export const STATUS_LABEL: Record<FindingStatus, string> = {
  pending: 'Needs review',
  accepted: 'Accepted',
  rejected: 'Rejected',
  unverified: 'Needs check',
  resolved: 'Resolved',
};

export const WORK_STATUS_LABEL: Record<WorkStatus, string> = {
  full_duty: 'Full duty',
  modified_duty: 'Modified duty',
  ttd: 'TTD',
  ps: 'P&S',
  unknown: 'Unknown',
};

export const DOC_TYPE_LABEL: Record<DocType, string> = {
  dwc1: 'DWC-1 claim form',
  employer_report: "Employer's report (5020)",
  doctor_first_report: "Doctor's first report (5021)",
  pr2: 'PR-2',
  pr4: 'PR-4',
  rfa: 'Request for authorization',
  ur_decision: 'UR decision',
  imaging_report: 'Imaging report',
  pt_note: 'Physical therapy note',
  office_visit: 'Office visit',
  qme_report: 'QME report',
  bill: 'Bill',
  eor: 'Explanation of review',
  payment_log: 'Payment log',
  custodian_declaration: 'Custodian declaration',
  letter: 'Letter',
  other: 'Other',
};

export const EVENT_TYPE_LABEL: Record<string, string> = {
  injury: 'Injury',
  visit: 'Visit',
  imaging: 'Imaging',
  therapy: 'Therapy',
  procedure: 'Procedure',
  work_status: 'Work status',
  treatment_request: 'Treatment request',
  ur_decision: 'UR decision',
  evaluation: 'Evaluation',
  payment: 'Payment',
  billing: 'Billing',
};

export const REJECT_REASONS: { value: RejectReason; label: string }[] = [
  { value: 'wrong_date', label: 'Wrong date' },
  { value: 'not_supported', label: 'Not supported' },
  { value: 'duplicate', label: 'Duplicate' },
  { value: 'not_relevant', label: 'Not relevant' },
  { value: 'other', label: 'Other' },
];
