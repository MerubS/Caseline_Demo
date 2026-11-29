# First Pass

A first-pass reviewer for California workers' compensation claim files. It reads messy records in batches, builds a cited medical timeline, flags red flags and missing records, and shows what changed when new records arrive. A person approves every finding, and every finding links to the exact page and passage it came from.

> **Status: in progress.** Built in public over a few days. All data is synthetic. Not affiliated with any company.

## What works today

- **Citation verifier** (`backend/firstpass/citations.py`). Code, not a model, checks every quote against its page: exact match on normalized text, fuzzy match at a 0.90 threshold for OCR noise, exact match required for short quotes. Returns character offsets for highlighting. Unverified findings never appear as fact.
- **Synthetic claim file A** (`data/cases/file_a/`). 42 pages in two batches with nine planted issues, duplicates, scanned and handwritten pages, and a QME report that summarizes earlier records. The answer key is derived from the same case facts as the PDFs, so it is right by construction. See [data/README.md](data/README.md).
- **Schema** for Postgres + pgvector covering pages, documents, events with provenance, references, findings with fingerprints, reviews, audit log and eval runs.
- **CI** runs lint, validates the case facts, checks the answer key is current, and runs the tests against a real Postgres + pgvector.

## Plan

- [REQUIREMENTS.md](REQUIREMENTS.md): every requirement with an ID, a priority and the job-description line it proves.
- [docs/architecture.html](docs/architecture.html): interactive architecture map; download and open in a browser, pick a flow and step through it.
- [docs/decisions/](docs/decisions/): decision records.

## Run it

```bash
make install     # backend + dev tools (Python 3.12+)
make test        # unit tests
make data        # validate case facts, regenerate answer keys
make test-db     # start Postgres + pgvector in Docker and run every test
make render      # render the synthetic case PDFs (data/cases/<case>/rendered/)
```

### OCR (Amazon Textract)

Pages without a text layer (scans, faxes, handwriting) are read by Textract (`backend/firstpass/ocr.py`).

- **AWS permission.** The AWS identity needs `textract:DetectDocumentText`. Check which identity you are using with `aws sts get-caller-identity`. Textract runs in `AWS_REGION` (default `us-east-2`, where Textract is available).
- **Settings.** `OCR_PROVIDER` is `textract` (default), `fake` or `none`. `OCR_DPI` defaults to 200, `OCR_MAX_WORKERS` to 4, and `OCR_CACHE_DIR` to `backend/.cache/ocr/`, which is git-ignored.
- **Check OCR quality** on the rendered file A, after `make render`. On Windows, run this from `backend`:

  ```
  python -m firstpass.ocr check ..\data\cases\file_a
  python -m firstpass.ocr page ..\data\cases\file_a\rendered\b1.pdf 3
  ```

  `check` prints, for each image page, the OCR confidence and how many of the page's quotes verify. It writes the results to `rendered/ocr_report.json`. `page` prints one page's text for debugging.
- **Cost.** A full run of file A sends 12 image pages to Textract. At the [published rate](https://aws.amazon.com/textract/pricing/) of $0.0015 per page for Detect Document Text (first million pages a month), that is about $0.02. Results are cached by a hash of the page image, so a repeat run makes no calls. The cache holds page text, so keep it local.

## Layout

```
backend/firstpass/   citations.py  models.py  pdf.py  ocr.py  bedrock.py  config.py  main.py
                     db/schema.sql
                     synthetic/casefacts.py   (validation + answer-key derivation)
backend/tests/
data/cases/file_a/   case_facts.yaml  answer_key.json
docs/                architecture.html  decisions/
frontend/            (Next.js reviewer workspace, next)
```
