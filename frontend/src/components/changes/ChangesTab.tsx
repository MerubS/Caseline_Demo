'use client';
import { useState } from 'react';
import { api } from '@/lib/api';
import { fmtDate, fmtPage } from '@/lib/format';
import type { Claim, Finding, MissingRecord } from '@/lib/types';
import { useApi } from '@/lib/useApi';
import { KindBadge } from '../ui/Badges';
import { EmptyState, ErrorState, SkeletonRows } from '../ui/States';

interface Props {
  claim: Claim;
  findings: Finding[];
  hasRun: boolean;
  missing: MissingRecord[] | undefined;
  onOpenFinding: (id: string) => void;
}

export function ChangesTab({ claim, findings, hasRun, missing, onOpenFinding }: Props) {
  const [batchId, setBatchId] = useState(claim.batches.at(-1)?.id ?? '');
  const changes = useApi(() => (batchId ? api.getChanges(claim.id, batchId) : null), [claim.id, batchId]);
  const byId = new Map(findings.map((f) => [f.id, f]));
  const isFirst = claim.batches[0]?.id === batchId;

  /** "Lumbar MRI report arrived, p. 34": the missing record whose reference this finding cites. */
  const arrival = (f: Finding) => {
    const m = missing?.find((r) => r.resolvedBy?.batchId === batchId && f.citations.some((c) => c.quote === r.citation.quote));
    return m?.resolvedBy ? m.resolvedBy.page : null;
  };

  const section = (title: string, ids: string[], resolved = false) => (
    <section className="mt-4">
      <h3 className="text-section font-semibold">{title} <span className="tabular text-muted">{ids.length}</span></h3>
      {ids.length === 0 ? (
        <p className="mt-1 text-muted">None.</p>
      ) : (
        <ul className="mt-1.5 flex flex-col gap-1.5">
          {ids.map((id) => {
            const f = byId.get(id);
            const page = f && resolved ? arrival(f) : null;
            return (
              <li key={id} className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-surface px-3 py-2">
                {f ? <KindBadge kind={f.kind} /> : null}
                <a href={`#findings/${encodeURIComponent(id)}`} onClick={(e) => { e.preventDefault(); onOpenFinding(id); }} className="min-w-0 flex-1 text-accent hover:underline">
                  {f?.title ?? `Finding ${id}`}
                </a>
                {page && <span className="text-secondary">Record arrived, <span className="tabular">{fmtPage(page)}</span></span>}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );

  return (
    <div className="p-4">
      <label className="flex items-center gap-2 text-label text-muted">
        Batch
        <select value={batchId} onChange={(e) => setBatchId(e.target.value)} className="h-8 rounded-md border border-line-strong bg-surface px-1.5 text-body text-ink">
          {claim.batches.map((b, i) => <option key={b.id} value={b.id}>Batch {i + 1} · received {fmtDate(b.received)}</option>)}
        </select>
      </label>

      {!hasRun ? (
        <EmptyState title="No review yet">Run first-pass review to see what each batch changed.</EmptyState>
      ) : changes.error ? (
        <ErrorState message="Could not load what changed." onRetry={changes.reload} />
      ) : changes.loading && !changes.data ? (
        <SkeletonRows rows={3} label="Loading changes" />
      ) : changes.data ? (
        <>
          {isFirst && <p className="mt-3 rounded-md border border-line bg-subtle px-3 py-2 text-secondary">This is the first batch. Everything is new.</p>}
          {section('New findings', changes.data.new)}
          {section('Resolved', changes.data.resolved, true)}
          {section('Updated', changes.data.updated)}
        </>
      ) : null}
    </div>
  );
}
