'use client';
import dynamic from 'next/dynamic';
import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '@/lib/api';
import { DOC_TYPE_LABEL, fmtDate, fmtPage } from '@/lib/format';
import type { Citation, Claim, DocumentInfo } from '@/lib/types';
import { useApi } from '@/lib/useApi';
import { AlertIcon, CheckIcon, Tag } from '../ui/Badges';
import { Button } from '../ui/Button';
import { ErrorState } from '../ui/States';
import { PageText } from './PageText';
import type { TextLayerResult } from './PdfPage';

// pdf.js needs the browser; never render it on the server.
const PdfPage = dynamic(() => import('./PdfPage'), { ssr: false });

/** What the viewer is asked to show: a citation, plus where it sits in its finding's citation list. */
export interface ViewerTarget {
  citation: Citation;
  index?: number;
  total?: number;
  /** Changes on every click, so re-clicking the same chip scrolls to the quote again. */
  nonce: number;
}

interface Props {
  claim: Claim;
  documents: DocumentInfo[];
  target: ViewerTarget | null;
  onPrevCitation?: () => void;
  onNextCitation?: () => void;
  onClose?: () => void;
}

const ZOOMS = [0.75, 1, 1.25, 1.5, 2];

export function Viewer({ claim, documents, target, onPrevCitation, onNextCitation, onClose }: Props) {
  const [page, setPage] = useState(target?.citation.page ?? 1);
  const [pageInput, setPageInput] = useState(String(page));
  const [zoom, setZoom] = useState(1); // 1 = fit width
  const [fitWidth, setFitWidth] = useState(520);
  const [textLayer, setTextLayer] = useState<TextLayerResult | null>(null);
  const [textOpen, setTextOpen] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (target) setPage(target.citation.page);
  }, [target]);
  useEffect(() => { setPageInput(String(page)); setTextLayer(null); }, [page]);

  useEffect(() => {
    const el = bodyRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setFitWidth(Math.max(260, el.clientWidth - 32)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const pageInfo = useApi(() => api.getPage(claim.id, page), [claim.id, page]);
  const batch = claim.batches.find((b) => page >= b.firstPage && page <= b.lastPage);
  const batchNo = batch ? claim.batches.indexOf(batch) + 1 : null;
  const doc = documents.find((d) => page >= d.firstPage && page <= d.lastPage);
  const hasPdf = !!batch?.pdfUrl;
  const cite = target && target.citation.quote && target.citation.page === page ? target.citation : null;
  const noTextLayer = hasPdf && textLayer !== null && !textLayer.hasText;

  // Open the page text when there is no PDF, or the PDF page has no text layer (scanned).
  useEffect(() => { setTextOpen(!hasPdf || noTextLayer); }, [hasPdf, noTextLayer, page, target?.nonce]);

  const onTextLayer = useCallback((r: TextLayerResult) => setTextLayer(r), []);
  const go = (n: number) => setPage(Math.min(claim.pagesTotal, Math.max(1, n)));

  return (
    <section aria-label="Page viewer" className="flex h-full min-h-0 flex-col bg-surface">
      {/* Header: document, page, batch */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-line px-4 py-2">
        <div className="min-w-0 flex-1">
          <p className="truncate font-semibold">
            {doc ? DOC_TYPE_LABEL[doc.docType] : 'Page'}
            {doc && <span className="font-normal text-secondary"> · {fmtDate(doc.date)}</span>}
          </p>
          <p className="truncate text-label text-muted">
            {doc?.author ?? ' '}
            {batchNo && <> · Batch {batchNo}</>}
            {pageInfo.data?.scanned && <> · scanned</>}
          </p>
        </div>
        <div className="flex items-center gap-1">
          <Button size="sm" variant="ghost" onClick={() => go(page - 1)} disabled={page <= 1} aria-label="Previous page">Prev</Button>
          <form
            onSubmit={(e) => { e.preventDefault(); const n = parseInt(pageInput, 10); if (Number.isFinite(n)) go(n); else setPageInput(String(page)); }}
            className="flex items-center gap-1 tabular text-secondary"
          >
            <label htmlFor="viewer-page" className="sr-only">Page number</label>
            <span aria-hidden="true">p.</span>
            <input
              id="viewer-page"
              inputMode="numeric"
              value={pageInput}
              onChange={(e) => setPageInput(e.target.value)}
              onBlur={() => setPageInput(String(page))}
              className="h-8 w-11 rounded border border-line-strong px-1 text-center tabular text-ink"
            />
            <span>of {claim.pagesTotal}</span>
          </form>
          <Button size="sm" variant="ghost" onClick={() => go(page + 1)} disabled={page >= claim.pagesTotal} aria-label="Next page">Next</Button>
          {hasPdf && (
            <div className="ml-1 flex items-center gap-0.5 border-l border-line pl-1" role="group" aria-label="Zoom">
              <Button size="sm" variant="ghost" aria-label="Zoom out" disabled={zoom <= ZOOMS[0]} onClick={() => setZoom(ZOOMS[Math.max(0, ZOOMS.indexOf(zoom) - 1)])}>−</Button>
              <Button size="sm" variant="ghost" aria-pressed={zoom === 1} onClick={() => setZoom(1)}>Fit width</Button>
              <Button size="sm" variant="ghost" aria-label="Zoom in" disabled={zoom >= ZOOMS.at(-1)!} onClick={() => setZoom(ZOOMS[Math.min(ZOOMS.length - 1, ZOOMS.indexOf(zoom) + 1)])}>+</Button>
            </div>
          )}
          {onClose && <Button size="sm" variant="secondary" onClick={onClose} className="ml-1 wide:hidden">Close</Button>}
        </div>
      </div>

      {/* The citation being checked */}
      {target && target.citation.quote && (
        <div className="border-b border-line bg-subtle px-4 py-2">
          <div className="flex flex-wrap items-center gap-2">
            {target.total && target.total > 1 ? (
              <span className="text-label font-medium text-secondary tabular">Citation {(target.index ?? 0) + 1} of {target.total}</span>
            ) : (
              <span className="text-label font-medium text-secondary">Citation</span>
            )}
            <button type="button" onClick={() => setPage(target.citation.page)} className="text-label font-medium text-accent hover:underline">
              {fmtPage(target.citation.page)}
            </button>
            {target.citation.verified
              ? <Tag tone="ok"><CheckIcon />Quote verified</Tag>
              : <Tag tone="warn"><AlertIcon />Needs check{target.citation.reason ? `: ${target.citation.reason}` : ''}</Tag>}
            {target.total && target.total > 1 && (
              <span className="ml-auto flex gap-1">
                <Button size="sm" onClick={onPrevCitation} disabled={!onPrevCitation || (target.index ?? 0) <= 0} aria-label="Previous citation" title="Previous citation ([)">Prev</Button>
                <Button size="sm" onClick={onNextCitation} disabled={!onNextCitation || (target.index ?? 0) >= target.total - 1} aria-label="Next citation" title="Next citation (])">Next</Button>
              </span>
            )}
          </div>
          <blockquote className="mt-1.5 max-h-20 overflow-y-auto border-l-2 border-accent pl-2 text-ink">“{target.citation.quote}”</blockquote>
        </div>
      )}

      <div ref={bodyRef} className="min-h-0 flex-1 overflow-auto p-4">
        {noTextLayer && (
          <p className="mb-2 flex items-center gap-1.5 rounded-md border border-[#F5DFA8] bg-warn-tint px-3 py-1.5 text-warn">
            <AlertIcon />Scanned page: highlight not available
          </p>
        )}
        {hasPdf && cite && textLayer?.hasText && !textLayer.found && (
          <p className="mb-2 rounded-md border border-line bg-subtle px-3 py-1.5 text-secondary">
            The exact passage was not located in the PDF text layer. Check the page text below.
          </p>
        )}

        {hasPdf && batch ? (
          <PdfPage
            url={batch.pdfUrl}
            pageNumber={page - batch.firstPage + 1}
            width={Math.round(fitWidth * zoom)}
            quote={cite && cite.verified ? cite.quote : null}
            onTextLayer={onTextLayer}
          />
        ) : (
          <div className="mx-auto flex aspect-[8.5/3] max-w-full flex-col items-center justify-center rounded-md border border-dashed border-line-strong bg-subtle p-4 text-center text-secondary">
            <p className="font-medium">Page image not available</p>
            <p className="text-label text-muted">The PDF for this batch is not in this build. The page text is below.</p>
          </div>
        )}

        <div className="mt-3">
          {pageInfo.error ? (
            <ErrorState message="Could not load the page text." onRetry={pageInfo.reload} />
          ) : pageInfo.loading && !pageInfo.data ? (
            <div className="skeleton h-10" />
          ) : pageInfo.data ? (
            <PageText
              key={`${page}-${target?.nonce ?? 0}`}
              text={pageInfo.data.n === page ? pageInfo.data.text : ''}
              quote={cite && cite.verified ? cite.quote : null}
              spanStart={cite?.spanStart ?? null}
              spanEnd={cite?.spanEnd ?? null}
              title={pageInfo.data.scanned || noTextLayer ? 'Page text (OCR)' : 'Page text'}
              open={textOpen}
              onToggle={setTextOpen}
            />
          ) : null}
        </div>
      </div>
    </section>
  );
}
