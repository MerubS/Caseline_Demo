# Eval runs

Generated 2026-12-03 00:32 by `python -m firstpass.evals report`. Targets are from REQUIREMENTS.md section 6.

## History

| Date | Label | event_recall | event_precision | finding_recall | missing_recall | citation_accuracy | duplicate_rate | cost_per_60_pages | minutes_per_file |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| | target | ≥ 0.90 | ≥ 0.85 | ≥ 0.80 | ≥ 0.90 | ≥ 0.98 | ≤ 0.03 | ≤ $1.0000 |  |
| 2026-12-03 06:25 | baseline | 0.91 | 0.62 | 0.89 | 1.00 | 0.93 | 0.11 | — | 1.1 |

## Latest run: baseline (2026-12-03 06:25)

Case `file_a`, rules run `run_e61b14d318`, models us.openai.gpt-5.6-sol, us.openai.gpt-5.6-terra; embeddings amazon.titan-embed-text-v2:0; prompts classify_v1, extract_v1.

Cost is not scored: no prices are configured for amazon.titan-embed-text-v2:0, us.openai.gpt-5.6-sol, us.openai.gpt-5.6-terra (`MODEL_PRICES`). Tokens are counted.

| Metric | Value | Target | Meets |
|---|---:|---:|---|
| event_recall | 0.91 | ≥ 0.90 | yes |
| event_precision | 0.62 | ≥ 0.85 | NO |
| summary_link_accuracy | 0.60 |  |  |
| reference_recall | 0.75 |  |  |
| reference_precision | 0.11 |  |  |
| reference_resolution_accuracy | 1.00 |  |  |
| duplicate_recall | 0.50 |  |  |
| duplicate_precision | 0.67 |  |  |
| duplicate_rate | 0.11 | ≤ 0.03 | NO |
| unverified_rate | 0.02 |  |  |
| finding_recall | 0.89 | ≥ 0.80 | yes |
| finding_precision | 0.50 |  |  |
| missing_recall | 1.00 | ≥ 0.90 | yes |
| citation_accuracy | 0.93 | ≥ 0.98 | NO |
| ocr_quote_recall | 0.94 |  |  |
| tokens | 31,925 |  |  |
| minutes_per_file | 1.1 |  |  |
| failed_pages | 0 |  |  |
| finding_recall_inconsistency | 1.00 |  |  |
| finding_recall_missing_record | 1.00 |  |  |
| finding_recall_payment_conflict | 1.00 |  |  |
| finding_recall_prior_injury | 1.00 |  |  |
| finding_recall_qme_record_gap | 0.00 |  |  |
| finding_recall_treatment_gap | 1.00 |  |  |
| finding_recall_work_status_conflict | 1.00 |  |  |

### Misses: events (21)

| Kind | Page | Expected | Produced / reason |
|---|---:|---|---|
| missed | 26 | 2019-07-01 visit: Prior low back injury improving | nothing extracted from this page (quote is in the page text) |
| missed | 12 | 2026-03-17 therapy: Physical therapy visit 5: symptoms worse after work shift | nothing extracted from this page (quote is in the page text) |
| missed | 41 | 2026-07-20 evaluation: QME diagnosis | found on p. 37 instead (quote is in the page text) |
| extra | 3 | — | 2026-02-10 imaging |
| extra | 6 | — | 2026-02-24 treatment_request |
| extra | 7 | — | 2026-02-24 treatment_request |
| extra | 14 | — | 2026-03-18 treatment_request |
| extra | 19 | — | 2026-03-18 treatment_request |
| extra | 21 | — | 2026-02-09 injury |
| extra | 21 | — | 2026-02-10 billing |
| extra | 21 | — | 2026-02-24 billing |
| extra | 22 | — | 2026-03-20 payment |
| extra | 25 | — | 2019-06-12 treatment_request |
| extra | 25 | — | 2019-06-09 injury |
| extra | 30 | — | 2026-02-24 visit |
| extra | 30 | — | 2026-02-09 injury |
| extra | 32 | — | 2026-02-09 injury |
| extra | 32 | — | 2026-03-18 visit |
| extra | 38 | — | 2026-02-09 injury |
| extra | 40 | — | 2026-07-20 visit |
| | | … 1 more | |

### Misses: findings (9)

| Kind | Page | Expected | Produced / reason |
|---|---:|---|---|
| missed | 40 | i09 The QME did not review the subpoenaed family medicine records | no qme_record_gap finding |
| extra | 19 | — | Missing record: office visit note dated 04/02/2026 from Westgate Occupational Medical Group |
| extra | 23 | — | Missing record: PR-2 progress report |
| extra | 7 | — | No utilization review decision for the 02/24/2026 request |
| extra | 29 | — | Missing record: imaging report dated 03/14/2026 from Westgate Occupational Medical Group |
| extra | 39 | — | Missing record: PR-2 progress report dated 02/24/2026 from Dr. Raman |
| extra | 39 | — | Missing record: PR-2 progress report dated 06/19/2026 from Dr. Raman |
| extra | 39 | — | Missing record: PR-2 progress report dated 04/02/2026 from Dr. Raman |
| extra | 40 | — | Missing record: claim form (DWC-1) |

### Misses: summaries (2)

| Kind | Page | Expected | Produced / reason |
|---|---:|---|---|
| wrong_link | 39 | 2026-04-02 summary of p. 16 | linked to p. 17 instead of p. 16 |
| wrong_link | 39 | 2026-06-19 summary of p. 19 | linked to p. 20 instead of p. 19 |

### Misses: duplicates (3)

| Kind | Page | Expected | Produced / reason |
|---|---:|---|---|
| missed | 30 | p. 30 duplicates p. 5 | missed |
| missed | 32 | p. 32 duplicates p. 13 | missed |
| extra | 12 | — | p. 12 marked as a duplicate of p. 11 |

### Misses: references (25)

| Kind | Page | Expected | Produced / reason |
|---|---:|---|---|
| missed | 22 | bill 2026-03-05 | page has references, but not this type and date: bill None |
| extra | 1 | — | dwc1 2026-02-11 |
| extra | 2 | — | employer_report 2026-02-12 |
| extra | 19 | — | rfa 2026-03-18 |
| extra | 19 | — | office_visit 2026-04-02 |
| extra | 19 | — | pr2 2026-06-19 |
| extra | 22 | — | bill None |
| extra | 23 | — | pr2 None |
| extra | 24 | — | custodian_declaration 2026-06-26 |
| extra | 29 | — | pr2 2026-02-24 |
| extra | 29 | — | imaging_report 2026-03-14 |
| extra | 29 | — | custodian_declaration 2026-07-08 |
| extra | 30 | — | pr2 2026-02-24 |
| extra | 32 | — | imaging_report 2026-03-14 |
| extra | 34 | — | imaging_report 2026-03-14 |
| extra | 39 | — | pr2 2026-02-24 |
| extra | 39 | — | doctor_first_report 2026-02-10 |
| extra | 39 | — | imaging_report 2026-03-14 |
| extra | 39 | — | pr2 2026-06-19 |
| extra | 39 | — | pr2 2026-04-02 |
| | | … 5 more | |

## Iteration log

Each iteration makes one change, then runs `python -m firstpass.evals run file_a --label "<change>"`. That resets the
claim, re-ingests both batches with fresh model calls (OCR comes from the cache), runs the rules, and scores. The changes
are general and do not use file A's names, dates, providers or wording.

### Iteration 0: baseline (eval run 2)

The first live ingest plus the rules. These are the numbers to beat:

| event_recall | event_precision | summary_link_accuracy | reference_recall | reference_precision | duplicate_recall | duplicate_precision | duplicate_rate | finding_recall | finding_precision | citation_accuracy | tokens | minutes |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.91 | 0.62 | 0.60 | 0.75 | 0.11 | 0.50 | 0.67 | 0.11 | 0.89 | 0.50 | 0.93 | 31,925 | 1.1 |

Cost is not scored, because `MODEL_PRICES` has no entry for the Bedrock models used.

**Failed attempt: no-change rerun, 2026-12-03.** This rerun was meant to measure run-to-run noise. It failed: the AWS
session token had expired (`ExpiredTokenException`), so every model call failed. Two things followed:
- The reset had already deleted the claim's runs and findings, and re-ingest stored pages with no events. The dev
  database no longer holds the first live ingest.
- The empty result was saved as eval run 3. It was deleted.

`evals run` now checks every provider (`python -m firstpass.llm check`) before it resets anything. It also refuses to
score or save when a batch extracts no events.

### Iteration 1: duplicate pages, dates decide (full run pending)

**Why this first.** Duplicates cost the most target points:
- 2 of 4 rescans were missed, and their events leak into the timeline. That gives a duplicate rate of 0.11 (target
  ≤ 0.03) and lowers event precision.
- The leaked header fields of the missed rescans are cited by the mechanism finding, which lowers citation accuracy.
- One false positive merged two handwritten notes on the same form, a week apart.

**Cause, measured on the stored page text.**
- The missed rescans have identical dates to their originals, but whole-page similarity of 83.5 and 87.2, under the
  bar of 88.
- The false positive passed because a date could differ by one digit (fuzz.ratio ≥ 85 between dates), and 03/10 and
  03/17 differ by one digit.

**Change** (`ingest/dedupe.py`, `NEAR_DUP_DATED_MIN_SCORE`):
- Dates must match exactly.
- When both pages carry two or more dates and all agree, the similarity bar drops from 88 to 80. Pages with fewer dates
  keep 88.

The change also adds tests for a noisy rescanned first page (ratio 83.5), notes a week apart, and the single-date guard.

**Hypothesis.** Duplicate recall and precision go to 1.00, and the duplicate rate falls toward 0. Event precision and
citation accuracy rise, because the rescans' events and header fields stop counting. The events on the falsely merged
note return, so event recall may rise slightly.

**Offline result.** This replays ingest's duplicate loop over the stored page text; no model calls are involved:

| | duplicate_recall | duplicate_precision | false positives |
|---|---:|---:|---:|
| before | 0.50 | 0.67 | 1 |
| after | 1.00 | 1.00 | 0 |

The only same-date pairs above 70 similarity are the four real rescans (83.5 to 90.5), so the bar of 80 has room on
both sides here.

**Full run:** not yet done. It needs valid AWS credentials. Then run:
`python -m firstpass.evals run file_a --label "dedupe: exact dates, 80 when dated"`, and add the before/after row here.

### Not started

- Iteration 2, planned: references limited to other documents (prompt) plus a self-reference filter in code.
- Iteration 3: whichever of extraction retry or summary provenance costs most after iteration 2.
- Cache read and write input tokens (item 5) are not counted yet.
