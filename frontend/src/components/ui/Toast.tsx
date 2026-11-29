export interface ToastMessage { id: number; text: string; tone?: 'info' | 'error'; onUndo?: () => void }

/** Bottom-left toast region; always mounted so screen readers hear updates. */
export function Toasts({ toasts, onDismiss }: { toasts: ToastMessage[]; onDismiss: (id: number) => void }) {
  return (
    <div aria-live="polite" role="status" className="pointer-events-none fixed bottom-4 left-4 z-50 flex flex-col gap-2">
      {toasts.map((t) => (
        <div
          key={t.id}
          className={`pointer-events-auto flex items-center gap-3 rounded-md border px-3 py-2 ${
            t.tone === 'error' ? 'border-[#F6C7C2] bg-bad-tint text-bad' : 'border-[#1F2937] bg-ink text-white'
          }`}
        >
          <span>{t.text}</span>
          {t.onUndo && (
            <button type="button" onClick={t.onUndo} className="min-h-8 rounded px-2 font-semibold text-[#AFC3FF] underline-offset-2 hover:underline">
              Undo
            </button>
          )}
          <button type="button" onClick={() => onDismiss(t.id)} className={`min-h-8 rounded px-2 ${t.tone === 'error' ? 'text-bad hover:bg-surface' : 'text-[#E5E7EB] hover:bg-[#1F2937]'}`}>
            Close
          </button>
        </div>
      ))}
    </div>
  );
}
