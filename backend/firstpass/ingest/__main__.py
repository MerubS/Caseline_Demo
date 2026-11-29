"""Ingest a rendered synthetic case batch by batch, synchronously, and print a summary.

Usage (from backend/):
    python -m firstpass.ingest ../data/cases/file_a --batch b1 [--force]
    python -m firstpass.ingest ../data/cases/file_a --batch all
"""
import argparse
import logging
import sys
from pathlib import Path

import boto3

from .. import config
from ..db.seed import seed
from ..synthetic.casefacts import load
from .pipeline import IngestError, ingest_batch


def summary(label: str, s: dict) -> str:
    p = s.get("pages", {})
    ev, rf, ch, cl = s.get("events", {}), s.get("references", {}), s.get("chunks", {}), s.get("claim", {})
    lines = [
        f"== {label}: claim pages {s.get('first_page')}-{s.get('last_page')}",
        f"pages        {p.get('total', 0)} total: {p.get('text_layer', 0)} text layer, {p.get('ocr', 0)} OCR, {p.get('failed', 0)} failed",
    ]
    for f in s.get("failed_pages", []):
        lines.append(f"  failed p. {f['page']}: {f['reason']}")
    if "ocr" in s:
        lines.append(f"ocr          {s['ocr']['provider_calls']} provider calls, {s['ocr']['cache_hits']} cache hits")
    dups = s.get("duplicates", [])
    lines.append(f"duplicates   {len(dups)}" + ("" if not dups else ": " + ", ".join(
        f"p. {d['page']} = p. {d['duplicate_of']} ({d['match']} {d['score']})" for d in dups)))
    docs = s.get("documents", {})
    by_type = ", ".join(f"{k} {v}" for k, v in sorted(docs.get("by_type", {}).items()))
    lines.append(f"documents    {docs.get('total', 0)} ({docs.get('duplicates', 0)} duplicate): {by_type}")
    prov = ", ".join(f"{k} {v}" for k, v in sorted(ev.get("by_provenance", {}).items()))
    lines.append(f"events       {ev.get('total', 0)}: {ev.get('verified', 0)} verified, {ev.get('unverified', 0)} unverified, "
                 f"{ev.get('page_corrected', 0)} page corrected; {prov}")
    lines.append(f"references   {rf.get('total', 0)} in this batch: {rf.get('matched', 0)} matched, {rf.get('unmatched', 0)} unmatched")
    lines.append(f"claim-wide   {cl.get('references_matched', 0)} references matched, {cl.get('references_unmatched', 0)} unmatched; "
                 f"{cl.get('summaries_linked', 0)} summaries linked, {cl.get('summaries_without_original', 0)} without original")
    lines.append(f"chunks       {ch.get('total', 0)} ({ch.get('embedded', 0)} embedded)")
    if s.get("classify_failures"):
        lines.append(f"!! {s['classify_failures']} page(s) could not be classified (stored as 'other')")
    for f in s.get("extract_failures", []):
        lines.append(f"!! extraction failed for pages {f['pages']}: {f['error']}")
    for model, m in s.get("models", {}).items():
        lines.append(f"model        {model}: {m['calls']} calls, {m['input_tokens']:,} in / {m['output_tokens']:,} out, "
                     f"${m['cost_usd']:.4f}")
    lines.append(f"total        {s.get('tokens', 0):,} tokens, ${s.get('cost_usd', 0):.4f}")
    lines.append("seconds      " + ", ".join(f"{k} {v}" for k, v in s.get("seconds", {}).items()))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("case_dir")
    ap.add_argument("--batch", required=True, help="batch id from the case facts (b1, b2) or 'all'")
    ap.add_argument("--force", action="store_true", help="rebuild a batch that is already done")
    args = ap.parse_args(argv)

    # Without credentials every OCR and model call fails one by one and the batch is stored as junk; stop first.
    if boto3.Session().get_credentials() is None:
        print("No AWS credentials found. Ingest calls Textract and Bedrock; configure credentials first "
              "(for example `aws configure`, or AWS_PROFILE).", file=sys.stderr)
        return 2
    case_dir = Path(args.case_dir)
    facts = case_dir / "case_facts.yaml"
    cf = load(facts)
    seeded = seed(facts)
    ids = dict(zip([b.id for b in cf.batches], seeded["batch_ids"], strict=True))
    wanted = list(ids) if args.batch == "all" else [args.batch]
    if unknown := [b for b in wanted if b not in ids]:
        print(f"unknown batch {unknown}; the case has {list(ids)}", file=sys.stderr)
        return 2
    print(f"models: classify {config.CLASSIFY_MODEL_ID}, extract {config.EXTRACT_MODEL_ID}, embed {config.EMBED_MODEL_ID}; "
          f"OCR {config.OCR_PROVIDER}")
    for b in wanted:
        pdf = case_dir / "rendered" / f"{b}.pdf"
        if not pdf.exists():
            print(f"{pdf} not found; run `make render` first", file=sys.stderr)
            return 2
        try:
            stats = ingest_batch(seeded["claim_id"], ids[b], pdf.read_bytes(), force=args.force)
        except IngestError as e:
            print(f"{b}: {e}", file=sys.stderr)
            return 1
        print(summary(f"{b} ({ids[b]})", stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
