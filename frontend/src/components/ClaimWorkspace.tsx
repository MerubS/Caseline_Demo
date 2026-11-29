'use client';
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { api } from '@/lib/api';
import { CLAIM_ID } from '@/lib/config';
import { filterFindings, findingsReducer, initialFindings, needsCheck } from '@/lib/findings';
import { REJECT_REASONS } from '@/lib/format';
import { parseHash, toHash, type TabId } from '@/lib/hash';
import type { AgentStep, Citation, Finding, FindingStatus, ReviewInput, Run } from '@/lib/types';
import { useApi } from '@/lib/useApi';
import { ChangesTab } from './changes/ChangesTab';
import { ClaimHeader } from './ClaimHeader';
import { FindingsTab } from './findings/FindingsTab';
import { MissingTab } from './missing/MissingTab';
import { AddRecordsModal } from './records/AddRecordsModal';
import { Tabs, type TabDef } from './Tabs';
import { TimelineTab } from './timeline/TimelineTab';
import { TraceTab } from './trace/TraceTab';
import { ErrorState, SkeletonRows } from './ui/States';
import { Toasts, type ToastMessage } from './ui/Toast';
import { Viewer, type ViewerTarget } from './viewer/Viewer';

const RUN_KEY = `firstpass.run.${CLAIM_ID}`;
const UNDO_MS = 5000;
const message = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong.');

function storage(): Storage | null {
  try { return window.localStorage; } catch { return null; }
}

export function ClaimWorkspace() {
  const claimQ = useApi(() => api.getClaim(CLAIM_ID), []);
  const docsQ = useApi(() => api.getDocuments(CLAIM_ID), []);
  const timelineQ = useApi(() => api.getTimeline(CLAIM_ID), []);
  const missingQ = useApi(() => api.getMissingRecords(CLAIM_ID), []);

  // ---- Tab and selected finding live in the URL hash ----
  const [nav, setNav] = useState<{ tab: TabId; findingId: string | null }>({ tab: 'findings', findingId: null });
  useEffect(() => {
    const sync = () => setNav(parseHash(window.location.hash));
    sync();
    window.addEventListener('hashchange', sync);
    return () => window.removeEventListener('hashchange', sync);
  }, []);
  const navigate = useCallback((tab: TabId, findingId: string | null = null) => {
    const h = toHash(tab, findingId);
    if (window.location.hash !== h) window.history.replaceState(null, '', h);
    setNav({ tab, findingId });
  }, []);

  // ---- Toasts ----
  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const toastSeq = useRef(0);
  const dismiss = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const toast = useCallback((t: Omit<ToastMessage, 'id'>, ms = UNDO_MS) => {
    const id = ++toastSeq.current;
    setToasts((all) => [...all.slice(-2), { ...t, id }]);
    setTimeout(() => dismiss(id), ms);
    return id;
  }, [dismiss]);

  // ---- Run, trace and findings ----
  const [run, setRun] = useState<Run | null>(null);
  const [steps, setSteps] = useState<AgentStep[]>([]);
  const [runError, setRunError] = useState<string | null>(null);
  const [findings, dispatch] = useReducer(findingsReducer, initialFindings);
  const [findingsLoading, setFindingsLoading] = useState(false);
  const [restoring, setRestoring] = useState(true);
  const stepsRef = useRef(steps);
  stepsRef.current = steps;

  const loadRun = useCallback(async (runId: string) => {
    setFindingsLoading(true);
    try {
      const [r, s, f] = await Promise.all([api.getRun(runId), api.getSteps(runId, 0), api.getFindings(runId)]);
      setRun(r);
      setSteps(s);
      dispatch({ type: 'load', findings: f });
      setRunError(null);
    } catch (e) {
      setRunError(message(e));
      throw e;
    } finally {
      setFindingsLoading(false);
    }
  }, []);

  // Reopen the last run for this claim (kept in this browser only).
  useEffect(() => {
    const id = storage()?.getItem(RUN_KEY);
    if (!id) { setRestoring(false); return; }
    loadRun(id)
      .catch(() => { storage()?.removeItem(RUN_KEY); setRun(null); setRunError(null); })
      .finally(() => setRestoring(false));
  }, [loadRun]);

  // Poll every second while the run is going.
  useEffect(() => {
    if (!run || run.status !== 'running') return;
    let busy = false;
    const t = setInterval(async () => {
      if (busy) return;
      busy = true;
      try {
        const after = stepsRef.current.at(-1)?.seq ?? 0;
        const [r, s, f] = await Promise.all([api.getRun(run.id), api.getSteps(run.id, after), api.getFindings(run.id)]);
        if (s.length) setSteps((old) => [...old, ...s.filter((x) => x.seq > (old.at(-1)?.seq ?? 0))]);
        dispatch({ type: 'load', findings: f });
        setRunError(null);
        if (r.status !== 'running') {
          const checks = f.filter(needsCheck).length;
          toast({ text: `Review ${r.status === 'done' ? 'finished' : 'stopped'}: ${f.length - checks} findings, ${checks} to check.` });
        }
        setRun(r);
      } catch (e) {
        setRunError(message(e));
      } finally {
        busy = false;
      }
    }, 1000);
    return () => clearInterval(t);
  }, [run, toast]);

  const startRun = async () => {
    try {
      const r = await api.startRun(CLAIM_ID);
      storage()?.setItem(RUN_KEY, r.id);
      setRun(r);
      setSteps([]);
      dispatch({ type: 'load', findings: [] });
      navigate('trace');
    } catch (e) {
      toast({ text: `Could not start the review. ${message(e)}`, tone: 'error' });
    }
  };

  // ---- Review: optimistic, sent after the 5-second undo window ----
  const pendingRef = useRef<{ id: string; input: ReviewInput; prevStatus: FindingStatus; timer: number; toastId: number } | null>(null);
  const itemsRef = useRef(findings.items);
  itemsRef.current = findings.items;

  const commit = useCallback(() => {
    const p = pendingRef.current;
    if (!p) return;
    pendingRef.current = null;
    clearTimeout(p.timer);
    dismiss(p.toastId);
    api.reviewFinding(p.id, p.input)
      .then(() => dispatch({ type: 'committed', id: p.id }))
      .catch((e) => {
        dispatch({ type: 'failed', id: p.id, prevStatus: p.prevStatus });
        toast({ text: `Could not save the review. ${message(e)}`, tone: 'error' });
      });
  }, [dismiss, toast]);

  const undo = useCallback(() => {
    const p = pendingRef.current;
    if (!p) return;
    pendingRef.current = null;
    clearTimeout(p.timer);
    dismiss(p.toastId);
    dispatch({ type: 'undo' });
  }, [dismiss]);

  const review = useCallback((id: string, input: ReviewInput) => {
    const f = itemsRef.current.find((x) => x.id === id);
    if (!f) return;
    commit(); // send any earlier decision first
    dispatch({ type: 'review', id, input });
    const label = input.decision === 'accepted' ? 'Accepted' : `Rejected: ${REJECT_REASONS.find((r) => r.value === input.reason)?.label ?? 'no reason'}`;
    const toastId = toast({ text: label, onUndo: undo }, UNDO_MS + 500);
    pendingRef.current = { id, input, prevStatus: f.status, timer: window.setTimeout(commit, UNDO_MS), toastId };
  }, [commit, toast, undo]);

  // Send a pending decision if the page is closed during the undo window.
  useEffect(() => {
    window.addEventListener('pagehide', commit);
    return () => window.removeEventListener('pagehide', commit);
  }, [commit]);

  // ---- Viewer ----
  const [target, setTarget] = useState<ViewerTarget | null>(null);
  const [active, setActive] = useState<{ findingId: string; index: number } | null>(null);
  const [viewerOpen, setViewerOpen] = useState(false);

  const openCitation = useCallback((f: Finding, index: number) => {
    const c = f.citations[index];
    if (!c) return;
    setActive({ findingId: f.id, index });
    setTarget({ citation: c, index, total: f.citations.length, nonce: Date.now() });
    setViewerOpen(true);
  }, []);
  const stepCitation = (delta: 1 | -1) => {
    if (!active) return;
    const f = findings.items.find((x) => x.id === active.findingId);
    if (!f) return;
    const i = Math.min(f.citations.length - 1, Math.max(0, active.index + delta));
    if (i !== active.index) openCitation(f, i);
  };
  const openQuote = (c: Citation) => {
    setActive(null);
    setTarget({ citation: c, nonce: Date.now() });
    setViewerOpen(true);
  };
  const openPage = (page: number, quote = '') =>
    openQuote({ page, quote, spanStart: null, spanEnd: null, verified: !!quote });

  // Default selection: the first finding in the main list.
  const selectedId = nav.findingId ?? filterFindings(findings.items, 'all', null)[0]?.id ?? null;

  const [addOpen, setAddOpen] = useState(false);

  const claim = claimQ.data;
  const visibleCount = useMemo(() => filterFindings(findings.items, 'all', null).length, [findings.items]);
  const tabs: TabDef[] = [
    { id: 'findings', label: 'Findings', count: run ? visibleCount : undefined },
    { id: 'timeline', label: 'Timeline' },
    { id: 'missing', label: 'Missing records', count: missingQ.data?.filter((m) => !m.resolvedBy).length },
    { id: 'changes', label: 'What changed' },
    { id: 'trace', label: 'Agent trace' },
  ];

  if (claimQ.error) return <main><ErrorState message={`Could not load the claim. ${claimQ.error.message}`} onRetry={claimQ.reload} /></main>;
  if (!claim) return <main aria-busy="true"><SkeletonRows rows={4} label="Loading claim" /></main>;

  const runState = !run ? 'none' : run.status === 'cancelled' ? 'failed' : run.status;
  const running = run?.status === 'running';

  return (
    <main>
      <ClaimHeader claim={claim} running={running} onAddRecords={() => setAddOpen(true)} onRun={startRun} />
      <p className="sr-only" aria-live="polite">
        {run ? (running ? `Review running, step ${steps.length}.` : `Review ${runState}. ${visibleCount} findings.`) : ''}
      </p>

      <div className="wide:grid wide:h-[calc(100vh-3rem)] wide:grid-cols-[45fr_55fr]">
        <div className="flex min-h-[60vh] min-w-0 flex-col wide:min-h-0 wide:border-r wide:border-line">
          <Tabs tabs={tabs} current={nav.tab} onChange={(t) => navigate(t, t === 'findings' ? nav.findingId : null)} />
          <div id={`panel-${nav.tab}`} role="tabpanel" aria-labelledby={`tab-${nav.tab}`} className="min-h-0 flex-1 overflow-auto">
            {nav.tab === 'findings' && (
              <FindingsTab
                findings={findings.items}
                runState={restoring ? 'running' : runState}
                loading={findingsLoading || restoring}
                error={runError && !running ? runError : null}
                onRetry={() => run && loadRun(run.id).catch(() => undefined)}
                selectedId={selectedId}
                onSelect={(id) => navigate('findings', id)}
                active={active}
                onOpenCitation={openCitation}
                onStepCitation={stepCitation}
                onReview={review}
                onNotice={(text) => toast({ text })}
              />
            )}
            {nav.tab === 'timeline' && (
              <TimelineTab
                events={timelineQ.data}
                documents={docsQ.data}
                loading={timelineQ.loading || docsQ.loading}
                error={timelineQ.error || docsQ.error ? 'Could not load the timeline.' : null}
                onRetry={() => { timelineQ.reload(); docsQ.reload(); }}
                onOpen={openPage}
              />
            )}
            {nav.tab === 'missing' && (
              <MissingTab
                records={missingQ.data}
                batches={claim.batches}
                loading={missingQ.loading}
                error={missingQ.error ? 'Could not load missing records.' : null}
                onRetry={missingQ.reload}
                onOpen={openQuote}
                onOpenPage={(n) => openPage(n)}
              />
            )}
            {nav.tab === 'changes' && (
              <ChangesTab claim={claim} findings={findings.items} hasRun={!!run} missing={missingQ.data} onOpenFinding={(id) => {
                navigate('findings', id);
                const f = findings.items.find((x) => x.id === id);
                if (f) openCitation(f, 0);
              }} />
            )}
            {nav.tab === 'trace' && (
              <TraceTab run={run} steps={steps} error={runError} onRetry={() => run && loadRun(run.id).catch(() => undefined)} />
            )}
          </div>
        </div>

        {/* Viewer: sticky right column at >=1100px, slide-over below that. */}
        <div
          className={`fixed inset-y-0 right-0 z-40 w-full max-w-[720px] border-l border-line-strong transition-transform duration-200 motion-reduce:transition-none ${
            viewerOpen ? 'translate-x-0' : 'invisible translate-x-full'
          } wide:visible wide:static wide:z-auto wide:max-w-none wide:min-h-0 wide:translate-x-0 wide:border-l-0`}
        >
          {docsQ.data ? (
            <Viewer
              claim={claim}
              documents={docsQ.data}
              target={target}
              onPrevCitation={active ? () => stepCitation(-1) : undefined}
              onNextCitation={active ? () => stepCitation(1) : undefined}
              onClose={() => setViewerOpen(false)}
            />
          ) : docsQ.error ? (
            <ErrorState message="Could not load documents for the viewer." onRetry={docsQ.reload} />
          ) : (
            <div className="h-full bg-surface"><SkeletonRows rows={1} label="Loading viewer" /></div>
          )}
        </div>
      </div>

      {addOpen && (
        <AddRecordsModal
          claimId={claim.id}
          nextBatchNo={claim.batches.length + 1}
          onClose={() => setAddOpen(false)}
          onIngested={() => { if (api.mode === 'http') { claimQ.reload(); docsQ.reload(); timelineQ.reload(); missingQ.reload(); } }}
        />
      )}
      <Toasts toasts={toasts} onDismiss={dismiss} />
    </main>
  );
}
