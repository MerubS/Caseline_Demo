"""Citation verification (CIT-1 to CIT-5).

Every finding must carry an exact quote. Code, not a model, checks that the quote is really on
the cited page and returns character offsets for highlighting. A finding that fails is marked
unverified and goes to the reviewer's "needs check" queue instead of being shown as fact.

Matching works on normalized text (NFKC, lowercase, letters and digits only, single spaces) so
line breaks, hyphenation-free reflow and punctuation differences between the model's quote and
the PDF text don't matter. OCR noise is handled by a fuzzy match above a threshold. Short quotes
must match exactly, because a 10-character string fuzzily matches almost anything.
"""
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz

from . import config


@dataclass(frozen=True)
class Verification:
    verified: bool
    score: float           # 0-100
    start: int | None      # character offsets into the original page text
    end: int | None
    reason: str = ""


def normalize(text: str) -> tuple[str, list[int]]:
    """Returns the normalized text and, for each normalized character, its index in `text`."""
    out: list[str] = []
    index: list[int] = []
    pending_space = False
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFKC", ch).lower():
            if c.isalnum():
                if pending_space and out:
                    out.append(" ")
                    index.append(i)
                out.append(c)
                index.append(i)
                pending_space = False
            else:
                pending_space = True
    return "".join(out), index


def _span(index: list[int], start: int, end: int, text_len: int) -> tuple[int, int]:
    """Maps a normalized [start, end) back to original offsets."""
    s = index[start]
    e = index[end - 1] + 1 if end - 1 < len(index) else text_len
    return s, e


def verify(quote: str, page_text: str, threshold: float | None = None,
           min_fuzzy_chars: int | None = None) -> Verification:
    threshold = config.CITATION_MATCH_THRESHOLD if threshold is None else threshold
    min_fuzzy = config.CITATION_MIN_FUZZY_CHARS if min_fuzzy_chars is None else min_fuzzy_chars

    q, _ = normalize(quote)
    p, index = normalize(page_text)
    if not q:
        return Verification(False, 0.0, None, None, "empty quote")
    if not p:
        return Verification(False, 0.0, None, None, "page has no text")

    at = p.find(q)
    if at != -1:
        s, e = _span(index, at, at + len(q), len(page_text))
        return Verification(True, 100.0, s, e)

    if len(q) < min_fuzzy:
        return Verification(False, 0.0, None, None, "short quote not found exactly")

    match = fuzz.partial_ratio_alignment(q, p)
    if match is None or match.score < threshold:
        score = match.score if match else 0.0
        return Verification(False, round(score, 1), None, None, f"best match {score:.0f} below {threshold:.0f}")
    s, e = _span(index, match.dest_start, match.dest_end, len(page_text))
    return Verification(True, round(match.score, 1), s, e)
