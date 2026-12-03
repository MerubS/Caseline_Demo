import { describe, expect, it } from 'vitest';
import { apiUrl } from '@/lib/api';
import { batchPages, batchStatusLabel } from '@/lib/format';
import type { Batch } from '@/lib/types';

const batch = (patch: Partial<Batch>): Batch => ({
  id: 'b', label: 'Batch 1', received: '2026-06-24', firstPage: 1, lastPage: 23, status: 'done', pagesDone: 23,
  pagesFailed: 0, pdfUrl: '', ...patch,
});

describe('batch status labels', () => {
  it('names every status, with progress and failures', () => {
    expect(batchStatusLabel(batch({ status: 'pending', pagesDone: 0 }))).toBe('Waiting to read');
    expect(batchStatusLabel(batch({ status: 'processing', pagesDone: 9, pagesFailed: 1 }))).toBe('Reading 10 of 23 pages · 1 failed');
    expect(batchStatusLabel(batch({}))).toBe('Ready');
    expect(batchStatusLabel(batch({ pagesFailed: 2 }))).toBe('Ready · 2 failed');
    expect(batchStatusLabel(batch({ status: 'failed', pagesDone: 0 }))).toBe('Could not be read');
  });

  it('copes with a batch that has no page range yet', () => {
    const fresh = batch({ status: 'processing', firstPage: null as unknown as number, lastPage: null as unknown as number, pagesDone: 4 });
    expect(batchPages(fresh)).toBeNull();
    expect(batchStatusLabel(fresh)).toBe('Reading 4 pages');
  });
});

describe('apiUrl', () => {
  it('points /api links at the configured base and leaves others alone', () => {
    expect(apiUrl('/api/batches/b1/pdf', 'http://localhost:8000/api')).toBe('http://localhost:8000/api/batches/b1/pdf');
    expect(apiUrl('/api/batches/b1/pdf', '/api')).toBe('/api/batches/b1/pdf');
    expect(apiUrl('/pdfs/b1.pdf', 'http://localhost:8000/api')).toBe('/pdfs/b1.pdf');
    expect(apiUrl('', 'http://localhost:8000/api')).toBe('');
  });
});
