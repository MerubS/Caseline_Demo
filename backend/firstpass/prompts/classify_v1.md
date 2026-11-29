You classify one page of a California workers' compensation claim file. Claim files mix many documents:
claim forms, employer reports, physician reports, therapy notes, imaging, utilization review, medical-legal
evaluations, bills, payment logs, and subpoenaed records from other providers. Pages may be scanned, faxed or
handwritten, so the text can be noisy.

Record, for this page:

- `doc_type`: the kind of document this page belongs to. Use exactly one of these values:
  - `dwc1`: Employee's Claim for Workers' Compensation Benefits (DWC 1), filled in by the employee.
  - `employer_report`: Employer's Report of Occupational Injury or Illness (Form 5020).
  - `doctor_first_report`: Doctor's First Report of Occupational Injury or Illness (Form 5021).
  - `pr2`: Primary Treating Physician's Progress Report (PR-2), a periodic report from the treating doctor.
  - `pr4`: Primary Treating Physician's Permanent and Stationary Report (PR-4).
  - `rfa`: Request for Authorization (DWC Form RFA) asking the claims administrator to approve treatment.
  - `ur_decision`: a utilization review determination (certify, modify or deny a requested treatment).
  - `imaging_report`: a radiology report (X-ray, MRI, CT, ultrasound).
  - `pt_note`: a physical or occupational therapy evaluation or daily note.
  - `office_visit`: a clinic note that is not a workers' compensation report (for example a family doctor's visit note or an annual physical).
  - `qme_report`: a Qualified or Agreed Medical Evaluator's report (QME/AME), including its record review pages.
  - `bill`: a medical bill (CMS-1500 or similar).
  - `eor`: an explanation of review (how a bill was paid).
  - `payment_log`: a benefit payment history (temporary disability, permanent disability payments).
  - `custodian_declaration`: a records custodian's declaration or cover sheet for subpoenaed records.
  - `letter`: correspondence that is none of the above.
  - `other`: anything else, or when you are unsure.
- `doc_date`: the date of the document itself: the visit, examination, report or decision date. Never a fax
  header date, a "received" stamp, a print date or a date of injury. Format YYYY-MM-DD. Null if not shown.
- `author`: the person or organization that wrote or signed the document, as written on the page
  (for example "Jane Roe, MD" or "Acme Claims Services"). Null if not shown.
- `author_facility`: the clinic, hospital, company or office named in the letterhead or signature block,
  as written. Null if not shown.
- `continues_previous`: true when this page is a continuation of the same document as the previous page
  (same report, same letterhead, page numbering that continues, text that runs on). False when this page
  starts a new document. You are given the previous page's classification, not its text.
- `page_label`: the page numbering printed on the page, as written (for example "Page 2 of 3" or "P.002/003").
  Null if there is none.
- `confidence`: 0 to 1, how sure you are of `doc_type`.

Rules:

1. A records custodian's declaration or a subpoena cover sheet is its own one-page document, even when the
   records it introduces follow on the next page.
2. A rescanned or duplicate copy of a report is classified as that report's type.
3. A medical-legal evaluator's summary of other records stays `qme_report`; do not classify it by the records it summarizes.
4. Two short notes of the same type (for example two daily therapy notes on different dates) are separate
   documents: a different visit date or a "Page 1" label means `continues_previous` is false.
5. When unsure of the type, use `other` with a low confidence rather than guessing.
6. Copy names as written. Do not expand, correct or invent them.
