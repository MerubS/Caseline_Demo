"""Linking summaries to their originals (EXT-5) and matching references to documents (EXT-7). Code, no model."""
from datetime import date

from rapidfuzz import fuzz

from ..models import Provenance
from .types import DocCandidate, DocReferenceOut, ExtractedEventOut, RefMatch

SUMMARY_DAYS = 1
REF_DAYS = 2
PROVIDER_MIN = 80  # rapidfuzz token_set_ratio


def _name_score(a: str | None, names: list[str | None]) -> float | None:
    """Best fuzzy match of `a` against any of `names`; None when there is nothing to compare."""
    names = [n for n in names if n]
    if not a or not names:
        return None
    return max(fuzz.token_set_ratio(a.lower(), n.lower()) for n in names)


def _days(a: date | None, b: date | None) -> int | None:
    return abs((a - b).days) if a and b else None


def link_summaries(events: list[ExtractedEventOut]) -> list[ExtractedEventOut]:
    """For each summarized event, finds the direct event it summarizes: same date (+/-1 day) and the same
    type or provider. Unlinked summaries stay, flagged original_missing (a record the author saw that the
    file does not have)."""
    originals = [e for e in events if e.provenance == Provenance.direct]
    out = []
    for e in events:
        if e.provenance != Provenance.summarized:
            out.append(e)
            continue
        dates = [d for d in (e.summarized_date, e.service_date) if d]
        best, best_key = None, None
        for o in originals:
            diff = min((d for d in (_days(x, o.service_date) for x in dates) if d is not None), default=None)
            if diff is None or diff > SUMMARY_DAYS:
                continue
            same_type = o.event_type == e.event_type
            score = _name_score(e.provider, [o.provider])
            same_provider = score is not None and score >= PROVIDER_MIN
            if not (same_type or same_provider):
                continue
            key = (-(same_type + same_provider), diff, o.page)
            if best_key is None or key < best_key:
                best, best_key = o, key
        out.append(e.model_copy(update={"original_event_id": best.id if best else None, "original_missing": best is None}))
    return out


def match_references(refs: list[DocReferenceOut], documents: list[DocCandidate]) -> dict[str, RefMatch]:
    """Matches each reference to a document of the same type dated within +/-2 days and, when the reference
    names a provider, written by a similar provider or facility. Returns ref id -> match; unmatched
    references are absent (missing-record candidates). Batches do not matter: run it across the whole claim."""
    out: dict[str, RefMatch] = {}
    for r in refs:
        best, best_key = None, None
        for d in documents:
            if d.doc_type != r.ref_type or d.first_page <= r.page <= d.last_page:
                continue  # wrong type, or the document that contains the reference
            diff = _days(r.ref_date, d.doc_date)
            if diff is None or diff > REF_DAYS:
                continue
            score = None
            if r.ref_provider:
                score = _name_score(r.ref_provider, [d.author, d.author_facility, *d.extra_names])
                if score is None or score < PROVIDER_MIN:
                    continue
            key = (diff, -(score or 0), d.first_page)
            if best_key is None or key < best_key:
                best, best_key = RefMatch(r.id, d.id, d.first_page, diff, score), key
        if best:
            out[r.id] = best
    return out
