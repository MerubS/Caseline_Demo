# Frontend

The First Pass reviewer app (UI-1 to UI-7). Next.js 15 static export, React 19, TypeScript, Tailwind CSS 4, react-pdf, Vitest. Light theme only. All data is synthetic.

## Run it

Needs Node 22 or later.

```bash
cd frontend
npm install
npm run dev          # http://localhost:3000, mock data, no backend needed
```

| Command | What it does |
|---|---|
| `npm run dev` | Dev server. Runs `npm run fixtures` first. |
| `npm run build` | Static export to `out/` (for S3 + CloudFront). Runs `npm run fixtures` first. |
| `npm test` | Vitest: citation highlighting, fixture builder, findings reducer, keyboard shortcuts. |
| `npm run typecheck` | `tsc --noEmit`. |
| `npm run fixtures` | Builds `src/fixtures/file_a.json` from `data/cases/file_a/answer_key.json` and `case_facts.yaml`. |

### Data source: `NEXT_PUBLIC_API_MODE`

| Value | Behaviour |
|---|---|
| `mock` (default) | In-browser data built from the file A answer key. The agent run replays 17 scripted steps over about 12 seconds. Reviews change in-memory state only, and a reload resets everything. The Evals page shows three sample iterations, labelled "Sample numbers". |
| `http` | Calls the real backend under `/api` (REQUIREMENTS.md section 7). In `npm run dev`, `/api/*` is forwarded to `BACKEND_URL` (default `http://localhost:8000`, i.e. `make api`). |

```bash
NEXT_PUBLIC_API_MODE=http npm run dev
```

The variable is read at build time, so set it before `npm run build` too.

### PDFs

If `data/cases/file_a/rendered/b1.pdf` and `b2.pdf` exist, `npm run fixtures` copies them to `public/pdfs/`. The viewer then renders the pages with a text layer and highlights the quote on the page. Without them, the viewer shows a placeholder and opens the page text panel, with the quote highlighted from its character offsets. The app works either way.

## Where things are

- `src/lib/api.ts`: the `Api` interface, `httpApi` and the mode switch. It is the only file that touches the network. `src/lib/mockApi.ts` is the mock implementation.
- `src/lib/types.ts`: API shapes, matching `backend/firstpass/models.py`.
- `src/lib/citations.ts`: `findPassageItems` and `squash`, ported from PaperChat.
- `src/lib/findings.ts`: review reducer (optimistic review with undo) and the list filters.
- `src/lib/keyboard.ts`: Findings tab shortcuts (J/K, O, A, R then 1 to 5, [ and ], ?). Shortcuts are off while focus is in a field.
- `src/components/viewer/`: viewer shell, react-pdf page (`PdfPage.tsx`, same worker setup as PaperChat) and the page text panel.
- `src/components/{findings,timeline,missing,changes,trace,records,evals}/`: one folder per view.
- `scripts/build-fixtures.mjs`: builds the mock data. `scripts/vitest.mjs` runs Vitest (see below).

The selected tab and finding are kept in the URL hash, for example `/#findings/i02`.

## Decisions and assumptions to check against the backend

- **Review undo.** There is no "undo review" endpoint, so a decision is sent to `POST /findings/{id}/review` only after its 5-second undo window ends. If the page is closed during the window, the decision is sent then.
- **Unverified findings can't be accepted.** They show only under "Needs check" and can be rejected. Accepting one would put an unchecked quote into the main list.
- **Missing records endpoint.** Section 7 has no endpoint for missing records. `httpApi` calls `GET /claims/{id}/missing-records`, which still needs to be added to the backend.
- **`Batch.failedPages`.** This field is not in the type list. ING-3 says failed pages are listed with a reason, so the upload dialog shows `failedPages` (`{ page, reason }[]`) when the backend returns it. It is optional.
- **Last run.** No endpoint lists a claim's runs, so the app keeps the last run ID in `localStorage` and reloads it on the next visit.
- **One upload URL per file.** Add records calls `upload-url` once per file. Each file is then uploaded (presigned POST when `fields` is returned, otherwise PUT), and each batch ID returned is ingested with `Idempotency-Key: ingest-<batchId>`.
- **Rationale text.** The answer key has no rationale, so the fixture builder writes a short one for each planted issue.

## Not finished

- **Mobile layout.** At phone width the page does not scroll sideways. The timeline table scrolls inside its own box, and the viewer opens as a full-width slide-over. The phone layout has had only a basic check.
- **Add records in mock mode.** The upload and ingest are simulated, so the sample claim doesn't change.
- **Not built yet:** Worklist and Ask (shown as disabled tabs marked "Coming soon"), audit log, records request letter and run cancellation.
- **No ESLint setup**, so the build skips linting. CI (`.github/workflows/ci.yml`) doesn't run the frontend yet.
- **Rendered PDFs.** The viewer was checked with generated test PDFs: a typed page gets the text-layer highlight, and a scanned page shows the note and the OCR panel. It still needs a check against the renderer's real PDFs.
- **`npm audit`.** Two findings remain, both inside Next 15: its pinned `postcss` (build time only) and the optional `sharp` (image optimization, which a static export doesn't use). Moving to Next 16 would clear them.

## Windows note

`npm test` runs `scripts/vitest.mjs`, which starts Vitest from the real-cased working directory. In a terminal opened in `c:\...` with a lower-case drive letter (VS Code does this), Vitest otherwise loads itself twice and every suite fails with "failed to find the current suite".
