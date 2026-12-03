# Eval runs

Generated 2026-12-03 00:25 by `python -m firstpass.evals report`. Targets are from REQUIREMENTS.md section 6.

## History

| Date | Label | event_recall | event_precision | finding_recall | missing_recall | citation_accuracy | duplicate_rate | cost_per_60_pages | minutes_per_file |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| | target | â‰¥ 0.90 | â‰¥ 0.85 | â‰¥ 0.80 | â‰¥ 0.90 | â‰¥ 0.98 | â‰¤ 0.03 | â‰¤ $1.0000 |  |
| 2026-12-03 06:25 | baseline | 0.91 | 0.62 | 0.89 | 1.00 | 0.93 | 0.11 | â€” | 1.1 |

## Latest run: baseline (2026-12-03 06:25)

Case `file_a`, rules run `run_e61b14d318`, models us.openai.gpt-5.6-sol, us.openai.gpt-5.6-terra; embeddings amazon.titan-embed-text-v2:0; prompts classify_v1, extract_v1.

Cost is not scored: no prices are configured for amazon.titan-embed-text-v2:0, us.openai.gpt-5.6-sol, us.openai.gpt-5.6-terra (`MODEL_PRICES`). Tokens are counted.

| Metric | Value | Target | Meets |
|---|---:|---:|---|
| event_recall | 0.91 | â‰¥ 0.90 | yes |
| event_precision | 0.62 | â‰¥ 0.85 | NO |
| summary_link_accuracy | 0.60 |  |  |
| reference_recall | 0.75 |  |  |
| reference_precision | 0.11 |  |  |
| reference_resolution_accuracy | 1.00 |  |  |
| duplicate_recall | 0.50 |  |  |
| duplicate_precision | 0.67 |  |  |
| duplicate_rate | 0.11 | â‰¤ 0.03 | NO |
| unverified_rate | 0.02 |  |  |
| finding_recall | 0.89 | â‰¥ 0.80 | yes |
| finding_precision | 0.50 |  |  |
| missing_recall | 1.00 | â‰¥ 0.90 | yes |
| citation_accuracy | 0.93 | â‰¥ 0.98 | NO |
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
| extra | 3 | â€” | 2026-02-10 imaging |
| extra | 6 | â€” | 2026-02-24 treatment_request |
| extra | 7 | â€” | 2026-02-24 treatment_request |
| extra | 14 | â€” | 2026-03-18 treatment_request |
| extra | 19 | â€” | 2026-03-18 treatment_request |
| extra | 21 | â€” | 2026-02-09 injury |
| extra | 21 | â€” | 2026-02-10 billing |
| extra | 21 | â€” | 2026-02-24 billing |
| extra | 22 | â€” | 2026-03-20 payment |
| extra | 25 | â€” | 2019-06-12 treatment_request |
| extra | 25 | â€” | 2019-06-09 injury |
| extra | 30 | â€” | 2026-02-24 visit |
| extra | 30 | â€” | 2026-02-09 injury |
| extra | 32 | â€” | 2026-02-09 injury |
| extra | 32 | â€” | 2026-03-18 visit |
| extra | 38 | â€” | 2026-02-09 injury |
| extra | 40 | â€” | 2026-07-20 visit |
| | | â€¦ 1 more | |

### Misses: findings (9)

| Kind | Page | Expected | Produced / reason |
|---|---:|---|---|
| missed | 40 | i09 The QME did not review the subpoenaed family medicine records | no qme_record_gap finding |
| extra | 19 | â€” | Missing record: office visit note dated 04/02/2026 from Westgate Occupational Medical Group |
| extra | 23 | â€” | Missing record: PR-2 progress report |
| extra | 7 | â€” | No utilization review decision for the 02/24/2026 request |
| extra | 29 | â€” | Missing record: imaging report dated 03/14/2026 from Westgate Occupational Medical Group |
| extra | 39 | â€” | Missing record: PR-2 progress report dated 02/24/2026 from Dr. Raman |
| extra | 39 | â€” | Missing record: PR-2 progress report dated 06/19/2026 from Dr. Raman |
| extra | 39 | â€” | Missing record: PR-2 progress report dated 04/02/2026 from Dr. Raman |
| extra | 40 | â€” | Missing record: claim form (DWC-1) |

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
| extra | 12 | â€” | p. 12 marked as a duplicate of p. 11 |

### Misses: references (25)

| Kind | Page | Expected | Produced / reason |
|---|---:|---|---|
| missed | 22 | bill 2026-03-05 | page has references, but not this type and date: bill None |
| extra | 1 | â€” | dwc1 2026-02-11 |
| extra | 2 | â€” | employer_report 2026-02-12 |
| extra | 19 | â€” | rfa 2026-03-18 |
| extra | 19 | â€” | office_visit 2026-04-02 |
| extra | 19 | â€” | pr2 2026-06-19 |
| extra | 22 | â€” | bill None |
| extra | 23 | â€” | pr2 None |
| extra | 24 | â€” | custodian_declaration 2026-06-26 |
| extra | 29 | â€” | pr2 2026-02-24 |
| extra | 29 | â€” | imaging_report 2026-03-14 |
| extra | 29 | â€” | custodian_declaration 2026-07-08 |
| extra | 30 | â€” | pr2 2026-02-24 |
| extra | 32 | â€” | imaging_report 2026-03-14 |
| extra | 34 | â€” | imaging_report 2026-03-14 |
| extra | 39 | â€” | pr2 2026-02-24 |
| extra | 39 | â€” | doctor_first_report 2026-02-10 |
| extra | 39 | â€” | imaging_report 2026-03-14 |
| extra | 39 | â€” | pr2 2026-06-19 |
| extra | 39 | â€” | pr2 2026-04-02 |
| | | â€¦ 5 more | |
