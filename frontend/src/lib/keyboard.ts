// Review shortcuts for the Findings tab (UI-4). Pure, so it is unit tested.

export type KeyAction =
  | { type: 'next' } | { type: 'prev' } | { type: 'open' } | { type: 'accept' } | { type: 'reject' }
  | { type: 'prevCitation' } | { type: 'nextCitation' } | { type: 'help' } | { type: 'escape' }
  | { type: 'reason'; index: number };

export interface KeyLike {
  key: string; ctrlKey?: boolean; metaKey?: boolean; altKey?: boolean; target?: EventTarget | null;
}

/** True when the user is typing, so shortcuts must not fire. */
export function isTypingTarget(target: EventTarget | null | undefined): boolean {
  const el = target as (HTMLElement & { isContentEditable?: boolean }) | null | undefined;
  if (!el || typeof el.tagName !== 'string') return false;
  const tag = el.tagName.toLowerCase();
  return tag === 'input' || tag === 'textarea' || tag === 'select' || !!el.isContentEditable;
}

export const SHORTCUTS: [string, string][] = [
  ['J / K', 'Next / previous finding'],
  ['O', 'Open the first citation'],
  ['[ / ]', 'Previous / next citation'],
  ['A', 'Accept'],
  ['R', 'Reject, then 1 to 5 to pick the reason'],
  ['Esc', 'Close a menu or this sheet'],
  ['?', 'Show this sheet'],
];

/** `rejecting` is true while the reject reason menu is open, so 1 to 5 pick a reason. */
export function keyAction(e: KeyLike, rejecting = false): KeyAction | null {
  if (isTypingTarget(e.target)) return null;
  if (e.key === 'Escape') return { type: 'escape' };
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  if (rejecting && /^[1-5]$/.test(e.key)) return { type: 'reason', index: Number(e.key) - 1 };
  switch (e.key) {
    case 'j': case 'J': return { type: 'next' };
    case 'k': case 'K': return { type: 'prev' };
    case 'o': case 'O': return { type: 'open' };
    case 'a': case 'A': return { type: 'accept' };
    case 'r': case 'R': return { type: 'reject' };
    case '[': return { type: 'prevCitation' };
    case ']': return { type: 'nextCitation' };
    case '?': return { type: 'help' };
    default: return null;
  }
}
