import { KIND_LABEL, STATUS_LABEL, WORK_STATUS_LABEL } from '@/lib/format';
import type { FindingKind, FindingStatus, WorkStatus } from '@/lib/types';

type Tone = 'neutral' | 'accent' | 'ok' | 'warn' | 'bad';
const TONES: Record<Tone, string> = {
  neutral: 'bg-subtle text-secondary border-line',
  accent: 'bg-accent-tint text-[#0B2A99] border-[#C9D6FF]',
  ok: 'bg-ok-tint text-ok border-[#BFE5D0]',
  warn: 'bg-warn-tint text-warn border-[#F5DFA8]',
  bad: 'bg-bad-tint text-bad border-[#F6C7C2]',
};

export function Tag({ tone = 'neutral', children, title }: { tone?: Tone; children: React.ReactNode; title?: string }) {
  return (
    <span title={title} className={`inline-flex items-center gap-1 rounded border px-1.5 py-px text-label font-medium whitespace-nowrap ${TONES[tone]}`}>
      {children}
    </span>
  );
}

const KIND_TONE: Record<FindingKind, Tone> = {
  inconsistency: 'warn',
  work_status_conflict: 'bad',
  treatment_gap: 'neutral',
  prior_injury: 'bad',
  missing_record: 'accent',
  payment_conflict: 'warn',
  qme_record_gap: 'accent',
};
export const KindBadge = ({ kind }: { kind: FindingKind }) => <Tag tone={KIND_TONE[kind]}>{KIND_LABEL[kind]}</Tag>;

const STATUS_TONE: Record<FindingStatus, Tone> = {
  pending: 'neutral', accepted: 'ok', rejected: 'bad', unverified: 'warn', resolved: 'ok',
};
export const StatusBadge = ({ status }: { status: FindingStatus }) => <Tag tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</Tag>;

const WORK_TONE: Record<WorkStatus, Tone> = {
  full_duty: 'ok', modified_duty: 'warn', ttd: 'bad', ps: 'accent', unknown: 'neutral',
};
export const WorkStatusPill = ({ status }: { status: WorkStatus }) => <Tag tone={WORK_TONE[status]}>{WORK_STATUS_LABEL[status]}</Tag>;

/** Small inline icons (stroke only). */
export const CheckIcon = () => (
  <svg aria-hidden="true" viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 8.5l3 3 7-7" /></svg>
);
export const AlertIcon = () => (
  <svg aria-hidden="true" viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M8 2l6.5 11.5h-13z" /><path d="M8 6.5v3.2M8 11.6v.1" /></svg>
);
