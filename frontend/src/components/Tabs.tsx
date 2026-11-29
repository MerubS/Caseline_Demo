'use client';
import { useRef } from 'react';
import type { TabId } from '@/lib/hash';

export interface TabDef { id: TabId; label: string; count?: number }
const COMING_SOON = ['Worklist', 'Ask'];

export function Tabs({ tabs, current, onChange }: { tabs: TabDef[]; current: TabId; onChange: (t: TabId) => void }) {
  const refs = useRef(new Map<TabId, HTMLButtonElement>());
  const move = (delta: number) => {
    const i = tabs.findIndex((t) => t.id === current);
    const next = tabs[(i + delta + tabs.length) % tabs.length];
    onChange(next.id);
    refs.current.get(next.id)?.focus();
  };
  return (
    <div className="flex flex-wrap items-end border-b border-line bg-surface px-1.5">
      <div role="tablist" aria-label="Claim views" className="flex flex-wrap" onKeyDown={(e) => {
        if (e.key === 'ArrowRight') { e.preventDefault(); move(1); }
        if (e.key === 'ArrowLeft') { e.preventDefault(); move(-1); }
      }}>
        {tabs.map((t) => (
          <button
            key={t.id}
            ref={(el) => { if (el) refs.current.set(t.id, el); }}
            role="tab"
            id={`tab-${t.id}`}
            aria-selected={current === t.id}
            aria-controls={`panel-${t.id}`}
            tabIndex={current === t.id ? 0 : -1}
            onClick={() => onChange(t.id)}
            className={`-mb-px flex min-h-11 items-center gap-1.5 border-b-2 px-2 whitespace-nowrap ${
              current === t.id ? 'border-accent font-medium text-accent' : 'border-transparent text-secondary hover:text-ink'
            }`}
          >
            {t.label}
            {t.count !== undefined && <span className="rounded bg-subtle px-1 text-label tabular text-secondary">{t.count}</span>}
          </button>
        ))}
      </div>
      {COMING_SOON.map((label) => (
        <span key={label} className="group relative">
          <button
            type="button"
            aria-disabled="true"
            aria-describedby={`soon-${label}`}
            className="flex min-h-11 cursor-not-allowed items-center px-2 text-muted"
          >
            {label}
          </button>
          <span
            id={`soon-${label}`}
            role="tooltip"
            className="pointer-events-none absolute top-full left-1/2 z-30 mt-1 hidden -translate-x-1/2 rounded border border-line-strong bg-surface px-2 py-0.5 text-label whitespace-nowrap text-secondary group-hover:block group-focus-within:block"
          >
            Coming soon
          </span>
        </span>
      ))}
    </div>
  );
}
