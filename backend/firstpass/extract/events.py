"""Event and reference extraction with the frontier model (EXT-3 to EXT-6, EXT-8, EXT-9)."""
from .. import bedrock, config, prompts
from ..citations import normalize
from .types import DocExtraction, DocGroup, DocReferenceOut, ExtractedEventOut, ExtractionFromModel, item_id

PROMPT = "extract_v1"
WINDOW = 8  # pages per call
OVERLAP = 1


def windows(n: int, size: int = WINDOW, overlap: int = OVERLAP) -> list[range]:
    """Page windows over a document of n pages: 12 pages -> [0..7], [7..11]."""
    if n <= size:
        return [range(n)]
    out, start = [], 0
    while True:
        out.append(range(start, min(start + size, n)))
        if start + size >= n:
            return out
        start += size - overlap


def _user_text(pages: list[tuple[int, str]], group: DocGroup) -> str:
    head = [f"Document type (from classification): {group.doc_type.value}"]
    if group.doc_date:
        head.append(f"Document date: {group.doc_date.isoformat()}")
    if group.author:
        head.append(f"Author: {group.author}")
    body = "\n\n".join(f"=== PAGE {n} ===\n{text}" for n, text in pages)
    return "\n".join(head) + "\n\n" + body


def extract_document(pages: list[tuple[int, str]], group: DocGroup) -> DocExtraction:
    """All events and references in one document. `pages` are (claim page number, text) in order.

    Long documents go in windows of 8 pages with 1 page of overlap; items found twice (same page and
    quote) are kept once.
    """
    prompt = prompts.load(PROMPT)
    result = DocExtraction(pages=[n for n, _ in pages], doc_type=group.doc_type, prompt_version=prompt.version,
                           model_id=config.EXTRACT_MODEL_ID)
    seen: set[tuple] = set()
    for w in windows(len(pages)):
        chunk = [pages[i] for i in w]
        out, usage = bedrock.structured(config.EXTRACT_MODEL_ID, prompt.text, _user_text(chunk, group),
                                        ExtractionFromModel, "record_extraction", max_tokens=8000)
        result.calls += 1
        result.input_tokens += usage.input_tokens
        result.output_tokens += usage.output_tokens
        result.cost_usd = round(result.cost_usd + bedrock.usage_cost(usage), 6)
        for e in out.events:
            key = ("e", e.page, normalize(e.quote)[0], e.event_type)
            if key not in seen:
                seen.add(key)
                result.events.append(ExtractedEventOut(**e.model_dump(), id=item_id("ev", e.page, e.quote)))
        for r in out.references:
            key = ("r", r.page, normalize(r.quote)[0], r.ref_type)
            if key not in seen:
                seen.add(key)
                result.references.append(DocReferenceOut(**r.model_dump(), id=item_id("rf", r.page, r.quote)))
    return result
