"""Image effects that make rendered pages look scanned, faxed or handwritten (DATA-4).

Every function takes a numpy Generator, so the same seed gives the same pixels. Output pages are images
only (no text layer), which is what sends them down the OCR path at ingest (ING-4).
"""
from __future__ import annotations

import io

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageFilter

SCAN_DPI = 150
FAX_DPI = 100


def rasterize(pdf: bytes, dpi: int) -> list[Image.Image]:
    """Every page of a PDF as a grayscale image."""
    doc = pdfium.PdfDocument(pdf)
    try:
        return [page.render(scale=dpi / 72, grayscale=True).to_pil().convert("L") for page in doc]
    finally:
        doc.close()


def _rotate(img: Image.Image, degrees: float) -> Image.Image:
    return img.rotate(degrees, resample=Image.Resampling.BILINEAR, fillcolor=255)


def scan(img: Image.Image, rng: np.random.Generator) -> Image.Image:
    """Photocopy look: slight skew, off-white paper, light noise and blur, a shadow along one edge."""
    img = _rotate(img, float(rng.uniform(-1.5, 1.5)))
    a = np.asarray(img, dtype=np.float32)
    a = a * 0.93 + 8  # paper is never pure white and ink never pure black
    a += rng.standard_normal(a.shape, dtype=np.float32) * 6
    h, w = a.shape
    # Faint shadow where the page lifted off the glass: darken the left edge (or right) and the top.
    edge = int(w * rng.uniform(0.03, 0.06))
    ramp = np.linspace(0.84, 1.0, edge, dtype=np.float32)
    if rng.random() < 0.5:
        a[:, :edge] *= ramp
    else:
        a[:, w - edge:] *= ramp[::-1]
    top = int(h * 0.015)
    a[:top, :] *= np.linspace(0.85, 1.0, top, dtype=np.float32)[:, None]
    out = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), "L")
    return out.filter(ImageFilter.GaussianBlur(radius=float(rng.uniform(0.5, 0.8))))


def fax(img: Image.Image, rng: np.random.Generator) -> Image.Image:
    """Fax look: 1-bit black and white, small skew, speckle and a few thin horizontal streaks."""
    img = _rotate(img, float(rng.uniform(-0.8, 0.8)))
    a = np.asarray(img, dtype=np.float32) + rng.standard_normal((img.height, img.width), dtype=np.float32) * 22
    bw = np.where(a < 150, 0, 255).astype(np.uint8)
    h, w = bw.shape
    for _ in range(int(rng.integers(2, 5))):  # thin streaks across part of the page
        y = int(rng.integers(0, h))
        x0 = int(rng.integers(0, w // 2))
        x1 = int(rng.integers(x0 + w // 4, w))
        bw[y, x0:x1] = 0
    specks = rng.random(bw.shape) < 0.00015
    bw[specks] = 0
    return Image.fromarray(bw, "L").convert("1").convert("L")


def jpeg(img: Image.Image, quality: int = 70) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, optimize=False, progressive=False)
    return buf.getvalue()


def png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("1").save(buf, "PNG", optimize=False)
    return buf.getvalue()
