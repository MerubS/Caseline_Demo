'use client';
import { useEffect, useRef, useState } from 'react';
import { api, ApiError } from '@/lib/api';
import { batchPages, batchStatusLabel, fmtPage } from '@/lib/format';
import type { Batch } from '@/lib/types';
import { Button } from '../ui/Button';

const MAX_BYTES = 100 * 1024 * 1024;

interface FileRow { file: File; progress: number; error: string | null; batchId: string | null }

interface Props { claimId: string; nextBatchNo: number; onClose: () => void; onIngested: () => void }

export function AddRecordsModal({ claimId, nextBatchNo, onClose, onIngested }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const [label, setLabel] = useState(`Batch ${nextBatchNo}`);
  const [rows, setRows] = useState<FileRow[]>([]);
  const [drag, setDrag] = useState(false);
  const [phase, setPhase] = useState<'pick' | 'uploading' | 'ingesting' | 'done' | 'error' | 'unavailable'>('pick');
  const [batches, setBatches] = useState<Batch[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const alive = useRef(true);

  useEffect(() => {
    const d = ref.current;
    d?.showModal();
    return () => { alive.current = false; d?.close(); };
  }, []);

  const add = (files: FileList | null) => {
    if (!files) return;
    const next = [...files].map((file): FileRow => ({
      file, progress: 0, batchId: null,
      error: !/\.pdf$/i.test(file.name) && file.type !== 'application/pdf' ? 'Not a PDF'
        : file.size > MAX_BYTES ? 'Larger than 100 MB' : null,
    }));
    setRows((r) => [...r, ...next]);
  };
  const valid = rows.filter((r) => !r.error);
  const update = (i: number, patch: Partial<FileRow>) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  async function start() {
    setPhase('uploading');
    setMessage(null);
    const batchIds = new Set<string>();
    try {
      for (let i = 0; i < rows.length; i++) {
        const row = rows[i];
        if (row.error) continue;
        const target = await api.createUpload(claimId, { name: row.file.name, size: row.file.size, label: label.trim() });
        update(i, { batchId: target.batchId });
        await api.uploadFile(target, row.file, (f) => alive.current && update(i, { progress: f }));
        batchIds.add(target.batchId);
      }
      setPhase('ingesting');
      for (const id of batchIds) await api.startIngest(id, `ingest-${id}`);
      // Poll ingest progress every second until every batch finishes.
      for (;;) {
        const now = await Promise.all([...batchIds].map((id) => api.getBatch(id)));
        if (!alive.current) return;
        setBatches(now);
        if (now.every((b) => b.status === 'done' || b.status === 'failed')) break;
        await new Promise((r) => setTimeout(r, 1000));
      }
      setPhase('done');
      onIngested();
    } catch (e) {
      if (!alive.current) return;
      // 501: this server cannot take uploads at all, so "Try again" would not help.
      const unavailable = e instanceof ApiError && e.status === 501;
      setPhase(unavailable ? 'unavailable' : 'error');
      setMessage(unavailable
        ? `This server does not accept uploads yet. ${e.message} New batches are added on the server with python -m firstpass.ingest.`
        : e instanceof Error ? e.message : 'Upload failed.');
    }
  }

  const busy = phase === 'uploading' || phase === 'ingesting';

  return (
    <dialog
      ref={ref}
      onCancel={(e) => { if (busy) e.preventDefault(); }}
      onClose={onClose}
      aria-labelledby="add-records-title"
      className="m-auto w-[min(560px,calc(100vw-32px))] rounded-md border border-line-strong bg-surface p-0 text-ink backdrop:bg-[rgba(17,24,39,0.3)]"
    >
      <div className="border-b border-line px-4 py-3">
        <h2 id="add-records-title" className="text-section font-semibold">Add records</h2>
        {api.mode === 'mock' && <p className="text-label text-muted">Sample mode: files are not stored and the sample claim does not change.</p>}
      </div>

      <div className="flex flex-col gap-3 p-4">
        <label className="flex flex-col gap-1 text-label font-medium text-secondary">
          Batch label
          <input value={label} onChange={(e) => setLabel(e.target.value)} disabled={phase !== 'pick'} required className="h-9 rounded-md border border-line-strong px-2 text-body text-ink" />
        </label>

        {phase === 'pick' && (
          <div
            onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); add(e.dataTransfer.files); }}
            className={`flex flex-col items-center gap-2 rounded-md border-2 border-dashed p-6 text-center ${drag ? 'border-accent bg-accent-tint' : 'border-line-strong bg-subtle'}`}
          >
            <p className="font-medium">Drop PDFs here</p>
            <p className="text-label text-muted">PDF only, up to 100 MB each</p>
            <Button size="sm" onClick={() => inputRef.current?.click()}>Choose files</Button>
            <input ref={inputRef} type="file" accept="application/pdf,.pdf" multiple className="sr-only" aria-label="Choose PDF files" onChange={(e) => { add(e.target.files); e.target.value = ''; }} />
          </div>
        )}

        {rows.length > 0 && (
          <ul className="flex flex-col gap-1.5" aria-label="Files">
            {rows.map((r, i) => (
              <li key={i} className="rounded-md border border-line px-3 py-2">
                <div className="flex items-center gap-2">
                  <span className="min-w-0 flex-1 truncate">{r.file.name}</span>
                  <span className="text-label text-muted tabular">{(r.file.size / 1024 / 1024).toFixed(1)} MB</span>
                  {phase === 'pick' && <Button size="sm" variant="ghost" onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))} aria-label={`Remove ${r.file.name}`}>Remove</Button>}
                </div>
                {r.error ? (
                  <p className="text-label text-bad">{r.error}</p>
                ) : phase !== 'pick' && (
                  <progress value={r.progress} max={1} aria-label={`Upload progress for ${r.file.name}`} className="mt-1 h-1.5 w-full accent-accent" />
                )}
              </li>
            ))}
          </ul>
        )}

        <div aria-live="polite">
          {(phase === 'ingesting' || phase === 'done') && batches.map((b) => {
            const total = batchPages(b);
            return (
              <div key={b.id} className="rounded-md border border-line bg-subtle px-3 py-2">
                <p className={`tabular ${b.status === 'failed' ? 'text-bad' : ''}`}>{batchStatusLabel(b)}</p>
                {total !== null && (
                  <progress value={b.pagesDone + b.pagesFailed} max={total} aria-label="Ingest progress" className="mt-1 h-1.5 w-full accent-accent" />
                )}
                {!!b.failedPages?.length && (
                  <ul className="mt-1 text-label text-bad">
                    {b.failedPages.map((f) => <li key={f.page}><span className="tabular">{fmtPage(f.page)}</span>: {f.reason}</li>)}
                  </ul>
                )}
              </div>
            );
          })}
          {phase === 'uploading' && <p className="text-secondary">Uploading…</p>}
          {message && <p role="alert" className="text-bad">{message}</p>}
        </div>
      </div>

      <div className="flex justify-end gap-2 border-t border-line px-4 py-3">
        {phase === 'pick' || phase === 'error' ? (
          <>
            <Button variant="ghost" onClick={onClose}>Cancel</Button>
            <Button variant="primary" onClick={start} disabled={!valid.length || !label.trim()}>{phase === 'error' ? 'Try again' : 'Upload and read'}</Button>
          </>
        ) : (
          <Button variant={phase === 'done' ? 'primary' : 'secondary'} onClick={onClose} disabled={busy}>{busy ? 'Working…' : 'Close'}</Button>
        )}
      </div>
    </dialog>
  );
}
