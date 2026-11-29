'use client';
// Ported from PaperChat src/app/PdfViewer.tsx: same worker setup, text layer on, highlight via findPassageItems.
import { useCallback, useMemo, useRef, useState } from 'react';
import { Document, Page, pdfjs } from 'react-pdf';
import 'react-pdf/dist/Page/TextLayer.css';
import { escapeHtml, findPassageItems } from '@/lib/citations';

pdfjs.GlobalWorkerOptions.workerSrc = new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url).toString();

export interface TextLayerResult { hasText: boolean; found: boolean }

interface Props {
  url: string;
  pageNumber: number;
  width: number;
  /** Quote to highlight on this page, or null. */
  quote: string | null;
  onTextLayer: (r: TextLayerResult) => void;
}

const LETTER_RATIO = 11 / 8.5;

export default function PdfPage({ url, pageNumber, width, quote, onTextLayer }: Props) {
  const [highlighted, setHighlighted] = useState<Set<number> | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const file = useMemo(() => ({ url }), [url]);

  const onText = useCallback(
    ({ items }: { items: Array<object> }) => {
      // Keep indexes aligned with react-pdf's itemIndex (marked-content entries have no text).
      const strings = items.map((it) => ('str' in it ? String((it as { str: unknown }).str) : ''));
      const hasText = strings.some((s) => s.trim().length > 0);
      const hit = quote && hasText ? findPassageItems(strings, quote) : new Set<number>();
      setHighlighted(hit);
      onTextLayer({ hasText, found: hit.size > 0 });
    },
    [quote, onTextLayer],
  );

  // After the text layer renders, scroll the first highlight into view.
  const onTextRendered = useCallback(() => {
    wrapRef.current?.querySelector('mark.cite-hl')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, []);

  const renderText = useCallback(
    ({ str, itemIndex }: { str: string; itemIndex: number }) =>
      highlighted?.has(itemIndex) ? `<mark class="cite-hl">${escapeHtml(str)}</mark>` : escapeHtml(str),
    [highlighted],
  );

  // Reserve the page's height before it renders so the panel does not jump.
  const reserve = { minHeight: Math.round(width * LETTER_RATIO) };

  return (
    <div ref={wrapRef} className="mx-auto" style={{ width }}>
      <Document
        file={file}
        loading={<div style={reserve} className="skeleton" role="status" aria-label="Loading PDF" />}
        error={<p className="rounded-md border border-line bg-subtle p-4 text-secondary">Could not open this PDF. The page text is below.</p>}
      >
        <div style={reserve} className="border border-line bg-surface">
          <Page
            key={`${pageNumber}-${quote ?? ''}`}
            pageNumber={pageNumber}
            width={width}
            renderAnnotationLayer={false}
            onGetTextSuccess={onText}
            onRenderTextLayerSuccess={onTextRendered}
            customTextRenderer={renderText}
            loading={<div style={reserve} />}
          />
        </div>
      </Document>
    </div>
  );
}
