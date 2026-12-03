# Demo check: reviewer app on the real API

Date: 2026-12-03.

**Setup**
- **Frontend:** `NEXT_PUBLIC_API_MODE=http npm run build`; the exported `out/` was served on `http://localhost:3000`.
- **Backend:** `uvicorn firstpass.main:app --port 8000` on the database from the first live ingest (file A, two batches).
- **Browser:** the flow ran in headless Chrome (Playwright), clicking through the UI as a reviewer would. Each step also
  checked the result against the API.

The run started one new rules run. It left two review decisions in the dev database: "Treatment gap of 73 days" is
accepted, and "Missing record: claim form (DWC-1)" is rejected (not supported).

| # | Step | Result | Notes |
|---|------|--------|-------|
| 1 | Claim header | Pass | Title, claimant, numbers and date of injury show. Batch 1 has 23 pages and batch 2 has 19, both labelled "Ready". |
| 2 | Refresh restores the latest run | Pass | 16 findings show on load, before any click: the app loads `latestRunId`'s findings and steps. |
| 3 | Run first-pass review | Pass | Opens the trace. 8 steps (7 checks and `store_findings`) appear while it polls every second. Toast: "Review finished: 16 findings, 0 to check." |
| 4 | Citation opens the highlighted page | Pass | Typed page (p. 19): the quote is highlighted in the PDF's text layer. Scanned page (p. 18): the PDF shows "Scanned page: highlight not available" and the quote is highlighted in the page text below it (see note 2). The PDF comes from `GET /api/batches/{id}/pdf` via `Batch.pdfUrl`. |
| 5 | Accept, then Undo | Pass | The card goes back to "Needs review", and the server still has `pending` after the 5-second undo window. |
| 6 | Accept | Pass | Saved as `accepted` after the undo window. A task row is created (backend). |
| 7 | Reject with a reason | Pass | Toast "Rejected: Not supported"; saved as `rejected`. |
| 8 | Refresh keeps review state | Pass | After a reload the accepted finding still shows "Accepted". |
| 9 | Timeline with QME summaries nested | Pass | 9 summaries nest under their originals, and hide when "Show QME summaries" is unchecked. Needed the `includeSummarized=true` fix below. |
| 10 | Missing records | Pass | 16 items; the 03/14/2026 MRI shows "Arrived in Batch 2". |
| 11 | Add records returns 501 | Pass | The modal says "This server does not accept uploads yet. …" and offers only Close, not "Try again". |
| 12 | Evals page (`/evals/`) | Pass | Loads under the trailing-slash URL; the list is empty until the scorer exists. |
| 13 | Batch progress polling | Pass | With batch 2 set to `processing` in the database: the header shows "Reading 19 of 19 pages" and polls `GET /api/batches/{id}` once a second (3 polls in 3.5 s). Once the batch is set back to `done`, it shows "Ready" and stops polling (0 polls in the next 3 s). Batch 2 was restored to `done`. |

Console: one expected 501 (step 11) and a 404 for `/favicon.ico`. No page errors.

## Found and fixed during the check

- **QME summaries missing from the timeline in http mode.** `httpApi.getTimeline` did not ask for summaries; it now
  sends `includeSummarized=true`. The mock API always included them.

## Notes

1. **`.mjs` content type.** The first attempt served `out/` with Python's `http.server`, which sends `.mjs` as
   `text/plain` on Windows. pdf.js could not start its worker and the app crashed after a few seconds. The static host
   must serve `.mjs` as `text/javascript`. Check this in the S3/CloudFront content-type settings when deploying.
   Separately, a viewer failure taking down the whole page suggests an error boundary around the viewer.
2. **No highlight on scanned pages.** The backend stores Textract or Tesseract line boxes (`pages.ocr_lines`), but
   `PageInfo` does not expose them yet, so the viewer cannot draw on scans.
3. **F1–F3.** `docs/FIXES.md` has no F1–F3 entries, so they were applied as the task names them:
   - **F1:** `trailingSlash: true`.
   - **F2:** one batch status label used everywhere ("Waiting to read", "Reading N of M pages", "Ready", "Could not be
     read", plus a failed-page count). Before this, a failed batch showed "Reading pages" in the upload dialog, and a
     batch without a page range showed NaN.
   - **F3:** toasts close themselves only for info messages, after 5 s, with the countdown paused while hovered or
     focused. Error toasts stay until closed. The undo toast closes when the decision is sent or undone.
