import { fmtDate } from '@/lib/format';
import type { Batch, Claim } from '@/lib/types';
import { Tag } from './ui/Badges';
import { Button } from './ui/Button';

const BATCH_TONE: Record<Batch['status'], 'ok' | 'accent' | 'neutral' | 'bad'> = {
  done: 'ok', processing: 'accent', pending: 'neutral', failed: 'bad',
};
const BATCH_STATUS: Record<Batch['status'], string> = {
  done: 'Read', processing: 'Reading', pending: 'Waiting', failed: 'Failed',
};

interface Props { claim: Claim; running: boolean; onAddRecords: () => void; onRun: () => void }

export function ClaimHeader({ claim, running, onAddRecords, onRun }: Props) {
  const meta: [string, string][] = [
    ['Claimant', claim.claimant],
    ['Claim no.', claim.claimNumber],
    ['ADJ no.', claim.adjNumber],
    ['Date of injury', fmtDate(claim.injuryDate)],
    ['Body part', claim.bodyParts.join(', ')],
  ];
  return (
    <div className="border-b border-line bg-surface px-4 py-3">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
        <div className="min-w-0 flex-1">
          <h1 className="text-title font-semibold">{claim.title}</h1>
          <dl className="mt-1 flex flex-wrap gap-x-5 gap-y-1">
            {meta.map(([k, v]) => (
              <div key={k} className="flex gap-1.5">
                <dt className="text-muted">{k}</dt>
                <dd className="tabular">{v}</dd>
              </div>
            ))}
          </dl>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button onClick={onAddRecords}>Add records</Button>
          <Button variant="primary" onClick={onRun} disabled={running} aria-busy={running}>
            {running ? 'Review running…' : 'Run first-pass review'}
          </Button>
        </div>
      </div>
      <ul className="mt-2 flex flex-wrap gap-2" aria-label="Batches">
        {claim.batches.map((b, i) => {
          const pages = b.lastPage - b.firstPage + 1;
          return (
            <li key={b.id} title={b.label} className="flex items-center gap-2 rounded-md border border-line bg-subtle px-2 py-1 tabular">
              <span>Batch {i + 1} · {pages} pages · received {fmtDate(b.received)}</span>
              <Tag tone={BATCH_TONE[b.status]}>
                {b.status === 'processing' ? `${BATCH_STATUS[b.status]} ${b.pagesDone} of ${pages}` : BATCH_STATUS[b.status]}
                {b.pagesFailed > 0 && ` · ${b.pagesFailed} failed`}
              </Tag>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
