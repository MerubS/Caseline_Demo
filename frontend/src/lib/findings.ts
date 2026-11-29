// Findings state for the review flow: optimistic review with undo, and the list filters.
import type { Finding, FindingKind, FindingStatus, ReviewInput } from './types';

export type FindingFilter = 'all' | 'needs_review' | 'accepted' | 'rejected' | 'needs_check';

export const FILTERS: { value: FindingFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'needs_review', label: 'Needs review' },
  { value: 'accepted', label: 'Accepted' },
  { value: 'rejected', label: 'Rejected' },
  { value: 'needs_check', label: 'Needs check' },
];

export interface PendingReview { id: string; prevStatus: FindingStatus; input: ReviewInput }
export interface FindingsState { items: Finding[]; pending: PendingReview | null }

export type FindingsAction =
  | { type: 'load'; findings: Finding[] }
  | { type: 'review'; id: string; input: ReviewInput }
  | { type: 'undo' }
  | { type: 'committed'; id: string }
  | { type: 'failed'; id: string; prevStatus: FindingStatus };

export const initialFindings: FindingsState = { items: [], pending: null };

const setStatus = (items: Finding[], id: string, status: FindingStatus) =>
  items.map((f) => (f.id === id ? { ...f, status } : f));

export function findingsReducer(state: FindingsState, action: FindingsAction): FindingsState {
  switch (action.type) {
    case 'load': {
      // Keep the local decision for a review that has not been sent yet.
      const p = state.pending;
      const items = p ? setStatus(action.findings, p.id, p.input.decision) : action.findings;
      return { ...state, items };
    }
    case 'review': {
      const f = state.items.find((x) => x.id === action.id);
      if (!f) return state;
      return {
        items: setStatus(state.items, action.id, action.input.decision),
        pending: { id: action.id, prevStatus: f.status, input: action.input },
      };
    }
    case 'undo': {
      const p = state.pending;
      if (!p) return state;
      return { items: setStatus(state.items, p.id, p.prevStatus), pending: null };
    }
    case 'committed':
      return state.pending?.id === action.id ? { ...state, pending: null } : state;
    case 'failed':
      return {
        items: setStatus(state.items, action.id, action.prevStatus),
        pending: state.pending?.id === action.id ? null : state.pending,
      };
  }
}

/** Unverified findings only ever show under "Needs check" (CIT-3, REV-2). */
export const needsCheck = (f: Finding) => !f.verified || f.status === 'unverified';

export function matchesFilter(f: Finding, filter: FindingFilter): boolean {
  if (filter === 'needs_check') return needsCheck(f);
  if (needsCheck(f)) return false;
  switch (filter) {
    case 'all': return true;
    case 'needs_review': return f.status === 'pending';
    case 'accepted': return f.status === 'accepted';
    case 'rejected': return f.status === 'rejected';
  }
}

export function filterFindings(items: Finding[], filter: FindingFilter, kind: FindingKind | null): Finding[] {
  return items.filter((f) => matchesFilter(f, filter) && (!kind || f.kind === kind));
}
