// Ported from PaperChat tests/citations.test.ts (findPassageItems). PaperChat checked chunks against
// its own sample PDFs; here the same behaviours are checked against pdf.js-style text items.
import { describe, expect, test } from 'vitest';
import { findPassageItems, splitBySpan, squash } from '@/lib/citations';

const sorted = (s: Set<number>) => [...s].sort((a, b) => a - b);

describe('squash', () => {
  test('folds case, punctuation, whitespace and ligatures', () => {
    expect(squash('Work status: TTD.')).toBe('workstatusttd');
    expect(squash('ﬁle  ﬂoor')).toBe('filefloor');
  });
});

describe('findPassageItems', () => {
  // pdf.js splits a page into runs; marked-content entries come through as empty strings.
  const items = [
    'PRIMARY TREATING PHYSICIAN’S PROGRESS REPORT (PR-2)', '',
    'Date of service: 04/02/2026', ' ',
    'Work status: temporarily totally', ' ', 'disabled (TTD) until next visit.',
    'Next visit: 4 weeks.',
  ];

  test('finds a passage that spans several items, including the space items between them', () => {
    const hit = findPassageItems(items, 'Work status: temporarily totally disabled (TTD) until next visit.');
    expect(sorted(hit)).toEqual([4, 5, 6]);
  });

  test('keeps indexes aligned with react-pdf itemIndex when there are empty items', () => {
    const hit = findPassageItems(items, 'Date of service: 04/02/2026');
    expect(sorted(hit)).toEqual([2]);
  });

  test('ignores differences in case, punctuation and line breaks', () => {
    const hit = findPassageItems(items, 'work status temporarily\ntotally disabled TTD');
    expect(sorted(hit)).toEqual([4, 5, 6]);
  });

  test('matches through characters the page never contains (OCR or encoding differences)', () => {
    // The quote has "§" that pdf.js never produced; the pieces either side still match in order.
    const page = ['Patient reports he returned to modified duty at work this week, light picking only.'];
    const hit = findPassageItems(page, 'Patient reports he returned to modified § duty at work this week, light picking only.');
    expect(sorted(hit)).toEqual([0]);
  });

  test('returns nothing when the passage is not on the page', () => {
    expect(findPassageItems(items, 'Patient states he is working full duty without restrictions.').size).toBe(0);
  });

  test('returns nothing for an empty passage or a page with no text layer', () => {
    expect(findPassageItems(items, '  ').size).toBe(0);
    expect(findPassageItems(['', '', ''], 'Work status').size).toBe(0);
  });

  test('does not accept a weak partial match', () => {
    // Only the first few words are on the page; most of the passage is not.
    const hit = findPassageItems(['Work status: modified duty.'], 'Work status: temporarily totally disabled until the next visit in four weeks');
    expect(hit.size).toBe(0);
  });
});

describe('splitBySpan', () => {
  test('splits on the backend offsets', () => {
    expect(splitBySpan('abc QUOTE def', 4, 9)).toEqual(['abc ', 'QUOTE', ' def']);
  });
  test('returns the whole text when offsets are missing or out of range', () => {
    expect(splitBySpan('abc', null, null)).toEqual(['abc', '', '']);
    expect(splitBySpan('abc', 2, 10)).toEqual(['abc', '', '']);
  });
});
