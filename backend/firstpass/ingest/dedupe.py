"""Near-duplicate pages (ING-6): a rescanned (OCR) copy of a page never hashes like the typed original.

Measured on file A's 30 typed pages (text layer) against simulated OCR rescans: whole-page similarity alone
cannot tell a rescan from a different report on the same form. Two PR-2s from different visits score 97 on fuzz.ratio and 98 on
token_set_ratio, higher than a rescan with OCR noise. What differs between them is their dates. So a page is a
near duplicate when:
  - normalized lengths are within 15%,
  - fuzz.ratio on normalized text >= 88, and
  - their dates (MM/DD/YYYY) appear in the same order, each pair fuzzily equal (one OCR digit error is fine),
    with at most one extra date on one side (the copy service's stamp).
On file A this gives no false positives among different pages, and finds every simulated rescan at 1% character
noise. Missing a duplicate costs repeated events; a false positive silently drops real ones, so precision wins.
"""
import re

from rapidfuzz import fuzz

from .. import config
from ..citations import normalize

_DATE = re.compile(r"\b\d{1,2}\s*/\s*\d{1,2}\s*/\s*\d{2,4}\b")
DATE_MATCH = 85  # fuzz.ratio between two dates: one wrong digit out of ten still matches


def dates(text: str) -> list[str]:
    return [re.sub(r"\s", "", d) for d in _DATE.findall(text)]


def same_dates(a: list[str], b: list[str]) -> bool:
    if abs(len(a) - len(b)) > 1:
        return False
    return all(fuzz.ratio(x, y) >= DATE_MATCH for x, y in zip(a, b, strict=False))


def near_duplicate_score(norm: str, text_dates: list[str], other_norm: str, other_dates: list[str]) -> float | None:
    """The similarity score when one page is a near duplicate of the other, else None. Takes what prepare()
    returns for each page, computed once per page, because this runs for every pair."""
    longest = max(len(norm), len(other_norm))
    if not longest or abs(len(norm) - len(other_norm)) > config.NEAR_DUP_MAX_LEN_DIFF * longest:
        return None
    score = fuzz.ratio(norm, other_norm)
    if score < config.NEAR_DUP_MIN_SCORE or not same_dates(text_dates, other_dates):
        return None
    return round(score, 1)


def prepare(text: str) -> tuple[str, list[str]]:
    return normalize(text)[0], dates(text)
