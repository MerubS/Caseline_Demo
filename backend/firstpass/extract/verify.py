"""Quote check and repair for extracted items (CIT-1, CIT-2). Code, no model."""
from ..citations import verify
from .types import DocExtraction, ItemOut

__all__ = ["verify_extraction"]


def _check(item: ItemOut, page_texts: dict[int, str]) -> ItemOut:
    """Verifies the quote on its stated page; if it is not there, tries the document's other pages.

    Never drops an item: one that cannot be verified is kept with verified=False and the reason.
    """
    first = verify(item.quote, page_texts.get(item.page, ""))
    if first.verified:
        return item.model_copy(update={"verified": True, "verify_reason": None, "span_start": first.start,
                                       "span_end": first.end, "page_corrected": False})
    for n, text in page_texts.items():
        if n == item.page:
            continue
        v = verify(item.quote, text)
        if v.verified:
            return item.model_copy(update={"verified": True, "verify_reason": None, "span_start": v.start,
                                           "span_end": v.end, "page": n, "page_corrected": True})
    reason = first.reason if item.page in page_texts else f"page {item.page} is not in this document"
    return item.model_copy(update={"verified": False, "verify_reason": reason, "span_start": None, "span_end": None})


def verify_extraction(ext: DocExtraction, page_texts: dict[int, str]) -> DocExtraction:
    """`page_texts`: claim page number -> text, for every page of the document."""
    return ext.model_copy(update={"events": [_check(e, page_texts) for e in ext.events],
                                  "references": [_check(r, page_texts) for r in ext.references]})
