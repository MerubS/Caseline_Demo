# Rules run 1: file A

Date: 2026-12-02. Rules version `v1` (`backend/firstpass/rules/`), run on the database built by the first live ingest
(Bedrock models, Textract OCR). The run used no model calls: 0 tokens, $0.

```
python -m firstpass.rules ..\data\cases\file_a --batch b1   # run_ab638639df: 10 findings, 10 new
python -m firstpass.rules ..\data\cases\file_a --batch b2   # run_5ffd7484bd: 15 findings, 6 new (9 already raised in b1)
python -m firstpass.rules ..\data\cases\file_a              # after the review fixes: 15 findings, 0 new
python -m firstpass.rules ..\data\cases\file_a --batch b1   # refused (exit 2): b2 already has a rules run
```

The run after the review fixes raised the same 15 candidates, all with fingerprints already stored, so it added
nothing. The fixes change two findings' confidence for future claims, but not the rows already stored here (see note 5).

Every finding's citations were checked against the stored page text, and every finding verified.

The thresholds are the spec's values: a gap of more than 60 days, UR within 30 days, statuses within 14 days, UR
treatment match of 60 or more, and a mechanism ratio below 70. None of them was tuned to file A.

## Against the planted issues (`data/README.md`)

| Issue | Kind | Result | Finding |
|-------|------|--------|---------|
| i01 | Inconsistency | **Found** (needs judgment) | "Accounts of how the injury happened differ". It cites the claim form p. 1, the employer's report p. 2 and the doctor's first report p. 3. It also cites p. 21, p. 30, p. 32 and p. 38 (see note 1). |
| i02 | Work status conflict | **Found** (needs judgment) | TTD on 04/02/2026 (p. 17) against the patient's own report of modified duty on 04/07/2026 (p. 18), 5 days apart. |
| i03 | Treatment gap | **Found** | "Treatment gap of 73 days (04/07/2026 to 06/19/2026)", p. 18 and p. 19. The day count matches the validator. |
| i04 | Payment conflict | **Found** | TD stopped 05/08/2026 (p. 23) while the 06/19/2026 PR-2 (p. 20) keeps him TTD, with no physician release in between. |
| i05 | Missing record | **Found** | X-ray of 02/10/2026 from Cedar Point Imaging, p. 3. |
| i06 | Missing record, resolved in b2 | **Found in b1** | MRI of 03/14/2026, p. 13. The b2 run does not raise it again because the MRI is in the file (p. 34). The b1 finding stays `pending`, because nothing marks a finding resolved yet (INC). |
| i07 | Missing record | **Found** | "No utilization review decision for the 03/18/2026 request", p. 15. |
| i08 | Prior injury | **Found, in part** (needs judgment) | Low back treatment on 06/12/2019 (p. 25) and 11/03/2021 (p. 28). No rule compares this with the QME's "denies any prior injury" and 0% apportionment; that part is for the agent. |
| i09 | QME record gap | **Missed** | None of the seven checks compares the QME's list of reviewed records with the file. This is expected: it is a job for the agent, or for an eighth rule later. |

**8 of 9 planted issues were raised; i08 only in part. i09 was missed by design.**

## Extras: findings that are not planted issues

| Finding | Assessment | Cause |
|---------|------------|-------|
| No UR decision for the 02/24/2026 request (p. 7) | **True, but not planted.** The RFA asks for an MRI and 12 physical therapy visits. The UR letter (p. 8) certifies only the MRI and says it "is not a decision on any other request". | Correct behaviour |
| Missing PR-2 progress report, no date (p. 23) | **True and related to i04.** The payment log stops TD "per PR-2", and no PR-2 records a return to work. With no date or provider, it is now "needs judgment". | Correct behaviour |
| Missing office visit note of 04/02/2026 from Westgate (p. 19) | **False.** The quote is "last seen in this office on 04/02/2026", which is the PR-2 on p. 16. | Extraction typed the reference as `office_visit` instead of `pr2`, so it could not match. |
| Missing PR-2s of 02/24, 04/02 and 06/19/2026 from "Dr. Raman" (p. 39, 3 findings) | **False.** All three PR-2s are in the file (p. 5, 16, 19). | The link step did not match the provider "Dr. Raman" to "Priya Raman, MD". |
| Missing imaging report of 03/14/2026 from Westgate (p. 29) | **False.** The MRI is in the file (p. 34). | The custodian declaration lists it among records produced. Extraction recorded the custodian as the provider, so it could not match Cedar Point Imaging. |
| Missing claim form (DWC-1), undated (p. 40) | **False.** The DWC-1 is p. 1. With no date or provider, it is now "needs judgment". | The link step did not match an undated reference. |

**2 extras are true and 6 are false.** All 6 false extras come from reference linking or extraction upstream, not from
the rules. Per the spec, I did not change the rules to hide them.

The fix belongs in `extract/link.py`: provider matching that ignores credentials (as `rules.checks.same_provider` does),
and letting an undated reference match a single document of that type.

## Notes

1. **Noisy citations on i01.** Besides the three accounts, the finding cites:
   - p. 21 (bill) and p. 30 and p. 32 (PR-2s): extraction stored date-of-injury form fields as `injury` events, so they
     count as "accounts".
   - p. 38 (QME history): a legitimate fourth account.

   The rule now takes only injury accounts dated on the date of injury. Without that, the 2019 furniture-moving history
   (p. 25) was also cited; that history belongs to check 6.
2. **Duplicate detection.** Pages 30 and 32 are not marked as duplicates, but pages 31 and 33 are (see `data/README.md`:
   pages 30–33 are rescans). Their events therefore enter the checks. Here that adds only citations to i01, and the b2
   treatment dates already exist, so no gap changes.
3. **Re-runs.** A fingerprint that already has a pending, unverified, accepted or rejected finding is not raised again;
   the CLI shows it as `existing (<status>)`, with the stored title. Only a `resolved` finding that comes back would be
   raised anew.

   Batches run in order. The CLI refuses a `--batch` older than one that already has a rules run, because that run
   would raise records again as missing although a later batch supplied them. A run without `--batch` counts as the
   latest batch.

   Two concurrent runs could store the same fingerprint twice; this is recorded in `docs/FIXES.md` under "Later".
4. **Test database.** `tests/test_schema.py` writes into the `public` schema of `TEST_DATABASE_URL`, and its connection
   commits on exit. Pointed at the dev database, it fails once live chunks exist, and it leaves a claim `t` behind. Run
   the tests against a separate database, for example `firstpass_test`.
5. **Review fixes.**
   - **Self-references:** a reference counts as a self-reference only when it gives a date or a provider. A bare type
     match could be any earlier record of that type.
   - **Missing-record confidence:** a missing-record finding from a reference with neither a date nor a provider is now
     "needs judgment" (title prefix "Check: ").
   - **Existing rows:** fingerprints do not include confidence, so the findings for p. 23 and p. 40, stored before this
     change, keep their high confidence and unprefixed titles. A fresh database would get "Check: " titles for them.
   - **File A:** no reference is a self-reference only through the type, so no finding was added or removed.
