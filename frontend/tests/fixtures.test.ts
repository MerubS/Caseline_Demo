import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, test } from 'vitest';
import { parse } from 'yaml';
import { buildFixture } from '../scripts/build-fixtures.mjs';
import type { Fixture } from '@/lib/types';

const caseDir = join(__dirname, '..', '..', 'data', 'cases', 'file_a');
const key = JSON.parse(readFileSync(join(caseDir, 'answer_key.json'), 'utf8'));
const facts = parse(readFileSync(join(caseDir, 'case_facts.yaml'), 'utf8'));
const fx: Fixture = buildFixture(key, facts);

describe('fixture builder', () => {
  test('9 planted findings plus 1 unverified', () => {
    expect(fx.findings).toHaveLength(10);
    expect(fx.findings.filter((f) => f.verified)).toHaveLength(9);
    const unverified = fx.findings.filter((f) => !f.verified);
    expect(unverified).toHaveLength(1);
    expect(unverified[0].status).toBe('unverified');
    expect(unverified[0].citations[0].reason).toBe('best match 62 below 90');
  });

  test('every verified citation is on its page at the given offsets', () => {
    for (const f of fx.findings.filter((x) => x.verified)) {
      for (const c of f.citations) {
        expect(c.verified).toBe(true);
        expect(fx.pages[c.page - 1].text.slice(c.spanStart!, c.spanEnd!)).toBe(c.quote);
      }
    }
  });

  test('timeline excludes QME summaries and duplicate pages', () => {
    const dupPages = new Set(key.duplicate_pages.map((d: { page: number }) => d.page));
    expect(fx.timeline.length).toBeGreaterThan(0);
    expect(fx.timeline.some((e) => e.provenance === 'summarized')).toBe(false);
    expect(fx.timeline.some((e) => dupPages.has(e.page))).toBe(false);
    expect(fx.summaries).toHaveLength(5);
    const ids = new Set(fx.timeline.map((e) => e.id));
    for (const s of fx.summaries) expect(ids.has(s.originalEventId!)).toBe(true);
  });

  test('the lumbar MRI shows as resolved in batch 2, the X-ray as still missing', () => {
    const mri = fx.missingRecords.find((m) => m.citation.quote.includes('MRI'));
    expect(mri?.resolvedBy).toEqual({ documentId: 'd25', page: 34, batchId: 'b2' });
    const xray = fx.missingRecords.find((m) => m.citation.quote.includes('X-ray'));
    expect(xray?.resolvedBy).toBeNull();
    expect(fx.missingRecords.some((m) => m.refType === 'ur_decision' && !m.resolvedBy)).toBe(true);
  });

  test('batch 2 changes: 2 new findings, 1 resolved', () => {
    const b2 = fx.changes.find((c) => c.batchId === 'b2')!;
    expect(b2.new).toHaveLength(2);
    expect(b2.resolved).toEqual(['i06']);
  });

  test('claim header data', () => {
    expect(fx.claim.title).toBe('Ortega v. Harbor Crest Distribution');
    expect(fx.claim.batches.map((b) => b.id)).toEqual(['b1', 'b2']);
    expect(fx.pages.filter((p) => p.scanned)).toHaveLength(12);
  });
});
