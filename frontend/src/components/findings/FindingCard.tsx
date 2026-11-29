'use client';
import { forwardRef } from 'react';
import { fmtPage } from '@/lib/format';
import type { Finding, RejectReason } from '@/lib/types';
import { AlertIcon, CheckIcon, KindBadge, StatusBadge, Tag } from '../ui/Badges';
import { Button } from '../ui/Button';
import { RejectMenu } from './RejectMenu';

interface Props {
  finding: Finding;
  selected: boolean;
  /** Index of the citation open in the viewer, when this finding's citation is open. */
  activeCitation: number | null;
  rejecting: boolean;
  pickedReason: RejectReason | null;
  onSelect: () => void;
  onOpenCitation: (index: number) => void;
  onAccept: () => void;
  onStartReject: () => void;
  onReject: (reason: RejectReason, note?: string) => void;
  onCancelReject: () => void;
}

export const FindingCard = forwardRef<HTMLElement, Props>(function FindingCard(
  { finding: f, selected, activeCitation, rejecting, pickedReason, onSelect, onOpenCitation, onAccept, onStartReject, onReject, onCancelReject },
  ref,
) {
  const verified = f.verified && f.status !== 'unverified';
  const reason = f.citations.find((c) => !c.verified)?.reason;
  const titleId = `finding-${f.id}-title`;
  return (
    <article
      ref={ref}
      aria-labelledby={titleId}
      aria-current={selected ? 'true' : undefined}
      onClick={(e) => { if (!(e.target as HTMLElement).closest('button,input,a,form')) onSelect(); }}
      className={`scroll-mt-28 rounded-md border bg-surface p-3 ${selected ? 'border-accent ring-1 ring-accent' : 'border-line hover:border-line-strong'}`}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <KindBadge kind={f.kind} />
        {verified
          ? <Tag tone="ok"><CheckIcon />Quote verified</Tag>
          : <Tag tone="warn"><AlertIcon />Needs check{reason ? `: ${reason}` : ''}</Tag>}
        <span className="ml-auto"><StatusBadge status={f.status} /></span>
      </div>

      <h3 id={titleId} className="mt-1.5 font-semibold text-ink">
        <button type="button" onClick={onSelect} className="text-left">{f.title}</button>
      </h3>
      <p className="mt-0.5 line-clamp-2 text-secondary">{f.rationale}</p>

      <div className="mt-2 flex flex-wrap items-center gap-1.5" role="group" aria-label="Citations">
        {f.citations.map((c, i) => (
          <button
            key={i}
            type="button"
            aria-pressed={activeCitation === i}
            onClick={() => onOpenCitation(i)}
            title={c.quote}
            className={`inline-flex min-h-8 items-center gap-1 rounded-md border px-2 text-label font-medium tabular ${
              activeCitation === i
                ? 'border-accent bg-accent-tint text-accent'
                : c.verified ? 'border-line-strong bg-surface text-accent hover:bg-accent-tint' : 'border-[#F5DFA8] bg-warn-tint text-warn'
            }`}
          >
            {!c.verified && <AlertIcon />}
            {fmtPage(c.page)}
          </button>
        ))}
      </div>

      <p className="mt-2 text-secondary"><span className="font-medium text-ink">Suggested action: </span>{f.suggestedAction}</p>

      {f.status !== 'resolved' && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Button
            variant="ok"
            onClick={onAccept}
            disabled={!verified || f.status === 'accepted'}
            title={verified ? 'Accept (A)' : 'The quote did not verify. Check the page; this finding cannot be accepted as is.'}
          >
            Accept
          </Button>
          <Button variant="bad" onClick={onStartReject} disabled={f.status === 'rejected'} aria-expanded={rejecting} title="Reject (R)">
            Reject
          </Button>
        </div>
      )}
      {rejecting && <RejectMenu picked={pickedReason} onSubmit={onReject} onCancel={onCancelReject} />}
    </article>
  );
});
