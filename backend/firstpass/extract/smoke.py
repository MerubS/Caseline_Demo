"""Live smoke check: classify and extract a few pages of a rendered case with the real models.

Uses the PDF text layer only (no OCR), so image-only pages are reported and skipped.

Usage (from backend/):
    python -m firstpass.extract.smoke ../data/cases/file_a --pages 3,4,16,17
"""
import argparse
import json
import sys
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError

from .. import pdf
from .classify import classify_page
from .events import extract_document
from .group import group_pages
from .verify import verify_extraction


def load_pages(case_dir: Path, wanted: list[int]) -> list[tuple[int, str]]:
    """(claim page, text-layer text) for each wanted page that has a text layer."""
    rendered = case_dir / "rendered"
    manifest = json.loads((rendered / "manifest.json").read_text(encoding="utf-8"))
    rows = {r["page"]: r for r in manifest["pages"]}
    texts = {b: pdf.read_pages((rendered / f["file"]).read_bytes()) for b, f in manifest["files"].items()}
    out = []
    for n in wanted:
        row = rows.get(n)
        if row is None:
            print(f"p. {n}: not in the manifest, skipped", file=sys.stderr)
            continue
        text = texts[row["batch"]][row["page_in_batch"] - 1]
        if pdf.looks_scanned(text):
            print(f"p. {n}: {row['render']} page with no text layer (needs OCR), skipped", file=sys.stderr)
            continue
        out.append((n, text))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("case_dir")
    ap.add_argument("--pages", required=True, help="comma-separated claim page numbers, e.g. 3,4,16,17")
    args = ap.parse_args(argv)
    pages = load_pages(Path(args.case_dir), [int(x) for x in args.pages.split(",") if x.strip()])
    if not pages:
        print("no pages with a text layer to check", file=sys.stderr)
        return 1

    classes, prev, prev_n = [], None, None
    for n, text in pages:
        c = classify_page(text, prev if prev_n == n - 1 else None)  # previous page only when consecutive
        classes.append(c)
        prev, prev_n = c, n
    cost = sum(c.cost_usd for c in classes)
    tokens = sum(c.input_tokens + c.output_tokens for c in classes)
    print(json.dumps({"classification": [{"page": n, **c.model_dump(mode="json")} for (n, _), c in zip(pages, classes, strict=True)]},
                     indent=2))

    # Pages that are not consecutive never share a document.
    groups = [g for run in _consecutive_runs(pages) for g in _offset(group_pages([classes[i] for i in run]), run)]
    for g in groups:
        doc_pages = [pages[i] for i in g.pages]
        ext = verify_extraction(extract_document(doc_pages, g), dict(doc_pages))
        cost += ext.cost_usd
        tokens += ext.input_tokens + ext.output_tokens
        print(json.dumps({"document": {"pages": ext.pages, "doc_type": g.doc_type.value},
                          "extraction": ext.model_dump(mode="json", exclude={"pages", "doc_type"})}, indent=2))
        bad = [i.quote for i in [*ext.events, *ext.references] if not i.verified]
        if bad:
            print(f"!! {len(bad)} quote(s) did not verify on pages {ext.pages}", file=sys.stderr)
    print(f"\ntokens: {tokens:,}   cost: ${cost:.4f}")
    return 0


def _consecutive_runs(pages: list[tuple[int, str]]) -> list[list[int]]:
    runs: list[list[int]] = []
    for i, (n, _) in enumerate(pages):
        if runs and pages[runs[-1][-1]][0] == n - 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    return runs


def _offset(groups, run: list[int]):
    for g in groups:
        g.pages = [run[i] for i in g.pages]
    return groups


def run(argv: list[str] | None = None) -> int:
    try:
        return main(argv)
    except (BotoCoreError, ClientError) as e:  # credentials, model access, region
        print(f"Bedrock call failed: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(run())
