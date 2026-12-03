// Builds src/fixtures/file_a.json (the mock API's data) from the synthetic answer key and case facts.
// Runs on predev/prebuild. The answer key is right by construction (data/README.md), so the mock is too.
//
//   node scripts/build-fixtures.mjs
import { copyFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parse } from 'yaml';

const here = dirname(fileURLToPath(import.meta.url));
const caseDir = join(here, '..', '..', 'data', 'cases', 'file_a');

const NON_PROVIDER_NAMES = { claims_admin: 'Sierra Claims Services' };

/** Extra finding that fails citation verification, so the "Needs check" state is visible. */
const UNVERIFIED = {
  id: 'u01',
  kind: 'work_status_conflict',
  title: 'Therapy note may record full duty while the 03/18/2026 PR-2 limits lifting to 10 lbs',
  rationale:
    'The therapy note for visit 5 appears to say he was working without restrictions, which would conflict with the modified duty in the PR-2 of the next day.',
  suggestedAction: 'Read the therapy note on p. 12 before relying on this.',
  page: 12,
  quote: 'Patient states he is working full duty without restrictions.',
  reason: 'best match 62 below 90',
};

/**
 * @param {any} key   parsed answer_key.json
 * @param {any} facts parsed case_facts.yaml
 * @param {{ pdfs?: Record<string, boolean> }} [opts] which batch PDFs are available under /pdfs/
 * @returns {import('../src/lib/types').Fixture}
 */
export function buildFixture(key, facts, opts = {}) {
  const pdfs = opts.pdfs ?? {};
  const providers = Object.fromEntries(facts.providers.map((p) => [p.id, p]));
  const providerName = (id) => (id ? providers[id]?.name ?? NON_PROVIDER_NAMES[id] ?? null : null);
  const authorName = (id) =>
    providers[id] ? `${providers[id].name}, ${providers[id].facility}`
      : id === 'claimant' ? `${facts.case.claimant.name} (claimant)`
      : id === 'employer' ? facts.case.employer.name
      : NON_PROVIDER_NAMES[id] ?? id;
  const batchOfPage = (n) => key.batches.find((b) => n >= b.first_page && n <= b.last_page);
  const docOfPage = (n) => key.documents.find((d) => n >= d.first_page && n <= d.last_page);

  // Page text: every quote the key places on the page, so highlighting can be exercised.
  const quotesByPage = new Map();
  const place = (page, quote) => {
    const list = quotesByPage.get(page) ?? [];
    if (!list.includes(quote)) list.push(quote);
    quotesByPage.set(page, list);
  };
  for (const e of [...key.timeline, ...key.summarized_events]) place(e.page, e.quote);
  for (const r of key.references) place(r.page, r.quote);
  for (const f of key.findings) for (const ev of f.evidence) place(ev.page, ev.quote);

  const pages = [];
  for (let n = 1; n <= key.pages_total; n++) {
    const batch = batchOfPage(n);
    const doc = docOfPage(n);
    pages.push({
      n,
      batchId: batch.id,
      pageInBatch: n - batch.first_page + 1,
      documentId: doc.doc,
      text: (quotesByPage.get(n) ?? []).join('\n\n'),
      scanned: doc.render !== 'typed',
    });
  }

  const cite = (page, quote) => {
    const at = pages[page - 1].text.indexOf(quote);
    return { page, quote, spanStart: at >= 0 ? at : null, spanEnd: at >= 0 ? at + quote.length : null, verified: at >= 0 };
  };

  const claim = {
    id: facts.case.id,
    title: facts.case.title,
    claimant: facts.case.claimant.name,
    claimNumber: facts.case.claim_number,
    adjNumber: facts.case.adj_number,
    injuryDate: String(facts.case.date_of_injury),
    bodyParts: facts.case.body_parts,
    pagesTotal: key.pages_total,
    latestRunId: null,
    batches: key.batches.map((b) => ({
      id: b.id,
      label: b.label,
      received: b.received,
      firstPage: b.first_page,
      lastPage: b.last_page,
      status: 'done',
      pagesDone: b.last_page - b.first_page + 1,
      pagesFailed: 0,
      pdfUrl: pdfs[b.id] ? `/pdfs/${b.id}.pdf` : '',
    })),
  };

  const documents = key.documents.map((d) => ({
    id: d.doc,
    batchId: d.batch,
    docType: d.type,
    date: d.date,
    author: authorName(d.author),
    firstPage: d.first_page,
    lastPage: d.last_page,
    duplicateOf: d.duplicate_of,
  }));

  const event = (e) => ({
    id: e.event_id,
    date: e.date,
    type: e.type,
    provider: providerName(e.provider),
    workStatus: e.work_status,
    summary: e.summary,
    provenance: e.provenance,
    page: e.page,
    quote: e.quote,
    ...(e.original_event_id ? { originalEventId: e.original_event_id } : {}),
  });

  const findings = key.findings.map((f) => ({
    id: f.issue_id,
    kind: f.kind,
    title: f.title,
    rationale: rationaleFor(f),
    suggestedAction: f.action,
    citations: f.evidence.map((ev) => cite(ev.page, ev.quote)),
    verified: true,
    // A finding resolved by a batch already in the file shows as resolved.
    status: f.resolved_in ? 'resolved' : 'pending',
    batchId: f.detectable_in,
  }));
  findings.push({
    id: UNVERIFIED.id,
    kind: UNVERIFIED.kind,
    title: UNVERIFIED.title,
    rationale: UNVERIFIED.rationale,
    suggestedAction: UNVERIFIED.suggestedAction,
    citations: [{ page: UNVERIFIED.page, quote: UNVERIFIED.quote, spanStart: null, spanEnd: null, verified: false, reason: UNVERIFIED.reason }],
    verified: false,
    status: 'unverified',
    batchId: 'b1',
  });

  // Missing records: references with no matching document, or matched only by a later batch,
  // plus the RFA that never got a UR decision (i07).
  const factRefs = new Map(facts.documents.flatMap((d) => d.references ?? []).map((r) => [r.id, r]));
  const missingRecords = key.references
    .filter((r) => r.resolves_to === null || r.resolved_in !== r.batch)
    .map((r) => {
      const target = r.resolves_to ? key.documents.find((d) => d.doc === r.resolves_to) : null;
      return {
        id: r.ref_id,
        refType: r.ref_type,
        refDate: r.ref_date,
        provider: providers[factRefs.get(r.ref_id)?.ref_provider]?.facility ?? null,
        citation: cite(r.page, r.quote),
        resolvedBy: target ? { documentId: target.doc, page: target.first_page, batchId: target.batch } : null,
      };
    });
  const noUr = key.findings.find((f) => f.issue_id === 'i07');
  if (noUr) {
    missingRecords.push({
      id: 'i07-ur',
      refType: 'ur_decision',
      refDate: noUr.evidence[0] ? key.documents.find((d) => d.doc === noUr.evidence[0].doc)?.date ?? null : null,
      provider: NON_PROVIDER_NAMES.claims_admin,
      citation: cite(noUr.evidence[0].page, noUr.evidence[0].quote),
      resolvedBy: null,
    });
  }

  const changes = Object.entries(key.by_batch).map(([batchId, c]) => ({
    batchId,
    new: c.new,
    resolved: c.resolved,
    updated: c.updated ?? [],
  }));

  return {
    claim,
    documents,
    pages,
    timeline: key.timeline.map(event),
    summaries: key.summarized_events.map(event),
    findings,
    missingRecords,
    changes,
  };
}

// The answer key has no rationale text; these are what the agent is expected to write for each planted issue.
const RATIONALES = {
  i01: 'The claim form describes a lifting injury, the employer report a twist stepping off a pallet jack, and the first doctor a slip and fall. No account was witnessed.',
  i02: 'The 04/02/2026 PR-2 takes him off work entirely. Five days later the therapy note records that he says he is back on modified duty.',
  i03: 'No treatment is recorded between the therapy visit on 04/07/2026 and the PR-2 of 06/19/2026, a gap of 73 days.',
  i04: 'The payment log stops TD on 05/08/2026 citing a return to work per PR-2, but the PR-2s on both sides of that date keep him temporarily totally disabled.',
  i05: "The Doctor's First Report says lumbar X-rays were taken on 02/10/2026. No X-ray report is in the file.",
  i06: 'A PR-2 reviews a lumbar MRI of 03/14/2026. The MRI report itself was not in the first batch.',
  i07: 'Pain management and an epidural injection were requested on 03/18/2026. There is no UR decision, and the 06/19 PR-2 says the request is still not authorized.',
  i08: 'Family medicine records show low back pain in 2019 and ongoing complaints in 2021. The QME history says he denies any prior injury and apportions 0% to pre-existing causes.',
  i09: "The QME's list of records reviewed does not include the family medicine records produced on 06/26/2026.",
};

function rationaleFor(f) {
  return RATIONALES[f.issue_id] ?? `See the cited pages: ${f.evidence.map((e) => `p. ${e.page}`).join(', ')}.`;
}

function main() {
  const key = JSON.parse(readFileSync(join(caseDir, 'answer_key.json'), 'utf8'));
  const facts = parse(readFileSync(join(caseDir, 'case_facts.yaml'), 'utf8'));
  const pdfDir = join(here, '..', 'public', 'pdfs');
  mkdirSync(pdfDir, { recursive: true });
  const pdfs = {};
  for (const b of key.batches) {
    const src = join(caseDir, 'rendered', `${b.id}.pdf`);
    if (existsSync(src)) {
      copyFileSync(src, join(pdfDir, `${b.id}.pdf`));
      pdfs[b.id] = true;
    }
  }
  const fixture = buildFixture(key, facts, { pdfs });
  const out = join(here, '..', 'src', 'fixtures', 'file_a.json');
  mkdirSync(dirname(out), { recursive: true });
  writeFileSync(out, JSON.stringify(fixture, null, 1));
  const found = Object.keys(pdfs);
  console.log(`fixtures: wrote ${out} (${fixture.findings.length} findings, PDFs: ${found.length ? found.join(', ') : 'none, viewer uses page text'})`);
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) main();
