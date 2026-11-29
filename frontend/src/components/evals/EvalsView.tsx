'use client';
import { useState } from 'react';
import { api } from '@/lib/api';
import { fmtDate, fmtPage, fmtUsd } from '@/lib/format';
import type { EvalRun } from '@/lib/types';
import { useApi } from '@/lib/useApi';
import { Tag } from '../ui/Badges';
import { EmptyState, ErrorState, SkeletonRows } from '../ui/States';

/** Targets from REQUIREMENTS.md section 6. */
const COLUMNS: { key: string; label: string; target?: { op: '>=' | '<='; value: number }; fmt: (n: number) => string }[] = [
  { key: 'event_recall', label: 'Event recall', target: { op: '>=', value: 0.9 }, fmt: (n) => n.toFixed(2) },
  { key: 'event_precision', label: 'Event precision', target: { op: '>=', value: 0.85 }, fmt: (n) => n.toFixed(2) },
  { key: 'finding_recall', label: 'Finding recall', target: { op: '>=', value: 0.8 }, fmt: (n) => n.toFixed(2) },
  { key: 'missing_recall', label: 'Missing-record recall', target: { op: '>=', value: 0.9 }, fmt: (n) => n.toFixed(2) },
  { key: 'citation_accuracy', label: 'Citation accuracy', target: { op: '>=', value: 0.98 }, fmt: (n) => n.toFixed(2) },
  { key: 'duplicate_rate', label: 'Duplicate rate', target: { op: '<=', value: 0.03 }, fmt: (n) => n.toFixed(2) },
  { key: 'cost_per_file', label: 'Cost per file', target: { op: '<=', value: 1.0 }, fmt: fmtUsd },
  { key: 'minutes_per_file', label: 'Minutes per file', fmt: (n) => n.toFixed(1) },
];

const meets = (n: number, t: { op: '>=' | '<='; value: number }) => (t.op === '>=' ? n >= t.value : n <= t.value);

function configSummary(c: Record<string, unknown>): string {
  const models = Object.entries(c).filter(([k]) => k.endsWith('_model')).map(([k, v]) => `${k.replace('_model', '')}: ${String(v)}`);
  const parts = [models.join(', ')];
  if (c.prompt_version) parts.push(`prompts ${String(c.prompt_version)}`);
  if (c.threshold !== undefined) parts.push(`threshold ${String(c.threshold)}`);
  return parts.filter(Boolean).join(' · ');
}

interface Miss { expected?: unknown; produced?: unknown; page?: unknown }

function Misses({ run }: { run: EvalRun }) {
  const detail = useApi(() => api.getEvalRun(run.id), [run.id]);
  if (detail.error) return <ErrorState message="Could not load the misses for this run." onRetry={detail.reload} />;
  if (!detail.data) return <SkeletonRows rows={2} label="Loading misses" />;
  const groups = Object.entries(detail.data.misses);
  const total = groups.reduce((n, [, l]) => n + l.length, 0);
  return (
    <section aria-labelledby="misses-title" className="mt-4 rounded-md border border-line bg-surface p-4">
      <h2 id="misses-title" className="text-section font-semibold">
        Misses for the run of {fmtDate(run.at)} <span className="tabular text-muted">{total}</span>
      </h2>
      {groups.map(([group, list]) => (
        <div key={group} className="mt-3">
          <h3 className="text-label font-semibold text-secondary">{group.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())} <span className="tabular">{list.length}</span></h3>
          {list.length === 0 ? <p className="text-muted">None.</p> : (
            <table className="mt-1 w-full table-fixed border-collapse">
              <thead>
                <tr className="border-b border-line-strong text-left text-label text-muted">
                  <th scope="col" className="py-1 font-medium">Expected</th>
                  <th scope="col" className="py-1 font-medium">What was produced</th>
                  <th scope="col" className="w-16 py-1 text-right font-medium">Page</th>
                </tr>
              </thead>
              <tbody>
                {(list as Miss[]).map((m, i) => (
                  <tr key={i} className="border-b border-line align-top">
                    <td className="py-1.5 pr-2">{String(m.expected ?? '—')}</td>
                    <td className="py-1.5 pr-2 text-secondary">{String(m.produced ?? '—')}</td>
                    <td className="py-1.5 text-right tabular">{typeof m.page === 'number' ? fmtPage(m.page) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      ))}
    </section>
  );
}

export function EvalsView() {
  const runs = useApi(() => api.listEvalRuns(), []);
  const [selected, setSelected] = useState<string | null>(null);
  const list = runs.data ?? [];
  const sel = list.find((r) => r.id === selected) ?? null;

  return (
    <main className="mx-auto max-w-[1200px] p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="text-title font-semibold">Evals</h1>
        {api.mode === 'mock' && <Tag tone="warn">Sample numbers</Tag>}
      </div>
      <p className="mt-1 text-secondary">
        Each run scores the full pipeline against the hand-built answer keys. Highlighted cells meet the targets in REQUIREMENTS.md section 6.
      </p>

      {runs.error ? (
        <ErrorState message="Could not load eval runs." onRetry={runs.reload} />
      ) : runs.loading && !runs.data ? (
        <SkeletonRows rows={3} label="Loading eval runs" />
      ) : !list.length ? (
        <EmptyState title="No eval runs yet">Run evals/run.py to record the first iteration.</EmptyState>
      ) : (
        <div className="mt-3 overflow-x-auto rounded-md border border-line bg-surface">
          <table className="w-full border-collapse text-body">
            <caption className="sr-only">Iteration history. Select a run to see what it missed.</caption>
            <thead>
              <tr className="border-b border-line-strong bg-subtle text-left text-label text-muted">
                <th scope="col" className="px-3 py-2 font-medium">Run date</th>
                <th scope="col" className="px-3 py-2 font-medium">Config</th>
                {COLUMNS.map((c) => (
                  <th key={c.key} scope="col" className="px-3 py-2 text-right font-medium">
                    {c.label}
                    {c.target && <span className="block font-normal tabular">target {c.target.op === '>=' ? '≥' : '≤'} {c.fmt(c.target.value)}</span>}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {list.map((r) => (
                <tr key={r.id} className={`border-b border-line ${selected === r.id ? 'bg-accent-tint' : ''}`}>
                  <td className="px-3 py-2 whitespace-nowrap">
                    <button type="button" aria-pressed={selected === r.id} onClick={() => setSelected(r.id)} className="min-h-8 font-medium text-accent tabular hover:underline">
                      {fmtDate(r.at)}
                    </button>
                  </td>
                  <td className="px-3 py-2 text-secondary">{configSummary(r.config)}</td>
                  {COLUMNS.map((c) => {
                    const v = r.metrics[c.key];
                    const ok = v !== undefined && c.target && meets(v, c.target);
                    return (
                      <td key={c.key} className={`px-3 py-2 text-right tabular ${ok ? 'bg-ok-tint font-medium text-ok' : ''}`}>
                        {v === undefined ? '—' : c.fmt(v)}
                        {ok && <span className="sr-only"> (meets target)</span>}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list.length > 0 && (
        <p className="mt-2 flex items-center gap-2 text-label text-muted">
          <span className="inline-block rounded border border-[#BFE5D0] bg-ok-tint px-1.5 font-medium text-ok">0.93</span> Meets target
        </p>
      )}

      {sel ? <Misses run={sel} /> : list.length > 0 && <p className="mt-3 text-secondary">Select a run date to see what it missed.</p>}
    </main>
  );
}
