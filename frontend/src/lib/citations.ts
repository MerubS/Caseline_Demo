// Passage highlighting, ported from PaperChat (src/lib/citations.ts). Pure functions, unit tested.

/**
 * Normalizes text so output from different PDF extractors lines up: folds
 * ligatures and math letters (NFKC), lowercases, keeps only letters and digits.
 */
export function squash(s: string): string {
  return s.normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');
}

/**
 * Given the text items of one PDF page (as pdf.js returns them) and a passage,
 * returns the indexes of the items that make up that passage.
 *
 * Text is normalized first (see squash). If the passage still isn't found as a
 * whole (e.g. OCR noise or characters the extractors decoded differently),
 * the passage is split wherever it has a character that never appears on the
 * page and into 30-character windows, and the windows are matched in order.
 */
export function findPassageItems(items: string[], passage: string): Set<number> {
  const result = new Set<number>();

  // Build the normalized page text and remember where each item sits in it.
  let pageText = '';
  const spans: Array<[number, number]> = [];
  for (const item of items) {
    const s = squash(item);
    spans.push([pageText.length, pageText.length + s.length]);
    pageText += s;
  }

  const range = locate(pageText, passage);
  if (!range) return result;
  const [start, end] = range;

  spans.forEach(([s, e], i) => {
    if (e > s && s < end && e > start) result.add(i);
  });
  // Also include the space/punctuation-only items in between, so the highlight is continuous.
  if (result.size) {
    const lo = Math.min(...result), hi = Math.max(...result);
    for (let i = lo; i <= hi; i++) result.add(i);
  }
  return result;
}

function locate(pageText: string, passage: string): [number, number] | null {
  const target = squash(passage);
  if (!target) return null;

  const exact = pageText.indexOf(target);
  if (exact !== -1) return [exact, exact + target.length];

  // Split on characters the page never contains, then match the pieces in order.
  const pageChars = new Set(pageText);
  // Then cut long pieces into 30-character windows, so text the extractors order differently
  // only costs the windows it touches.
  const pieces = target.split('').reduce<string[]>((acc, ch) => {
    if (pageChars.has(ch)) acc[acc.length - 1] += ch;
    else if (acc[acc.length - 1] !== '') acc.push('');
    return acc;
  }, ['']).flatMap((p) => p.match(/.{1,30}/gu) ?? []).filter((p) => p.length >= 8);
  if (!pieces.length) return null;

  const maxGap = 120; // allowed unmatched characters between pieces
  let best: { start: number; end: number; covered: number } | null = null;

  // Try each occurrence of the first long piece as a starting point.
  let from = 0;
  for (let tries = 0; tries < 20; tries++) {
    const first = pageText.indexOf(pieces[0], from);
    if (first === -1) break;
    let cursor = first + pieces[0].length;
    let covered = pieces[0].length;
    for (const piece of pieces.slice(1)) {
      const at = pageText.indexOf(piece, cursor);
      if (at === -1 || at - cursor > maxGap) continue;
      cursor = at + piece.length;
      covered += piece.length;
    }
    if (!best || covered > best.covered) best = { start: first, end: cursor, covered };
    from = first + 1;
  }

  // Require most of the passage's matchable text to be found.
  const matchable = pieces.reduce((n, p) => n + p.length, 0);
  if (!best || best.covered < matchable * 0.6) return null;
  return [best.start, best.end];
}

/** Splits page text into [before, highlighted, after] using the backend's character offsets. */
export function splitBySpan(text: string, start: number | null, end: number | null): [string, string, string] {
  if (start === null || end === null || start < 0 || end > text.length || start >= end) return [text, '', ''];
  return [text.slice(0, start), text.slice(start, end), text.slice(end)];
}

export function escapeHtml(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}
