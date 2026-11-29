"""Render a case's facts into the claim-file PDFs, one per batch, plus a page manifest (DATA-2, DATA-4, DATA-6).

Pages follow CaseFacts.page_map(): batch by batch, document by document, so the answer key's page numbers
are the PDF's page numbers. Every quote is checked to be on its declared page and on no other page of its
document; if one does not fit, rendering stops with LayoutError instead of moving it.

Output is deterministic: fixed PDF metadata (reportlab invariant mode) and one seeded random generator per
page for the scan and fax effects.

Usage:
    python -m firstpass.synthetic.render data/cases/file_a/case_facts.yaml [--out DIR] [--seed 7]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import zlib
from pathlib import Path

import numpy as np
from reportlab import rl_config
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from ..citations import normalize
from . import effects
from .casefacts import CaseFacts, Document, load, validate
from .templates import PAGE_H, PAGE_W, TEMPLATES, Ctx, LayoutError, Page, generic, mdy

IMAGE_RENDERS = {"scanned", "fax", "handwritten"}
# Binary streams: ASCII85 encoding is slow in pure Python and only makes files bigger.
rl_config.useA85 = 0


def _rng(seed: int, *parts: object) -> np.random.Generator:
    key = ":".join(str(p) for p in parts).encode("utf-8")
    return np.random.default_rng([seed, zlib.crc32(key)])


def _canvas(buf: io.BytesIO, title: str) -> Canvas:
    c = Canvas(buf, pagesize=(PAGE_W, PAGE_H), invariant=1, pageCompression=1)
    c.setTitle(title)
    c.setAuthor("First Pass synthetic data generator")
    c.setSubject("SYNTHETIC - NOT REAL PATIENT DATA")
    c.setCreator("firstpass.synthetic.render")
    return c


def _check_quotes(page: Page, src: Document) -> list[str]:
    """Each quote of `src` must be on its declared page and on no other page. Returns the quotes placed here."""
    placed = normalize(" ".join(page.log))[0]
    here = []
    for quote, declared in src.quotes().items():
        found = normalize(quote)[0] in placed
        if declared == page.number and not found:
            raise LayoutError(f"{page.doc.id} page {page.number}: quote was not placed: {quote!r}")
        if declared != page.number and found:
            raise LayoutError(f"{page.doc.id} page {page.number}: quote declared on page {declared} also appears here: {quote!r}")
        if found:
            here.append(quote)
    return here


class _Renderer:
    def __init__(self, cf: CaseFacts, seed: int):
        self.cf, self.seed, self.ctx = cf, seed, Ctx(cf)
        self.docs = {d.id: d for d in cf.documents}
        self.pages = cf.page_map()

    def _draw(self, c: Canvas, doc: Document, n: int, fax_header: str | None = None, stamp: str | None = None) -> list[str]:
        """Draws page n of `doc` as vector content. Duplicates draw their original's content."""
        src = self.docs[doc.duplicate_of] if doc.duplicate_of else doc
        page = Page(c, self.ctx, src, n, src.title, fax_header=fax_header)
        TEMPLATES.get(src.type, generic)(page, self.ctx, src)
        if stamp:
            page.stamp(stamp)
        placed = _check_quotes(page, src)
        c.showPage()
        return placed

    def _custodian_date(self, doc: Document) -> str:
        """Date of the custodian declaration in the same batch from the same author (the copy service's production)."""
        decl = next((d for d in self.cf.documents if d.type == "custodian_declaration" and d.batch == doc.batch
                     and d.author == doc.author), None)
        if decl is None:
            raise LayoutError(f"{doc.id}: duplicate has no custodian declaration from {doc.author} in {doc.batch}")
        return mdy(decl.date)

    def _fax_header(self, doc: Document, n: int) -> str:
        r = _rng(self.seed, doc.id, "fax")
        facility, _ = self.ctx.author_place(doc.author)
        hh, mm = int(r.integers(8, 18)), int(r.integers(0, 60))
        return (f"FROM: {facility}  FAX (909) 555-01{int(r.integers(10, 100)):02d}  {mdy(doc.date)} {hh:02d}:{mm:02d}"
                f"  P.{n:03d}/{doc.pages:03d}")

    def _image_pages(self, doc: Document) -> tuple[list[bytes], list[list[str]], str]:
        """Renders the document as vectors, rasterizes, applies its look. Returns image bytes per page."""
        look = "scanned" if doc.duplicate_of else doc.render
        stamp = f"PRODUCED BY CUSTODIAN {self._custodian_date(doc)}" if doc.duplicate_of else None
        buf = io.BytesIO()
        tmp = _canvas(buf, doc.id)
        placed = [self._draw(tmp, doc, n, fax_header=self._fax_header(doc, n) if look == "fax" else None, stamp=stamp)
                  for n in range(1, doc.pages + 1)]
        tmp.save()
        dpi = effects.FAX_DPI if look == "fax" else effects.SCAN_DPI
        out = []
        for n, img in enumerate(effects.rasterize(buf.getvalue(), dpi), start=1):
            rng = _rng(self.seed, doc.id, n)
            out.append(effects.png(effects.fax(img, rng)) if look == "fax" else effects.jpeg(effects.scan(img, rng)))
        return out, placed, look

    def batch_pdf(self, batch_id: str) -> tuple[bytes, list[dict]]:
        batch = next(b for b in self.cf.batches if b.id == batch_id)
        docs = [d for d in self.cf.documents if d.batch == batch_id]
        first = min(self.pages[d.id][0] for d in docs)
        buf = io.BytesIO()
        c = _canvas(buf, f"{self.cf.case['title']}: {batch.label}")
        rows: list[dict] = []
        for doc in docs:
            image = doc.render in IMAGE_RENDERS or doc.duplicate_of
            if image:
                images, placed, look = self._image_pages(doc)
                for img in images:
                    c.drawImage(ImageReader(io.BytesIO(img)), 0, 0, PAGE_W, PAGE_H)
                    c.showPage()
            else:
                look = doc.render
                placed = [self._draw(c, doc, n) for n in range(1, doc.pages + 1)]
            for n in range(1, doc.pages + 1):
                claim_page = self.pages[doc.id][0] + n - 1
                row = {"page": claim_page, "batch": batch_id, "page_in_batch": claim_page - first + 1, "document": doc.id,
                       "document_page": n, "doc_type": doc.type.value, "render": look, "text_layer": not image,
                       "quotes": placed[n - 1]}
                if doc.duplicate_of:
                    row["duplicate_of_page"] = self.pages[doc.duplicate_of][0] + n - 1
                rows.append(row)
        c.save()
        return buf.getvalue(), rows


def render_case(facts_path: str | Path, out_dir: str | Path | None = None, seed: int = 7) -> dict:
    """Writes <out_dir>/<batch>.pdf for every batch and manifest.json. Returns the manifest."""
    facts_path = Path(facts_path)
    out = Path(out_dir) if out_dir else facts_path.parent / "rendered"
    cf = load(facts_path)
    if errors := validate(cf):
        raise ValueError("invalid case facts:\n" + "\n".join(errors))
    r = _Renderer(cf, seed)
    out.mkdir(parents=True, exist_ok=True)
    manifest: dict = {"case_id": cf.case["id"], "synthetic": True, "seed": seed, "files": {}, "pages": []}
    for b in cf.batches:
        pdf, rows = r.batch_pdf(b.id)
        (out / f"{b.id}.pdf").write_bytes(pdf)
        manifest["files"][b.id] = {"file": f"{b.id}.pdf", "pages": len(rows), "sha256": hashlib.sha256(pdf).hexdigest()}
        manifest["pages"].extend(rows)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path", help="case_facts.yaml")
    ap.add_argument("--out", help="output folder (default: rendered/ next to the case facts)")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)
    try:
        m = render_case(args.path, args.out, args.seed)
    except LayoutError as e:
        print(f"ERROR {e}", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else Path(args.path).parent / "rendered"
    for bid, f in m["files"].items():
        print(f"{bid}: {f['pages']} pages -> {out / f['file']}")
    print(f"manifest: {out / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
