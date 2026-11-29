# Synthetic claim files

**Everything in this folder is synthetic. It is not real patient data.** All people, companies, claim numbers and addresses are invented.

Each case lives in `cases/<id>/`:

| File | What it is |
|------|------------|
| `case_facts.yaml` | The single source of truth: claimant, providers, every document in every batch, the events and references on each page, and the issues planted for the system to find |
| `answer_key.json` | Derived from the case facts by `make data`. Never edit by hand. CI fails if it is out of date. |
| `rendered/` | PDFs produced by the renderer (not committed; reproducible) |

Because the PDFs and the answer key come from the same facts, the key is right by construction: every quote in the key is placed verbatim on the page the key says it is on.

## File A: Ortega v. Harbor Crest Distribution

Low back injury of a warehouse order selector, 42 pages in two batches.

| Batch | Pages | Contents |
|-------|-------|----------|
| b1, received 06/24/2026 | 1–23 | Claim form, employer's report, doctor's first report, 4 PR-2s, 2 RFAs, a UR decision, 4 physical therapy notes, a bill, an explanation of review, the TD payment log |
| b2, received 08/04/2026 | 24–42 | Subpoenaed family medicine records (2019 and 2021), subpoenaed occupational clinic records (including duplicates of two PR-2s and the missing MRI), a new PR-2, and a 6-page panel QME report |

**Planted issues**

| ID | Kind | Found in | Notes |
|----|------|----------|-------|
| i01 | Inconsistency | b1 | Three accounts of the injury: lifting (claim form), twisting off a pallet jack (employer), slip and fall (first doctor) |
| i02 | Work status conflict | b1 | PR-2 says temporarily totally disabled; therapy note five days later says he is back on modified duty |
| i03 | Treatment gap | b1 | 73 days without treatment, 04/07 to 06/19/2026 (computed by the validator, not only declared) |
| i04 | Payment conflict | b1 | TD stopped "per PR-2" for a return to work that no PR-2 records |
| i05 | Missing record | b1 | Lumbar X-ray of 02/10/2026, referenced by the first doctor, never produced |
| i06 | Missing record | b1, resolved in b2 | Lumbar MRI of 03/14/2026, referenced in a PR-2, arrives with the batch 2 subpoena |
| i07 | Missing record | b1 | No utilization review decision for the 03/18/2026 pain management request |
| i08 | Prior injury | b2 | 2019 low back injury and 2021 ongoing complaints, while the QME records "denies any prior injury" and 0% apportionment |
| i09 | QME record gap | b2 | The QME's list of records reviewed omits the family medicine records |

**Built-in traps for the pipeline**

- Pages 30–33 duplicate the PR-2s on pages 5–6 and 13–14, rescanned by the copy service (duplicate detection, ING-6).
- The QME's review of records summarizes five earlier events; they must link to the originals, not appear twice in the timeline (EXT-5).
- The therapy note's "returned to modified duty" is the patient's report, not a medical work status (provenance `reported`).
- 12 of 42 pages (29%) are scanned, faxed or handwritten (OCR path, ING-4).

## Commands

```bash
make data          # validate every case and regenerate answer keys
```
