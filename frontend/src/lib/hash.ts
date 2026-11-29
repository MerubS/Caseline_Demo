// The URL hash holds the selected tab and finding (e.g. #findings/i02) so views can be linked.
export type TabId = 'findings' | 'timeline' | 'missing' | 'changes' | 'trace';
const TABS: TabId[] = ['findings', 'timeline', 'missing', 'changes', 'trace'];

export function parseHash(hash: string): { tab: TabId; findingId: string | null } {
  const [tab, id] = hash.replace(/^#/, '').split('/');
  return {
    tab: (TABS as string[]).includes(tab) ? (tab as TabId) : 'findings',
    findingId: tab === 'findings' && id ? decodeURIComponent(id) : null,
  };
}

export const toHash = (tab: TabId, findingId?: string | null) =>
  `#${tab}${tab === 'findings' && findingId ? `/${encodeURIComponent(findingId)}` : ''}`;
