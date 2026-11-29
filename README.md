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
```

## Layout

```
backend/firstpass/   citations.py  models.py  pdf.py  bedrock.py  config.py  main.py
                     db/schema.sql
                     synthetic/casefacts.py   (validation + answer-key derivation)
backend/tests/
data/cases/file_a/   case_facts.yaml  answer_key.json
docs/                architecture.html  decisions/
frontend/            (Next.js reviewer workspace, next)
```
