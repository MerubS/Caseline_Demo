import { describe, expect, test } from 'vitest';
import { filterFindings, findingsReducer, initialFindings, type FindingsState } from '@/lib/findings';
import type { Finding } from '@/lib/types';

const finding = (id: string, over: Partial<Finding> = {}): Finding => ({
  id, kind: 'inconsistency', title: id, rationale: '', suggestedAction: '', batchId: 'b1',
  citations: [{ page: 1, quote: 'q', spanStart: 0, spanEnd: 1, verified: true }],
  verified: true, status: 'pending', ...over,
});

const loaded = (items: Finding[]): FindingsState => findingsReducer(initialFindings, { type: 'load', findings: items });
const status = (s: FindingsState, id: string) => s.items.find((f) => f.id === id)?.status;

describe('findings reducer', () => {
  test('accept sets the status and records the pending review', () => {
    const s = findingsReducer(loaded([finding('a')]), { type: 'review', id: 'a', input: { decision: 'accepted' } });
    expect(status(s, 'a')).toBe('accepted');
    expect(s.pending).toEqual({ id: 'a', prevStatus: 'pending', input: { decision: 'accepted' } });
  });

  test('reject then undo restores the previous status', () => {
    let s = findingsReducer(loaded([finding('a')]), { type: 'review', id: 'a', input: { decision: 'rejected', reason: 'not_supported' } });
    expect(status(s, 'a')).toBe('rejected');
    s = findingsReducer(s, { type: 'undo' });
    expect(status(s, 'a')).toBe('pending');
    expect(s.pending).toBeNull();
  });

  test('undo restores the status from before the latest decision', () => {
    let s = loaded([finding('a', { status: 'accepted' })]);
    s = findingsReducer(s, { type: 'review', id: 'a', input: { decision: 'rejected', reason: 'duplicate' } });
    s = findingsReducer(s, { type: 'undo' });
    expect(status(s, 'a')).toBe('accepted');
  });

  test('a reload during the undo window keeps the local decision', () => {
    let s = findingsReducer(loaded([finding('a')]), { type: 'review', id: 'a', input: { decision: 'accepted' } });
    s = findingsReducer(s, { type: 'load', findings: [finding('a'), finding('b')] });
    expect(status(s, 'a')).toBe('accepted');
    expect(s.items).toHaveLength(2);
  });

  test('a failed save rolls back', () => {
    let s = findingsReducer(loaded([finding('a')]), { type: 'review', id: 'a', input: { decision: 'accepted' } });
    s = findingsReducer(s, { type: 'failed', id: 'a', prevStatus: 'pending' });
    expect(status(s, 'a')).toBe('pending');
    expect(s.pending).toBeNull();
  });

  test('committed clears only the matching pending review', () => {
    let s = findingsReducer(loaded([finding('a'), finding('b')]), { type: 'review', id: 'b', input: { decision: 'accepted' } });
    expect(findingsReducer(s, { type: 'committed', id: 'a' }).pending?.id).toBe('b');
    s = findingsReducer(s, { type: 'committed', id: 'b' });
    expect(s.pending).toBeNull();
    expect(status(s, 'b')).toBe('accepted');
  });
});

describe('filters', () => {
  const items = [
    finding('pending'),
    finding('accepted', { status: 'accepted' }),
    finding('rejected', { status: 'rejected', kind: 'treatment_gap' }),
    finding('resolved', { status: 'resolved' }),
    finding('unverified', { status: 'unverified', verified: false }),
  ];
  const ids = (xs: Finding[]) => xs.map((f) => f.id);

  test('unverified findings appear only under Needs check', () => {
    expect(ids(filterFindings(items, 'needs_check', null))).toEqual(['unverified']);
    for (const f of ['all', 'needs_review', 'accepted', 'rejected'] as const) {
      expect(ids(filterFindings(items, f, null))).not.toContain('unverified');
    }
  });

  test('a rejected unverified finding stays under Needs check', () => {
    const x = [finding('u', { status: 'rejected', verified: false })];
    expect(ids(filterFindings(x, 'rejected', null))).toEqual([]);
    expect(ids(filterFindings(x, 'needs_check', null))).toEqual(['u']);
  });

  test('status and kind filters', () => {
    expect(ids(filterFindings(items, 'all', null))).toEqual(['pending', 'accepted', 'rejected', 'resolved']);
    expect(ids(filterFindings(items, 'needs_review', null))).toEqual(['pending']);
    expect(ids(filterFindings(items, 'all', 'treatment_gap'))).toEqual(['rejected']);
  });
});
