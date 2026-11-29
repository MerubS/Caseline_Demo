'use client';
import { useEffect, useRef, useState } from 'react';
import { REJECT_REASONS } from '@/lib/format';
import type { RejectReason } from '@/lib/types';
import { Button } from '../ui/Button';

interface Props {
  /** Set by the 1–5 shortcut; picking "Other" this way focuses the note field. */
  picked: RejectReason | null;
  onSubmit: (reason: RejectReason, note?: string) => void;
  onCancel: () => void;
}

export function RejectMenu({ picked, onSubmit, onCancel }: Props) {
  const [reason, setReason] = useState<RejectReason | null>(picked);
  const [note, setNote] = useState('');
  const noteRef = useRef<HTMLInputElement>(null);
  const firstRef = useRef<HTMLButtonElement>(null);

  const submitRef = useRef(onSubmit);
  submitRef.current = onSubmit;

  useEffect(() => { firstRef.current?.focus(); }, []);
  useEffect(() => {
    if (!picked) return;
    setReason(picked);
    if (picked === 'other') setTimeout(() => noteRef.current?.focus(), 0);
    else submitRef.current(picked);
  }, [picked]);

  const choose = (r: RejectReason) => {
    setReason(r);
    if (r === 'other') setTimeout(() => noteRef.current?.focus(), 0);
    else onSubmit(r);
  };

  return (
    <div
      role="group"
      aria-label="Reason for rejecting"
      className="mt-2 rounded-md border border-line-strong bg-surface p-2"
      onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); onCancel(); } }}
    >
      <p className="mb-1.5 text-label font-medium text-secondary">Why reject? Press 1 to 5.</p>
      <div className="flex flex-wrap gap-1.5">
        {REJECT_REASONS.map((r, i) => (
          <Button
            key={r.value}
            ref={i === 0 ? firstRef : undefined}
            size="sm"
            variant={reason === r.value ? 'primary' : 'secondary'}
            aria-pressed={reason === r.value}
            onClick={() => choose(r.value)}
          >
            <span className="tabular text-muted" aria-hidden="true">{i + 1}</span>
            {r.label}
          </Button>
        ))}
        <Button size="sm" variant="ghost" onClick={onCancel}>Cancel</Button>
      </div>
      {reason === 'other' && (
        <form
          className="mt-2 flex gap-1.5"
          onSubmit={(e) => { e.preventDefault(); if (note.trim()) onSubmit('other', note.trim()); }}
        >
          <label htmlFor="reject-note" className="sr-only">Note (required for Other)</label>
          <input
            id="reject-note"
            ref={noteRef}
            required
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Note (required)"
            className="h-8 min-w-0 flex-1 rounded border border-line-strong px-2"
          />
          <Button size="sm" variant="bad" type="submit" disabled={!note.trim()}>Reject</Button>
        </form>
      )}
    </div>
  );
}
