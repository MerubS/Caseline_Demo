'use client';
import { Fragment, useMemo, useState } from 'react';
import { DOC_TYPE_LABEL, EVENT_TYPE_LABEL, fmtDate, fmtMonth, fmtPage } from '@/lib/format';
import type { DocType, DocumentInfo, TimelineEvent } from '@/lib/types';
import { Tag, WorkStatusPill } from '../ui/Badges';
import { EmptyState, ErrorState, SkeletonRows } from '../ui/States';

interface Props {
  events: TimelineEvent[] | undefined;
  documents: DocumentInfo[] | undefined;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onOpen: (page: number, quote: string) => void;
}

/** Page pairs for documents marked as duplicates (ING-6), e.g. p. 30 duplicates p. 5. */
export function duplicatePagePairs(documents: DocumentInfo[]): [number, number][] {
  const byId = new Map(documents.map((d) => [d.id, d]));
  return documents.flatMap((d) => {
    const orig = d.duplicateOf ? byId.get(d.duplicateOf) : undefined;
    if (!orig) return [];
    return Array.from({ length: d.lastPage - d.firstPage + 1 }, (_, i) => [d.firstPage + i, orig.firstPage + i] as [number, number]);
  });
}

const selectCls = 'h-8 rounded-md border border-line-strong bg-surface px-1.5 text-body text-ink';

export function TimelineTab({ events, documents, loading, error, onRetry, onOpen }: Props) {
  const [provider, setProvider] = useState('');
  const [docType, setDocType] = useState('');
  const [eventType, setEventType] = useState('');
  const [query, setQuery] = useState('');
  const [showSummaries, setShowSummaries] = useState(false);

  const docOfPage = useMemo(() => {
    const m = new Map<number, DocumentInfo>();
    for (const d of documents ?? []) for (let n = d.firstPage; n <= d.lastPage; n++) m.set(n, d);
    return m;
  }, [documents]);

  const main = useMemo(() => (events ?? []).filter((e) => e.provenance !== 'summarized').sort((a, b) => a.date.localeCompare(b.date) || a.page - b.page), [events]);
  const summariesOf = useMemo(() => {
    const m = new Map<string, TimelineEvent[]>();
    for (const e of events ?? []) if (e.provenance === 'summarized' && e.originalEventId) m.set(e.originalEventId, [...(m.get(e.originalEventId) ?? []), e]);
    return m;
  }, [events]);
  const dupPairs = useMemo(() => duplicatePagePairs(documents ?? []), [documents]);

  const providers = [...new Set(main.map((e) => e.provider).filter((x): x is string => !!x))].sort();
  const docTypes = [...new Set(main.map((e) => docOfPage.get(e.page)?.docType).filter((x): x is DocType => !!x))];
  const eventTypes = [...new Set(main.map((e) => e.type))];

  const q = query.trim().toLowerCase();
  const rows = main.filter((e) =>
    (!provider || e.provider === provider) &&
    (!docType || docOfPage.get(e.page)?.docType === docType) &&
    (!eventType || e.type === eventType) &&
    (!q || e.summary.toLowerCase().includes(q)));

  const groups: [string, TimelineEvent[]][] = [];
  for (const e of rows) {
    const key = e.date.slice(0, 7);
    if (groups.at(-1)?.[0] !== key) groups.push([key, []]);
    groups.at(-1)![1].push(e);
  }

  if (error) return <ErrorState message={error} onRetry={onRetry} />;
  if (loading && !events) return <SkeletonRows rows={6} label="Loading timeline" />;
  if (!main.length) return <EmptyState title="No events yet">Events appear once the batch has been read.</EmptyState>;

  return (
    <div>
      <div className="sticky top-0 z-10 flex flex-wrap items-center gap-2 border-b border-line bg-canvas px-4 py-2">
        <label className="flex items-center gap-1.5 text-label text-muted">Provider
          <select className={selectCls} value={provider} onChange={(e) => setProvider(e.target.value)}>
            <option value="">All</option>
            {providers.map((x) => <option key={x}>{x}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-1.5 text-label text-muted">Document
          <select className={selectCls} value={docType} onChange={(e) => setDocType(e.target.value)}>
            <option value="">All</option>
            {docTypes.map((x) => <option key={x} value={x}>{DOC_TYPE_LABEL[x]}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-1.5 text-label text-muted">Event
          <select className={selectCls} value={eventType} onChange={(e) => setEventType(e.target.value)}>
            <option value="">All</option>
            {eventTypes.map((x) => <option key={x} value={x}>{EVENT_TYPE_LABEL[x] ?? x}</option>)}
          </select>
        </label>
        <label className="flex min-w-40 flex-1 items-center">
          <span className="sr-only">Search event summaries</span>
          <input type="search" placeholder="Search summaries" value={query} onChange={(e) => setQuery(e.target.value)} className="h-8 w-full rounded-md border border-line-strong bg-surface px-2" />
        </label>
        <label className="flex min-h-8 items-center gap-1.5 text-label text-secondary">
          <input type="checkbox" checked={showSummaries} onChange={(e) => setShowSummaries(e.target.checked)} className="h-4 w-4 accent-accent" />
          Show QME summaries
        </label>
      </div>

      {!rows.length ? (
        <EmptyState title="No events match these filters" />
      ) : (
        <div className="overflow-x-auto px-4 pt-2">
          <table className="w-full min-w-[560px] table-fixed border-collapse text-body">
            <caption className="sr-only">Timeline by date of service</caption>
            <thead>
              <tr className="border-b border-line-strong text-left text-label text-muted">
                <th scope="col" className="w-24 py-1.5 font-medium">Date</th>
                <th scope="col" className="w-[19%] py-1.5 font-medium">Provider</th>
                <th scope="col" className="py-1.5 font-medium">Event</th>
                <th scope="col" className="w-26 py-1.5 font-medium">Work status</th>
                <th scope="col" className="w-14 py-1.5 text-right font-medium">Page</th>
              </tr>
            </thead>
            {groups.map(([month, list]) => (
              <tbody key={month}>
                <tr><th colSpan={5} scope="colgroup" className="bg-subtle px-2 py-1 text-left text-label font-semibold text-secondary">{fmtMonth(month)}</th></tr>
                {list.map((e) => (
                  <Fragment key={e.id}>
                    <tr className="border-b border-line align-top">
                      <td className="py-1.5 pr-2 tabular">{fmtDate(e.date)}</td>
                      <td className="truncate py-1.5 pr-2 text-secondary" title={e.provider ?? undefined}>{e.provider ?? '—'}</td>
                      <td className="py-1.5 pr-2">
                        {e.summary}
                        {e.provenance === 'reported' && <> <Tag tone="neutral" title="What the patient or a party said, not a medical finding">Patient reported</Tag></>}
                      </td>
                      <td className="py-1.5 pr-2">{e.workStatus ? <WorkStatusPill status={e.workStatus} /> : <span className="text-muted">—</span>}</td>
                      <td className="py-1.5 text-right">
                        <button type="button" onClick={() => onOpen(e.page, e.quote)} className="tabular font-medium text-accent hover:underline">{fmtPage(e.page)}</button>
                      </td>
                    </tr>
                    {showSummaries && summariesOf.get(e.id)?.map((s) => (
                      <tr key={s.id} className="border-b border-line bg-subtle/60 align-top text-secondary">
                        <td />
                        <td colSpan={3} className="py-1.5 pr-2 pl-4">
                          <span className="border-l-2 border-line-strong pl-2">
                            Summarized in QME report,{' '}
                            <button type="button" onClick={() => onOpen(s.page, s.quote)} className="tabular font-medium text-accent hover:underline">{fmtPage(s.page)}</button>
                            : {s.summary}
                          </span>
                        </td>
                        <td />
                      </tr>
                    ))}
                  </Fragment>
                ))}
              </tbody>
            ))}
          </table>
        </div>
      )}

      {dupPairs.length > 0 && (
        <details className="relative mx-4 my-3 inline-block text-label text-muted">
          <summary className="min-h-8 cursor-pointer leading-8 hover:text-ink">{dupPairs.length} duplicate pages hidden</summary>
          <ul className="absolute bottom-full left-0 z-20 mb-1 w-56 rounded-md border border-line-strong bg-surface p-2 text-body text-secondary">
            {dupPairs.map(([dup, orig]) => (
              <li key={dup} className="tabular">
                <button type="button" className="text-accent hover:underline" onClick={() => onOpen(dup, '')}>{fmtPage(dup)}</button>
                {' '}duplicates{' '}
                <button type="button" className="text-accent hover:underline" onClick={() => onOpen(orig, '')}>{fmtPage(orig)}</button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
