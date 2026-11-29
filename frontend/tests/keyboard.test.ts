import { describe, expect, test } from 'vitest';
import { isTypingTarget, keyAction } from '@/lib/keyboard';

// Minimal stand-ins for DOM elements (tests run in node).
const el = (tagName: string, isContentEditable = false) => ({ tagName, isContentEditable }) as unknown as EventTarget;

describe('keyboard', () => {
  test('maps review keys', () => {
    expect(keyAction({ key: 'j' })).toEqual({ type: 'next' });
    expect(keyAction({ key: 'K' })).toEqual({ type: 'prev' });
    expect(keyAction({ key: 'o' })).toEqual({ type: 'open' });
    expect(keyAction({ key: 'a' })).toEqual({ type: 'accept' });
    expect(keyAction({ key: 'r' })).toEqual({ type: 'reject' });
    expect(keyAction({ key: '[' })).toEqual({ type: 'prevCitation' });
    expect(keyAction({ key: ']' })).toEqual({ type: 'nextCitation' });
    expect(keyAction({ key: '?' })).toEqual({ type: 'help' });
  });

  test('ignores every key while focus is in an input, textarea, select or editable element', () => {
    for (const target of [el('INPUT'), el('TEXTAREA'), el('SELECT'), el('DIV', true)]) {
      expect(isTypingTarget(target)).toBe(true);
      for (const key of ['j', 'k', 'a', 'r', 'o', '[', ']', '?', '2', 'Escape']) {
        expect(keyAction({ key, target }, true)).toBeNull();
      }
    }
  });

  test('works when focus is on a button or the page', () => {
    expect(keyAction({ key: 'a', target: el('BUTTON') })).toEqual({ type: 'accept' });
    expect(keyAction({ key: 'a', target: null })).toEqual({ type: 'accept' });
  });

  test('1 to 5 pick a reason only while the reject menu is open', () => {
    expect(keyAction({ key: '2' })).toBeNull();
    expect(keyAction({ key: '2' }, true)).toEqual({ type: 'reason', index: 1 });
    expect(keyAction({ key: '6' }, true)).toBeNull();
  });

  test('leaves browser shortcuts alone', () => {
    expect(keyAction({ key: 'r', ctrlKey: true })).toBeNull();
    expect(keyAction({ key: 'a', metaKey: true })).toBeNull();
  });
});
