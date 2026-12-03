"""Near-duplicate pages (ING-6): a rescanned (OCR) copy of a page never hashes like the typed original.

Measured on file A's 30 typed pages (text layer) against simulated OCR rescans: whole-page similarity alone
cannot tell a rescan from a different report on the same form. Two PR-2s from different visits score 97 on fuzz.ratio and 98 on
token_set_ratio, higher than a rescan with OCR noise. What differs between them is their dates. So a page is a
near duplicate when:
  - normalized lengths are within 15%,
  - their dates (MM/DD/YYYY) are the same, in the same order, with at most one extra date on one side (the copy
    service's stamp), and
  - fuzz.ratio on normalized text >= 88, or >= 80 when both pages carry two or more dates (all agreeing).
Dates must match exactly. An earlier version accepted one differing digit to survive OCR errors, and that merged two
handwritten notes on the same form a week apart. Real rescans of typed pages scored 83 to 90 against their originals
in the first live run, below the old single bar of 88; once the dates agree, 80 leaves room for that OCR noise.
Missing a duplicate costs repeated events; a false positive silently drops real ones, so a rescan whose OCR misreads
a date digit is left as a non-duplicate.
"""
import re

from rapidfuzz import fuzz

from .. import config
from ..citations import normalize

_DATE = re.compile(r"\b\d{1,2}\s*/\s*\d{1,2}\s*/\s*\d{2,4}\b")


def dates(text: str) -> list[str]:
    return [re.sub(r"\s", "", d) for d in _DATE.findall(text)]


def same_dates(a: list[str], b: list[str]) -> bool:
    """The same dates in the same order, exactly, allowing one extra date on one side (a copy service's stamp)."""
    if abs(len(a) - len(b)) > 1:
        return False
    return all(x == y for x, y in zip(a, b, strict=False))


def near_duplicate_score(norm: str, text_dates: list[str], other_norm: str, other_dates: list[str]) -> float | None:
    """The similarity score when one page is a near duplicate of the other, else None. Takes what prepare()
    returns for each page, computed once per page, because this runs for every pair."""
    longest = max(len(norm), len(other_norm))
    if not longest or abs(len(norm) - len(other_norm)) > config.NEAR_DUP_MAX_LEN_DIFF * longest:
        return None
    if not same_dates(text_dates, other_dates):
        return None
    score = fuzz.ratio(norm, other_norm)
    # Two or more dates that all agree are strong evidence of the same record, so more OCR noise is tolerated.
    dated = min(len(text_dates), len(other_dates)) >= 2
    if score < (config.NEAR_DUP_DATED_MIN_SCORE if dated else config.NEAR_DUP_MIN_SCORE):
        return None
    return round(score, 1)


def prepare(text: str) -> tuple[str, list[str]]:
    return normalize(text)[0], dates(text)
