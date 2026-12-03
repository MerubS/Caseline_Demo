# Decision records

One short record per major choice: the options, what was chosen, and the evidence. Records are written when the evidence exists, not before.

| # | Decision | Status |
|---|----------|--------|
| 0001 | Citations are verified by code (normalized exact match, then fuzzy match at 0.90 for OCR noise; short quotes must match exactly). Unverified findings never appear as fact. | Implemented (`backend/firstpass/citations.py`); eval evidence pending |
| 0002 | Read every page and extract, rather than answer from top-k search | Planned |
| 0003 | Postgres + pgvector instead of Pinecone | Implemented in schema; rationale: one database for filters, joins and vectors, near-zero idle cost |
| 0004 | Date arithmetic and reference matching in code; the model explains and cites | Planned |
| 0005 | Small model for page classification, frontier model for extraction and reasoning | Planned; decided by the model comparison (MOD-2) |
| 0006 | Single-process ingest for the demo; Step Functions for 1,000+ page files | Planned |
| [0007](0007-providers-are-configuration.md) | Model, embedding and OCR providers are configuration: Bedrock/Textract, a hosted API, or fully local | Implemented (`backend/firstpass/llm/`); live check pending |
