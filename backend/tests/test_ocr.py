"""OCR routing, Textract parsing, cache and failure isolation. No network, no AWS."""
import io
import time

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

from firstpass import ocr
from firstpass.ocr import CachedOcr, FakeOcr, OcrLine, TextractOcr, extract_pages, parse_textract

TYPED = "Work status: temporarily totally disabled (TTD) until next visit. Next visit in four weeks."


def typed_page() -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf)
    c.drawString(72, 700, TYPED)
    c.showPage()
    c.save()
    return buf.getvalue()


def image_page(gray: int) -> bytes:
    """Image-only page: a flat gray sheet with a box, saved by Pillow as a PDF (no text layer)."""
    img = Image.new("L", (425, 550), gray)
    ImageDraw.Draw(img).rectangle((40, 40, 200, 90), outline=0, width=3)
    buf = io.BytesIO()
    img.save(buf, "PDF", resolution=50)
    return buf.getvalue()


def join(*pdfs: bytes) -> bytes:
    w = PdfWriter()
    for p in pdfs:
        for page in PdfReader(io.BytesIO(p)).pages:
            w.add_page(page)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def gray_of(png: bytes) -> int:
    """The page's background gray level, read back from the rasterized PNG (identifies the page)."""
    return Image.open(io.BytesIO(png)).getpixel((5, 5))


class Boom:
    name = "boom"

    def ocr_image(self, png: bytes):
        raise AssertionError("provider must not be called")


def test_typed_page_uses_text_layer_and_never_calls_the_provider():
    pages = extract_pages(typed_page(), Boom())
    assert len(pages) == 1
    p = pages[0]
    assert p.source == "text_layer" and p.ocr_confidence is None and p.lines == []
    assert "temporarily totally disabled" in p.text


def test_image_page_goes_to_ocr_with_joined_text_and_mean_confidence():
    lines = [OcrLine("Visit 9. Pain 5/10.", 0.9, (0.1, 0.1, 0.5, 0.02)),
             OcrLine("Patient reports he returned to modified duty.", 0.7, (0.1, 0.2, 0.6, 0.02))]
    fake = FakeOcr(lines)
    pages = extract_pages(join(typed_page(), image_page(200)), fake)
    assert [p.source for p in pages] == ["text_layer", "ocr"]
    p = pages[1]
    assert p.text == "Visit 9. Pain 5/10.\nPatient reports he returned to modified duty."
    assert p.ocr_confidence == pytest.approx(0.8)
    assert p.lines == lines
    assert fake.calls == 1


CANNED = {
    "DocumentMetadata": {"Pages": 1},
    "Blocks": [
        {"BlockType": "PAGE", "Id": "p", "Confidence": 99.9,
         "Geometry": {"BoundingBox": {"Left": 0, "Top": 0, "Width": 1, "Height": 1}}},
        {"BlockType": "LINE", "Id": "l1", "Text": "Visit 3. Pain 5/10.", "Confidence": 97.5,
         "Geometry": {"BoundingBox": {"Left": 0.12, "Top": 0.30, "Width": 0.40, "Height": 0.02}}},
        {"BlockType": "WORD", "Id": "w1", "Text": "Visit", "Confidence": 99.0,
         "Geometry": {"BoundingBox": {"Left": 0.12, "Top": 0.30, "Width": 0.05, "Height": 0.02}}},
        {"BlockType": "LINE", "Id": "l2", "Text": "Tolerated core stabilization exercises.", "Confidence": 61.0,
         "Geometry": {"BoundingBox": {"Left": 0.12, "Top": 0.34, "Width": 0.55, "Height": 0.02}}},
        {"BlockType": "WORD", "Id": "w2", "Text": "Tolerated", "Confidence": 60.0,
         "Geometry": {"BoundingBox": {"Left": 0.12, "Top": 0.34, "Width": 0.1, "Height": 0.02}}},
    ],
}


def test_textract_response_keeps_only_lines_in_order_with_normalized_values():
    lines = parse_textract(CANNED)
    assert [ln.text for ln in lines] == ["Visit 3. Pain 5/10.", "Tolerated core stabilization exercises."]
    assert [ln.confidence for ln in lines] == [pytest.approx(0.975), pytest.approx(0.61)]
    assert lines[1].bbox == (0.12, 0.34, 0.55, 0.02)


def test_textract_provider_sends_png_bytes_through_the_client_hook():
    class FakeClient:
        def __init__(self):
            self.kwargs = None

        def detect_document_text(self, **kwargs):
            self.kwargs = kwargs
            return CANNED

    fake = FakeClient()
    ocr.set_client(fake)
    try:
        pages = extract_pages(image_page(180), TextractOcr())
    finally:
        ocr.set_client(None)
    assert fake.kwargs["Document"]["Bytes"].startswith(b"\x89PNG")
    assert pages[0].source == "ocr" and pages[0].text.startswith("Visit 3.")


def test_cache_hit_makes_no_provider_call(tmp_path):
    inner = FakeOcr([OcrLine("cached line", 0.88, (0.1, 0.1, 0.2, 0.02))])
    cached = CachedOcr(inner, tmp_path)
    doc = join(image_page(120), image_page(160))
    first = extract_pages(doc, cached)
    assert inner.calls == 2 and cached.misses == 2 and cached.hits == 0
    second = extract_pages(doc, cached)
    assert inner.calls == 2 and cached.hits == 2
    assert first == second


def test_one_failing_page_does_not_fail_the_others():
    def flaky(png: bytes):
        if gray_of(png) == 150:
            raise RuntimeError("page text that must never reach the logs")
        return [OcrLine(f"gray {gray_of(png)}", 0.9, (0, 0, 1, 0.1))]

    pages = extract_pages(join(image_page(100), image_page(150), typed_page(), image_page(200)), FakeOcr(flaky), max_workers=3)
    assert [p.source for p in pages] == ["ocr", "failed", "text_layer", "ocr"]
    bad = pages[1]
    assert bad.text == "" and bad.failed_reason == "ocr error: RuntimeError"
    assert pages[0].text == "gray 100" and pages[3].text == "gray 200"


def test_failure_reason_and_log_never_include_page_text(caplog):
    def boom(png: bytes):
        raise ValueError("Patient reports he returned to modified duty")

    pages = extract_pages(image_page(90), FakeOcr(boom))
    assert pages[0].source == "failed"
    assert "Patient" not in (pages[0].failed_reason or "")
    assert "Patient" not in caplog.text and "page index 0" in caplog.text


def test_output_keeps_page_order_with_parallel_workers():
    grays = [30, 60, 90, 120, 150, 180]

    def slow_first(png: bytes):
        g = gray_of(png)
        time.sleep((255 - g) / 2000)  # earlier pages finish last
        return [OcrLine(f"gray {g}", 0.9, (0, 0, 1, 0.1))]

    pages = extract_pages(join(*(image_page(g) for g in grays)), FakeOcr(slow_first), max_workers=4)
    assert [p.index for p in pages] == list(range(6))
    assert [p.text for p in pages] == [f"gray {g}" for g in grays]


def test_no_provider_marks_image_pages_failed():
    pages = extract_pages(join(typed_page(), image_page(100)), None)
    assert [p.source for p in pages] == ["text_layer", "failed"]
