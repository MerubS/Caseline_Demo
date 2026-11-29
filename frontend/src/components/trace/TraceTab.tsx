'use client';
import { useEffect, useRef, useState } from 'react';
import { fmtDuration, fmtInt, fmtUsd } from '@/lib/format';
import type { AgentStep, Run } from '@/lib/types';
import { Tag } from '../ui/Badges';
import { EmptyState, ErrorState } from '../ui/States';

const STATUS: Record<Run['status'], { label: string; tone: 'accent' | 'ok' | 'warn' | 'bad' | 'neutral' }> = {
  running: { label: 'Running', tone: 'accent' },
  done: { label: 'Done', tone: 'ok' },
  limited: { label: 'Stopped at limit', tone: 'warn' },
  failed: { label: 'Failed', tone: 'bad' },
  cancelled: { label: 'Cancelled', tone: 'neutral' },
};

export function RunSummary({ run, steps }: { run: Run; steps: number }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (run.status !== 'running') return;
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, [run.status]);
  const end = run.endedAt ? Date.parse(run.endedAt) : now;
  const s = STATUS[run.status];
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-line bg-surface px-4 py-2 tabular">
      <Tag tone={s.tone}>{s.label}</Tag>
      <span className="text-secondary">Elapsed <span className="text-ink">{fmtDuration(Math.max(0, end - Date.parse(run.startedAt)))}</span></span>
      <span className="text-secondary">Steps <span className="text-ink">{steps}</span></span>
      <span className="text-secondary">Tokens <span className="text-ink">{fmtInt(run.tokens)}</span></span>
      <span className="text-secondary">Cost <span className="text-ink">{fmtUsd(run.costUsd)}</span></span>
    </div>
  );
}

interface Props { run: Run | null; steps: AgentStep[]; error: string | null; onRetry: () => void }

export function TraceTab({ run, steps, error, onRetry }: Props) {
  const listRef = useRef<HTMLDivElement>(null);
  const pinned = useRef(true); // follow new steps unless the user scrolled up

  useEffect(() => {
    const el = listRef.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [steps.length]);

  if (!run) return <EmptyState title="No run yet">Run first-pass review to watch each step: which tool was called, what it found, and what it cost.</EmptyState>;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <RunSummary run={run} steps={steps.length} />
      {error && <ErrorState message={error} onRetry={onRetry} />}
      <div
        ref={listRef}
        onScroll={(e) => { const el = e.currentTarget; pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24; }}
        className="min-h-0 flex-1 overflow-auto"
      >
        <ol aria-label="Agent steps" className="divide-y divide-line">
          {steps.map((s) => (
            <li key={s.seq} className="grid grid-cols-[2rem_1fr_auto] gap-x-2 px-4 py-2">
              <span className="tabular text-muted">{s.seq}</span>
              <div className="min-w-0">
                <p className="font-mono text-body text-ink">{s.tool}</p>
                <p className="truncate text-secondary" title={s.inputSummary}><span className="text-muted">In: </span>{s.inputSummary}</p>
                <p className="truncate text-secondary" title={s.outputSummary}><span className="text-muted">Out: </span>{s.outputSummary}</p>
              </div>
              <div className="text-right text-label text-muted tabular">
                <p>{fmtDuration(s.ms)}</p>
                <p>{fmtInt(s.tokens)} tok</p>
              </div>
            </li>
          ))}
          {run.status === 'running' && (
            <li className="px-4 py-2 text-muted"><span className="skeleton inline-block h-3 w-40 align-middle" /> <span className="sr-only">Waiting for the next step</span></li>
          )}
        </ol>
      </div>
    </div>
  );
}
