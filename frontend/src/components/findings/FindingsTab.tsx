'use client';
import { useEffect, useMemo, useRef, useState } from 'react';
import { FILTERS, filterFindings, matchesFilter, type FindingFilter } from '@/lib/findings';
import { KIND_LABEL, REJECT_REASONS } from '@/lib/format';
import { keyAction } from '@/lib/keyboard';
import type { Finding, FindingKind, RejectReason, ReviewInput } from '@/lib/types';
import { Button } from '../ui/Button';
import { EmptyState, ErrorState, PartialNote, SkeletonRows } from '../ui/States';
import { FindingCard } from './FindingCard';
import { ShortcutSheet } from './ShortcutSheet';

interface Props {
  findings: Finding[];
  runState: 'none' | 'running' | 'done' | 'limited' | 'failed';
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  selectedId: string | null;
  onSelect: (id: string) => void;
  active: { findingId: string; index: number } | null;
  onOpenCitation: (f: Finding, index: number) => void;
  onStepCitation: (delta: 1 | -1) => void;
  onReview: (id: string, input: ReviewInput) => void;
  onNotice: (text: string) => void;
}

export function FindingsTab(p: Props) {
  const [filter, setFilter] = useState<FindingFilter>('all');
  const [kind, setKind] = useState<FindingKind | null>(null);
  const [rejectingId, setRejectingId] = useState<string | null>(null);
  const [picked, setPicked] = useState<RejectReason | null>(null);
  const [help, setHelp] = useState(false);
  const cardRefs = useRef(new Map<string, HTMLElement>());

  const visible = useMemo(() => filterFindings(p.findings, filter, kind), [p.findings, filter, kind]);
  const counts = useMemo(
    () => Object.fromEntries(FILTERS.map((f) => [f.value, p.findings.filter((x) => matchesFilter(x, f.value)).length])),
    [p.findings],
  );
  const selected = p.findings.find((f) => f.id === p.selectedId) ?? null;

  const select = (id: string) => {
    p.onSelect(id);
    cardRefs.current.get(id)?.scrollIntoView({ block: 'nearest' });
  };
  const startReject = (id: string) => { setPicked(null); setRejectingId(id); };
  const reject = (id: string, reason: RejectReason, note?: string) => {
    setRejectingId(null);
    setPicked(null);
    p.onReview(id, { decision: 'rejected', reason, ...(note ? { note } : {}) });
  };
  const accept = (f: Finding) => {
    if (!f.verified || f.status === 'unverified') { p.onNotice('This quote did not verify, so the finding cannot be accepted. Check the page or reject it.'); return; }
    if (f.status === 'resolved') return;
    p.onReview(f.id, { decision: 'accepted' });
  };

  // Keyboard review. Latest state via ref so the listener is attached once.
  const live = useRef({ visible, selected, rejectingId, p, help });
  live.current = { visible, selected, rejectingId, p, help };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const { visible, selected, rejectingId, p, help } = live.current;
      // Another dialog (e.g. Add records) is open: leave its keys alone.
      if (!help && document.querySelector('dialog[open]')) return;
      const a = keyAction(e, rejectingId !== null);
      if (!a || (help && a.type !== 'escape' && a.type !== 'help')) return;
      const idx = selected ? visible.findIndex((f) => f.id === selected.id) : -1;
      switch (a.type) {
        case 'next': case 'prev': {
          if (!visible.length) return;
          const n = a.type === 'next' ? Math.min(visible.length - 1, idx + 1) : Math.max(0, idx < 0 ? 0 : idx - 1);
          select(visible[n].id);
          break;
        }
        case 'open': if (selected) p.onOpenCitation(selected, 0); break;
        case 'accept': if (selected) accept(selected); break;
        case 'reject': if (selected && selected.status !== 'resolved') startReject(selected.id); break;
        case 'reason': if (rejectingId) setPicked(REJECT_REASONS[a.index].value); break;
        case 'prevCitation': p.onStepCitation(-1); break;
        case 'nextCitation': p.onStepCitation(1); break;
        case 'help': setHelp(true); break;
        case 'escape': if (help) setHelp(false); else setRejectingId(null); break;
      }
      e.preventDefault();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const kinds = useMemo(() => [...new Set(p.findings.map((f) => f.kind))], [p.findings]);

  return (
    <div>
      <div className="sticky top-0 z-10 flex flex-wrap items-center gap-2 border-b border-line bg-canvas px-4 py-2">
        <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-1">
          {FILTERS.map((f) => (
            <button
              key={f.value}
              type="button"
              aria-pressed={filter === f.value}
              onClick={() => setFilter(f.value)}
              className={`min-h-8 rounded-full border px-2.5 text-label font-medium ${
                filter === f.value ? 'border-accent bg-accent-tint text-accent' : 'border-line-strong bg-surface text-secondary hover:text-ink'
              }`}
            >
              {f.label} <span className="tabular">{counts[f.value] ?? 0}</span>
            </button>
          ))}
        </div>
        <label className="ml-auto flex items-center gap-1.5 text-label text-muted">
          Kind
          <select
            value={kind ?? ''}
            onChange={(e) => setKind((e.target.value || null) as FindingKind | null)}
            className="h-8 rounded-md border border-line-strong bg-surface px-1.5 text-body text-ink"
          >
            <option value="">All kinds</option>
            {kinds.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
          </select>
        </label>
        <Button size="sm" variant="ghost" onClick={() => setHelp(true)} aria-label="Keyboard shortcuts" title="Keyboard shortcuts (?)">?</Button>
      </div>

      {p.runState === 'limited' && <PartialNote>The review stopped at its step or token limit. These findings are partial.</PartialNote>}
      {p.runState === 'failed' && <PartialNote>The review failed before it finished. Findings created before the failure are shown.</PartialNote>}
      {p.error && <ErrorState message={p.error} onRetry={p.onRetry} />}

      {p.runState === 'none' && !p.loading ? (
        <EmptyState title="No findings yet">Run first-pass review to check the file. Each finding links to the page and quote it came from.</EmptyState>
      ) : p.loading && !p.findings.length ? (
        <SkeletonRows label="Loading findings" />
      ) : !visible.length ? (
        p.runState === 'running'
          ? <SkeletonRows rows={2} label="Waiting for findings" />
          : <EmptyState title={filter === 'needs_check' ? 'Nothing needs checking' : 'No findings match these filters'} />
      ) : (
        <ul className="flex flex-col gap-2 p-4" aria-label="Findings">
          {visible.map((f) => (
            <li key={f.id}>
              <FindingCard
                ref={(el) => { if (el) cardRefs.current.set(f.id, el); else cardRefs.current.delete(f.id); }}
                finding={f}
                selected={f.id === p.selectedId}
                activeCitation={p.active?.findingId === f.id ? p.active.index : null}
                rejecting={rejectingId === f.id}
                pickedReason={rejectingId === f.id ? picked : null}
                onSelect={() => p.onSelect(f.id)}
                onOpenCitation={(i) => { p.onSelect(f.id); p.onOpenCitation(f, i); }}
                onAccept={() => { p.onSelect(f.id); accept(f); }}
                onStartReject={() => { p.onSelect(f.id); startReject(f.id); }}
                onReject={(r, note) => reject(f.id, r, note)}
                onCancelReject={() => setRejectingId(null)}
              />
            </li>
          ))}
          {p.runState === 'running' && <li><SkeletonRows rows={1} label="More findings coming" /></li>}
        </ul>
      )}
      {help && <ShortcutSheet onClose={() => setHelp(false)} />}
    </div>
  );
}
