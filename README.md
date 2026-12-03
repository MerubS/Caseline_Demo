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

### Providers

Models, embeddings and OCR are configuration ([decision 0007](docs/decisions/0007-providers-are-configuration.md)). Copy `backend/.env.example` to `backend/.env` (git-ignored), pick a setup, then check it from `backend`:

```
python -m firstpass.llm check
```

This runs the small model, the frontier model, one structured call, one embedding and one OCR page, and exits with 1 if any of them fails.

**Setup A: hosted API.** Set `LLM_PROVIDER=openai` with `OPENAI_API_KEY`, or `LLM_PROVIDER=anthropic` with `ANTHROPIC_API_KEY`. Set `SMALL_MODEL_ID` and `FRONTIER_MODEL_ID` to that provider's model names.
- **Embeddings:** `EMBED_PROVIDER=openai`, `EMBED_MODEL_ID=text-embedding-3-large`, `EMBED_SEND_DIMENSIONS=true`. With these settings the model returns 1024 values, which matches the schema.
- **OCR:** `OCR_PROVIDER=tesseract` (install Tesseract and set `TESSERACT_CMD` on Windows).

**Setup B: fully local (Ollama).** Set `LLM_PROVIDER=openai`, `OPENAI_BASE_URL=http://localhost:11434/v1`, and any non-empty `OPENAI_API_KEY`. Use Ollama model names, and pick models that support tool calling; models that don't are switched to JSON output automatically.
- **Embeddings:** `EMBED_PROVIDER=openai` with `EMBED_MODEL_ID=mxbai-embed-large`. It returns 1024 values; a model of another size fails with an error that names it.
- **OCR:** `OCR_PROVIDER=tesseract`.
- **Workers:** worker counts drop automatically when `OPENAI_BASE_URL` points at localhost.
- **Timeout:** raise `LLM_TIMEOUT_S` if large models time out.

**AWS later:** `LLM_PROVIDER=bedrock`, `EMBED_PROVIDER=bedrock` and `OCR_PROVIDER=textract` are the defaults, and they use the AWS credentials described below.

Every call keeps the same internal format, so classification, extraction and ingest do not change between setups. Costs come from `MODEL_PRICES`; models without a price, such as local ones, count as $0.

### OCR (Amazon Textract)

Pages without a text layer (scans, faxes, handwriting) are read by Textract (`backend/firstpass/ocr.py`).

- **AWS permission.** The AWS identity needs `textract:DetectDocumentText`. Check which identity you are using with `aws sts get-caller-identity`. Textract runs in `AWS_REGION` (default `us-east-2`, where Textract is available).
- **Settings.** `OCR_PROVIDER` is `textract` (default), `tesseract`, `fake` or `none`. `OCR_DPI` defaults to 200, `OCR_MAX_WORKERS` to 4, and `OCR_CACHE_DIR` to `backend/.cache/ocr/`, which is git-ignored.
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
