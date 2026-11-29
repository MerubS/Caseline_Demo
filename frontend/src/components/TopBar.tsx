'use client';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { api } from '@/lib/api';
import { CLAIM_ID } from '@/lib/config';
import { useApi } from '@/lib/useApi';

export function TopBar() {
  const path = usePathname();
  const claim = useApi(() => api.getClaim(CLAIM_ID), []);
  return (
    <header className="sticky top-0 z-30 border-b border-line bg-surface">
      <div className="flex min-h-12 flex-wrap items-center gap-x-4 gap-y-1 px-4 py-1.5">
        <Link href="/" className="text-section font-semibold text-ink">First Pass</Link>
        <label className="flex items-center gap-2 text-label text-muted">
          <span className="sr-only sm:not-sr-only">Claim</span>
          <select
            className="h-8 max-w-[11rem] truncate rounded-md sm:max-w-[18rem] border border-line-strong bg-surface px-2 text-body text-ink"
            defaultValue={CLAIM_ID}
          >
            <option value={CLAIM_ID}>{claim.data?.title ?? 'Loading claim'}</option>
          </select>
        </label>
        <span
          className="rounded border border-[#F5DFA8] bg-warn-tint px-1.5 py-px text-label font-medium text-warn"
          title="All names, claims and records are fictional. Not real patient data."
        >
          Synthetic data
        </span>
        <nav className="ml-auto flex items-center gap-1" aria-label="Main">
          <Link href="/" aria-current={path === '/' ? 'page' : undefined} className={`rounded px-2 py-1 ${path === '/' ? 'text-accent font-medium' : 'text-secondary hover:text-ink'}`}>Claim</Link>
          <Link href="/evals" aria-current={path?.startsWith('/evals') ? 'page' : undefined} className={`rounded px-2 py-1 ${path?.startsWith('/evals') ? 'text-accent font-medium' : 'text-secondary hover:text-ink'}`}>Evals</Link>
        </nav>
      </div>
    </header>
  );
}
