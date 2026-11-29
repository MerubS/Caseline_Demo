import { Button } from './Button';

export function SkeletonRows({ rows = 5, label = 'Loading' }: { rows?: number; label?: string }) {
  return (
    <div role="status" aria-label={label} className="flex flex-col gap-2 p-4">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex flex-col gap-1.5 rounded-md border border-line bg-surface p-3">
          <div className="skeleton h-4 w-1/3" />
          <div className="skeleton h-3 w-11/12" />
          <div className="skeleton h-3 w-2/3" />
        </div>
      ))}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="m-4 flex flex-wrap items-center justify-between gap-3 rounded-md border border-[#F6C7C2] bg-bad-tint p-3 text-bad">
      <span>{message}</span>
      {onRetry && <Button size="sm" onClick={onRetry}>Retry</Button>}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="m-4 rounded-md border border-dashed border-line-strong bg-surface p-6 text-center">
      <p className="text-section font-semibold">{title}</p>
      {children && <div className="mt-1 text-secondary">{children}</div>}
    </div>
  );
}

/** Amber note for a partial result (e.g. a run that stopped at a limit). */
export function PartialNote({ children }: { children: React.ReactNode }) {
  return <div className="mx-4 mt-3 rounded-md border border-[#F5DFA8] bg-warn-tint px-3 py-2 text-warn">{children}</div>;
}
