'use client';
import { DOC_TYPE_LABEL, fmtDate, fmtPage } from '@/lib/format';
import type { Batch, Citation, MissingRecord } from '@/lib/types';
import { Tag } from '../ui/Badges';
import { EmptyState, ErrorState, SkeletonRows } from '../ui/States';

interface Props {
  records: MissingRecord[] | undefined;
  batches: Batch[];
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onOpen: (c: Citation) => void;
  onOpenPage: (page: number) => void;
}

const DESCRIBE: Partial<Record<MissingRecord['refType'], string>> = {
  imaging_report: 'Imaging report',
  ur_decision: 'Utilization review decision',
};

export function MissingTab({ records, batches, loading, error, onRetry, onOpen, onOpenPage }: Props) {
  if (error) return <ErrorState message={error} onRetry={onRetry} />;
  if (loading && !records) return <SkeletonRows rows={3} label="Loading missing records" />;
  if (!records?.length) return <EmptyState title="No missing records">Every document the file refers to is in the file.</EmptyState>;

  const batchNo = (id: string) => batches.findIndex((b) => b.id === id) + 1;
  const open = records.filter((r) => !r.resolvedBy).length;

  return (
    <div className="p-4">
      <p className="mb-2 text-secondary">
        Documents the file refers to that are not in it. <span className="tabular">{open}</span> still missing.
      </p>
      <ul className="flex flex-col gap-2">
        {records.map((r) => (
          <li key={r.id} className="rounded-md border border-line bg-surface p-3">
            <div className="flex flex-wrap items-start gap-2">
              <div className="min-w-0 flex-1">
                <p className="font-semibold">{DESCRIBE[r.refType] ?? DOC_TYPE_LABEL[r.refType]}</p>
                <p className="text-secondary">
                  <span className="tabular">{fmtDate(r.refDate)}</span>
                  {r.provider && <> · {r.provider}</>}
                </p>
              </div>
              {r.resolvedBy ? (
                <Tag tone="ok">
                  Arrived in Batch {batchNo(r.resolvedBy.batchId)},{' '}
                  <button type="button" className="tabular underline-offset-2 hover:underline" onClick={() => onOpenPage(r.resolvedBy!.page)}>{fmtPage(r.resolvedBy.page)}</button>
                </Tag>
              ) : (
                <Tag tone="bad">Missing</Tag>
              )}
            </div>
            <p className="mt-1.5 line-clamp-2 text-secondary">“{r.citation.quote}”</p>
            <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-label text-muted">
              Referenced on
              <button
                type="button"
                onClick={() => onOpen(r.citation)}
                title={r.citation.quote}
                className="inline-flex min-h-8 items-center rounded-md border border-line-strong bg-surface px-2 font-medium tabular text-accent hover:bg-accent-tint"
              >
                {fmtPage(r.citation.page)}
              </button>
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}
