"""Text for every page: the PDF's text layer where it has one, Amazon Textract where it doesn't (ING-3, ING-4).

Pages with too little extractable text (scans, faxes, handwriting, rescanned duplicates) are rasterized and
sent to OCR in a thread pool. One bad page never fails the call: it comes back with source="failed" and a
short reason. Logs carry page indexes and error codes, never page text (SEC-5).

Usage:
    python -m firstpass.ocr check ../data/cases/file_a      # OCR quality on the rendered case PDFs
    python -m firstpass.ocr page ../data/cases/file_a/rendered/b1.pdf 3
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import os
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal, Protocol

import boto3
import pypdfium2 as pdfium
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from . import config, pdf
from .citations import verify

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class OcrLine:
    text: str
    confidence: float  # 0-1
    bbox: tuple[float, float, float, float]  # left, top, width, height, normalized 0-1


@dataclass(frozen=True)
class PageText:
    index: int  # 0-based page index in the PDF
    text: str
    source: Literal["text_layer", "ocr", "failed"]
    ocr_confidence: float | None  # mean line confidence, 0-1, OCR pages only
    lines: list[OcrLine] = field(default_factory=list)  # OCR pages only
    failed_reason: str | None = None


class OcrProvider(Protocol):
    def ocr_image(self, png: bytes) -> list[OcrLine]: ...


# ---------- Textract ----------

_client = None


def client():
    global _client
    if _client is None:
        _client = boto3.client(
            "textract", region_name=config.AWS_REGION,
            config=Config(max_pool_connections=16, retries={"max_attempts": 6, "mode": "adaptive"}),
        )
    return _client


def set_client(fake) -> None:
    """Tests swap in a fake client so no AWS calls run in CI."""
    global _client
    _client = fake


def parse_textract(response: dict) -> list[OcrLine]:
    """LINE blocks in the order Textract returns them; confidence 0-100 becomes 0-1."""
    out = []
    for b in response.get("Blocks", []):
        if b.get("BlockType") != "LINE":
            continue
        box = b.get("Geometry", {}).get("BoundingBox", {})
        out.append(OcrLine(text=b.get("Text", ""), confidence=float(b.get("Confidence", 0.0)) / 100,
                           bbox=(box.get("Left", 0.0), box.get("Top", 0.0), box.get("Width", 0.0), box.get("Height", 0.0))))
    return out


class TextractOcr:
    name = "textract"

    def __init__(self) -> None:
        self.calls = 0
        self._lock = threading.Lock()

    def ocr_image(self, png: bytes) -> list[OcrLine]:
        with self._lock:
            self.calls += 1
        return parse_textract(client().detect_document_text(Document={"Bytes": png}))


def tesseract_lines(data: dict, width: int, height: int) -> list[OcrLine]:
    """pytesseract.image_to_data(output_type=DICT) -> lines, in reading order. Words are grouped by
    (block, paragraph, line); confidence is the mean word confidence (0-1); boxes are normalized 0-1."""
    lines: dict[tuple, list[int]] = {}
    for i, word in enumerate(data["text"]):
        if int(data["level"][i]) == 5 and str(word).strip() and float(data["conf"][i]) >= 0:
            lines.setdefault((data["block_num"][i], data["par_num"][i], data["line_num"][i]), []).append(i)
    out = []
    for idx in lines.values():
        left = min(data["left"][i] for i in idx)
        top = min(data["top"][i] for i in idx)
        right = max(data["left"][i] + data["width"][i] for i in idx)
        bottom = max(data["top"][i] + data["height"][i] for i in idx)
        out.append(OcrLine(text=" ".join(str(data["text"][i]).strip() for i in idx),
                           confidence=sum(float(data["conf"][i]) for i in idx) / len(idx) / 100,
                           bbox=(left / width, top / height, (right - left) / width, (bottom - top) / height)))
    return out


class TesseractOcr:
    """Local OCR with Tesseract (no cloud account). Needs the tesseract binary; TESSERACT_CMD points at it on Windows."""
    name = "tesseract"

    def __init__(self) -> None:
        import pytesseract

        if config.TESSERACT_CMD:
            pytesseract.pytesseract.tesseract_cmd = config.TESSERACT_CMD
        self._tess = pytesseract
        self.calls = 0
        self._lock = threading.Lock()

    def ocr_image(self, png: bytes) -> list[OcrLine]:
        from PIL import Image

        with self._lock:
            self.calls += 1
        img = Image.open(io.BytesIO(png))
        data = self._tess.image_to_data(img, output_type=self._tess.Output.DICT)
        return tesseract_lines(data, img.width, img.height)


class FakeOcr:
    """Returns preset lines, or the result of a function of the image bytes. For tests and offline runs."""
    name = "fake"

    def __init__(self, lines: list[OcrLine] | Callable[[bytes], list[OcrLine]] | None = None) -> None:
        self.lines = lines if lines is not None else []
        self.calls = 0
        self._lock = threading.Lock()

    def ocr_image(self, png: bytes) -> list[OcrLine]:
        with self._lock:
            self.calls += 1
        return self.lines(png) if callable(self.lines) else list(self.lines)


class CachedOcr:
    """Caches any provider's lines as JSON, keyed by the SHA-256 of the image. A hit makes no provider call.

    Each provider gets its own subfolder, so fake results never answer for Textract.
    """

    def __init__(self, provider: OcrProvider, cache_dir: str | Path) -> None:
        self.provider = provider
        self.dir = Path(cache_dir) / getattr(provider, "name", type(provider).__name__.lower())
        self.hits = self.misses = 0
        self._lock = threading.Lock()

    def _path(self, png: bytes) -> Path:
        key = hashlib.sha256(png).hexdigest()
        return self.dir / key[:2] / f"{key}.json"

    def ocr_image(self, png: bytes) -> list[OcrLine]:
        path = self._path(png)
        if path.exists():
            with self._lock:
                self.hits += 1
            data = json.loads(path.read_text(encoding="utf-8"))
            return [OcrLine(d["text"], d["confidence"], tuple(d["bbox"])) for d in data["lines"]]
        with self._lock:
            self.misses += 1  # counts every provider call, including ones that fail
        lines = self.provider.ocr_image(png)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps({"lines": [asdict(ln) for ln in lines]}), encoding="utf-8")
        os.replace(tmp, path)  # atomic, so a crash never leaves half a cache entry
        return lines


def get_provider() -> OcrProvider | None:
    """From config.OCR_PROVIDER: textract | tesseract | fake | none. None means image pages come back as failed."""
    kind = config.OCR_PROVIDER.lower()
    if kind == "none":
        return None
    if kind == "textract":
        return CachedOcr(TextractOcr(), config.OCR_CACHE_DIR)
    if kind == "tesseract":
        return CachedOcr(TesseractOcr(), config.OCR_CACHE_DIR)
    if kind == "fake":
        return CachedOcr(FakeOcr(), config.OCR_CACHE_DIR)
    raise ValueError(f"unknown OCR_PROVIDER {config.OCR_PROVIDER!r} (textract | tesseract | fake | none)")


# ---------- pages ----------

_pdfium_lock = threading.Lock()  # pdfium is not thread-safe


def rasterize(pdf_bytes: bytes, index: int, dpi: int) -> bytes:
    """PNG (grayscale) of one page."""
    with _pdfium_lock:
        doc = pdfium.PdfDocument(pdf_bytes)
        try:
            img = doc[index].render(scale=dpi / 72, grayscale=True).to_pil().convert("L")
        finally:
            doc.close()
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _reason(e: Exception) -> str:
    """Short, text-free failure reason: the AWS error code or the exception class."""
    if isinstance(e, ClientError):
        return f"textract error: {e.response.get('Error', {}).get('Code', 'unknown')}"
    if isinstance(e, BotoCoreError):
        return f"aws error: {type(e).__name__}"
    return f"ocr error: {type(e).__name__}"


def ocr_page(pdf_bytes: bytes, index: int, provider: OcrProvider | None, dpi: int | None = None) -> PageText:
    if provider is None:
        return PageText(index, "", "failed", None, [], "OCR is turned off (OCR_PROVIDER=none)")
    try:
        lines = provider.ocr_image(rasterize(pdf_bytes, index, dpi or config.OCR_DPI))
    except Exception as e:  # one page never fails the batch (ING-3)
        reason = _reason(e)
        log.warning("OCR failed for page index %d: %s", index, reason)
        return PageText(index, "", "failed", None, [], reason)
    conf = sum(ln.confidence for ln in lines) / len(lines) if lines else 0.0
    return PageText(index, "\n".join(ln.text for ln in lines), "ocr", conf, lines)


def extract_pages(pdf_bytes: bytes, provider: OcrProvider | None, max_workers: int | None = None,
                  on_page: Callable[[PageText], None] | None = None) -> list[PageText]:
    """Text for every page, in page order. Image-only pages go to OCR in parallel.

    `on_page` is called once per page, in page order, on the calling thread, as soon as that page and every
    page before it are ready (ingest stores pages and reports progress with it).
    """
    texts = pdf.read_pages(pdf_bytes)
    out: list[PageText | None] = [None] * len(texts)
    todo = []
    for i, t in enumerate(texts):
        if pdf.looks_scanned(t):
            todo.append(i)
        else:
            out[i] = PageText(i, t, "text_layer", None, [])
    emitted = 0

    def emit_ready() -> None:
        nonlocal emitted
        while on_page and emitted < len(out) and out[emitted] is not None:
            on_page(out[emitted])
            emitted += 1

    emit_ready()
    if todo:
        with ThreadPoolExecutor(max_workers=max_workers or config.OCR_MAX_WORKERS) as pool:
            for page in pool.map(lambda i: ocr_page(pdf_bytes, i, provider), todo):
                out[page.index] = page
                emit_ready()
    return [p for p in out if p is not None]


# ---------- CLI ----------


def _counts(provider: OcrProvider | None) -> tuple[int, int]:
    """(provider calls, cache hits)."""
    if isinstance(provider, CachedOcr):
        return provider.misses, provider.hits
    return getattr(provider, "calls", 0), 0


def check(case_dir: Path, provider: OcrProvider | None = None) -> dict:
    """Runs OCR on the rendered case and verifies each declared quote on each image page."""
    rendered = case_dir / "rendered"
    manifest = json.loads((rendered / "manifest.json").read_text(encoding="utf-8"))
    provider = provider if provider is not None else get_provider()
    pages = {b: extract_pages((rendered / f["file"]).read_bytes(), provider) for b, f in manifest["files"].items()}
    rows = []
    for m in manifest["pages"]:
        if m["text_layer"]:
            continue
        pt = pages[m["batch"]][m["page_in_batch"] - 1]
        results = [verify(q, pt.text) for q in m["quotes"]]
        failed = [r.score for r in results if not r.verified]
        rows.append({"page": m["page"], "batch": m["batch"], "document": m["document"], "render": m["render"],
                     "source": pt.source, "failed_reason": pt.failed_reason,
                     "ocr_confidence": round(pt.ocr_confidence, 4) if pt.ocr_confidence is not None else None,
                     "quotes_declared": len(results), "quotes_verified": len(results) - len(failed),
                     "best_failed_score": max(failed) if failed else None,
                     "failed_quotes": [q for q, r in zip(m["quotes"], results, strict=True) if not r.verified]})
    declared = sum(r["quotes_declared"] for r in rows)
    verified = sum(r["quotes_verified"] for r in rows)
    confs = [r["ocr_confidence"] for r in rows if r["ocr_confidence"] is not None]
    by_render = {}
    for kind in sorted({r["render"] for r in rows}):
        rs = [r for r in rows if r["render"] == kind]
        d = sum(r["quotes_declared"] for r in rs)
        by_render[kind] = {"pages": len(rs), "quotes_declared": d, "quotes_verified": sum(r["quotes_verified"] for r in rs),
                           "quote_recall": round(sum(r["quotes_verified"] for r in rs) / d, 4) if d else None}
    calls, hits = _counts(provider)
    totals = {"image_pages": len(rows), "pages_failed": sum(r["source"] == "failed" for r in rows),
              "mean_confidence": round(sum(confs) / len(confs), 4) if confs else None,
              "quotes_declared": declared, "quotes_verified": verified,
              "quote_recall": round(verified / declared, 4) if declared else None,
              "provider_calls": calls, "cache_hits": hits}
    notes = []
    hw = by_render.get("handwritten")
    if hw and hw["quote_recall"] is not None and hw["quote_recall"] < 1:
        notes.append(f"Known limitation: handwritten pages reach quote recall {hw['quote_recall']:.2f}; "
                     "the renderer is not changed to make OCR easier.")
    report = {"case_id": manifest["case_id"], "provider": config.OCR_PROVIDER, "dpi": config.OCR_DPI,
              "pages": rows, "by_render": by_render, "totals": totals, "notes": notes}
    (rendered / "ocr_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def _print_report(r: dict) -> None:
    print(f"{'page':>4}  {'render':<11} {'conf':>5}  {'quotes':>7}  best failed")
    for row in r["pages"]:
        conf = f"{row['ocr_confidence']:.2f}" if row["ocr_confidence"] is not None else "  -  "
        best = f"{row['best_failed_score']:.0f}" if row["best_failed_score"] is not None else ""
        status = f"  ({row['failed_reason']})" if row["source"] == "failed" else ""
        print(f"{row['page']:>4}  {row['render']:<11} {conf:>5}  {row['quotes_verified']:>3}/{row['quotes_declared']:<3}  {best}{status}")
    t = r["totals"]
    print(f"\nimage pages: {t['image_pages']} ({t['pages_failed']} failed)   mean confidence: {t['mean_confidence']}   "
          f"quote recall on OCR pages: {t['quotes_verified']}/{t['quotes_declared']} = {t['quote_recall']}")
    for kind, b in r["by_render"].items():
        print(f"  {kind:<11} pages {b['pages']:>2}   quote recall {b['quotes_verified']}/{b['quotes_declared']}")
    print(f"provider calls: {t['provider_calls']}   cache hits: {t['cache_hits']}")
    for n in r["notes"]:
        print(n)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="OCR quality on a rendered case (writes rendered/ocr_report.json)")
    c.add_argument("case_dir")
    pg = sub.add_parser("page", help="print one page's text and confidence")
    pg.add_argument("pdf")
    pg.add_argument("n", type=int, help="1-based page number in this PDF")
    args = ap.parse_args(argv)

    if args.cmd == "check":
        report = check(Path(args.case_dir))
        _print_report(report)
        print(f"wrote {Path(args.case_dir) / 'rendered' / 'ocr_report.json'}")
        return 0 if report["totals"]["pages_failed"] == 0 else 1

    data = Path(args.pdf).read_bytes()
    texts = pdf.read_pages(data)
    if not 1 <= args.n <= len(texts):
        print(f"page {args.n} is out of range (1-{len(texts)})", file=sys.stderr)
        return 2
    if pdf.looks_scanned(texts[args.n - 1]):
        pt = ocr_page(data, args.n - 1, get_provider())
    else:
        pt = PageText(args.n - 1, texts[args.n - 1], "text_layer", None, [])
    conf = f"{pt.ocr_confidence:.3f}" if pt.ocr_confidence is not None else "-"
    print(f"page {args.n}: source={pt.source} confidence={conf} lines={len(pt.lines)}"
          + (f" reason={pt.failed_reason}" if pt.failed_reason else ""))
    print(pt.text)
    return 0 if pt.source != "failed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
