"""Health check for the configured providers: models, structured output, embeddings and OCR.

Usage (from backend/):
    python -m firstpass.llm check
Exit code 1 if any check fails.
"""
import argparse
import sys
import time
from pathlib import Path

from pydantic import BaseModel

from .. import bedrock, config, ocr
from .embed import embed_with_usage

SAMPLE_PDF = Path(__file__).resolve().parents[3] / "data" / "cases" / "file_a" / "rendered" / "b1.pdf"


class Probe(BaseModel):
    word: str
    number: int


def _reply_check(model_id: str):
    r = bedrock.converse(model_id, "Reply with exactly one word.", [{"role": "user", "content": [{"text": "Say ready."}]}],
                         max_tokens=200)
    return f"reply {r.text.strip()[:30]!r}", r.input_tokens + r.output_tokens


def _structured_check():
    out, usage = bedrock.structured(config.EXTRACT_MODEL_ID, "You fill in forms.",
                                    "Record the word 'ready' and the number 7.", Probe, "record_probe", max_tokens=300)
    path = "JSON fallback" if config.EXTRACT_MODEL_ID in bedrock._no_forced_tool else "forced tool"
    return f"{path}: {out.model_dump()}", usage.input_tokens + usage.output_tokens


def _embed_check():
    vecs, tokens = embed_with_usage(["lumbar spine MRI"])
    return f"dimension {len(vecs[0])}", tokens


def _ocr_check():
    provider = ocr.get_provider()
    if provider is None:
        return "skipped (OCR_PROVIDER=none)", 0
    if not SAMPLE_PDF.exists():
        raise FileNotFoundError(f"{SAMPLE_PDF} not found; run `make render` first")
    page = ocr.ocr_page(SAMPLE_PDF.read_bytes(), 2, provider)  # claim page 3: a faxed page
    if page.source == "failed":
        raise RuntimeError(page.failed_reason)
    text = " ".join(page.text.split())[:120]
    return f"confidence {page.ocr_confidence:.2f}: {text!r}", 0


def check() -> int:
    checks = [
        ("small model", f"{config.LLM_PROVIDER} {config.CLASSIFY_MODEL_ID}", lambda: _reply_check(config.CLASSIFY_MODEL_ID)),
        ("frontier model", f"{config.LLM_PROVIDER} {config.EXTRACT_MODEL_ID}", lambda: _reply_check(config.EXTRACT_MODEL_ID)),
        ("structured", f"{config.LLM_PROVIDER} {config.EXTRACT_MODEL_ID}", _structured_check),
        ("embedding", f"{config.EMBED_PROVIDER} {config.EMBED_MODEL_ID}", _embed_check),
        ("ocr", config.OCR_PROVIDER, _ocr_check),
    ]
    failed = 0
    for name, target, fn in checks:
        t0 = time.perf_counter()
        try:
            detail, tokens = fn()
            status = "ok"
        except Exception as e:  # report and continue; messages here never carry document text
            detail, tokens, status = f"{type(e).__name__}: {str(e)[:200]}", 0, "FAIL"
            failed += 1
        ms = (time.perf_counter() - t0) * 1000
        print(f"{status:4}  {name:15} {target:45} {ms:7.0f} ms  {tokens:6} tok  {detail}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["check"])
    ap.parse_args(argv)
    return check()


if __name__ == "__main__":
    sys.exit(main())
