'use client';
import { useEffect, useRef } from 'react';
import { SHORTCUTS } from '@/lib/keyboard';
import { Button } from '../ui/Button';

export function ShortcutSheet({ onClose }: { onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    d?.showModal();
    return () => d?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      aria-labelledby="shortcuts-title"
      className="m-auto w-[min(420px,calc(100vw-32px))] rounded-md border border-line-strong bg-surface p-4 text-ink backdrop:bg-[rgba(17,24,39,0.3)]"
    >
      <h2 id="shortcuts-title" className="text-section font-semibold">Keyboard shortcuts</h2>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
        {SHORTCUTS.map(([k, v]) => (
          <div key={k} className="contents">
            <dt><kbd className="rounded border border-line-strong bg-subtle px-1.5 font-mono text-label">{k}</kbd></dt>
            <dd className="text-secondary">{v}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 text-label text-muted">Shortcuts are off while you type in a field.</p>
      <div className="mt-3 flex justify-end"><Button onClick={onClose}>Close</Button></div>
    </dialog>
  );
}
