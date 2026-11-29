"""PDF -> one text per page, plus the check that decides which pages need OCR (ING-4)."""
import io

from pypdf import PdfReader

from . import config


def read_pages(data: bytes) -> list[str]:
    reader = PdfReader(io.BytesIO(data))
    return [(page.extract_text() or "") for page in reader.pages]


def looks_scanned(text: str, min_chars: int | None = None) -> bool:
    """A page with almost no extractable text is an image (scan, fax, handwriting)."""
    limit = config.SCANNED_PAGE_MIN_CHARS if min_chars is None else min_chars
    return len("".join(text.split())) < limit
