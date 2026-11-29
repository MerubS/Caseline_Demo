'use client';
import { useEffect, useRef } from 'react';
import { splitBySpan } from '@/lib/citations';

interface Props {
  text: string;
  /** Used to find the passage when the API gave no offsets (e.g. timeline rows). */
  quote: string | null;
  spanStart: number | null;
  spanEnd: number | null;
  title: string;
  open: boolean;
  onToggle: (open: boolean) => void;
}

/** Collapsible page text, with the quote highlighted from the backend's character offsets. */
export function PageText({ text, quote, spanStart, spanEnd, title, open, onToggle }: Props) {
  const markRef = useRef<HTMLElement>(null);
  let start = spanStart, end = spanEnd;
  if ((start === null || end === null) && quote) {
    const at = text.indexOf(quote);
    if (at >= 0) { start = at; end = at + quote.length; }
  }
  const [before, hit, after] = splitBySpan(text, start, end);

  useEffect(() => {
    if (open && hit) markRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [open, hit, start]);

  return (
    <details
      open={open}
      onToggle={(e) => onToggle((e.currentTarget as HTMLDetailsElement).open)}
      className="rounded-md border border-line bg-surface"
    >
      <summary className="flex min-h-10 cursor-pointer items-center px-3 font-medium text-ink">{title}</summary>
      <div className="max-h-[40vh] overflow-auto border-t border-line px-3 py-2 font-mono text-label leading-5 whitespace-pre-wrap text-secondary">
        {text ? (
          <>
            {before}
            {hit && <mark ref={markRef} className="cite-hl text-ink">{hit}</mark>}
            {after}
          </>
        ) : (
          <span className="font-sans text-muted">No text extracted for this page.</span>
        )}
      </div>
    </details>
  );
}
