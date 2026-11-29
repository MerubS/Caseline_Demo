"""Synthetic case facts: schema, validation, and answer-key derivation (DATA-5, DATA-6).

The YAML case facts are the single source of truth. The renderer turns them into PDFs and this
module turns them into the answer key, so the key is right by construction. Page numbers are
assigned the same way the renderer lays pages out: batch by batch, document by document, so a
document's pages are contiguous and numbering continues across batches (claim-level page n).

Usage:
    python -m firstpass.synthetic.casefacts data/cases/file_a/case_facts.yaml [--write]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from ..models import DocType, EventType, FindingKind, Provenance, WorkStatus

NON_PROVIDER_AUTHORS = {"claimant", "employer", "claims_admin"}
TREATMENT_EVENTS = {EventType.visit, EventType.therapy, EventType.imaging, EventType.procedure, EventType.evaluation}


class Provider(BaseModel):
    id: str
    name: str
    specialty: str
    facility: str
    city: str
    role: str | None = None


class Batch(BaseModel):
    id: str
    label: str
    received: date


class Event(BaseModel):
    id: str
    page: int = Field(ge=1)
    date: date
    type: EventType
    provenance: Provenance = Provenance.direct
    original: str | None = None  # for summarized events: the event being summarized
    provider: str | None = None
    body_part: str | None = None
    diagnosis: str | None = None
    treatment: str | None = None
    work_status: WorkStatus | None = None
    restrictions: str | None = None
    summary: str
    quote: str


class Reference(BaseModel):
    id: str
    page: int = Field(ge=1)
    ref_type: DocType
    ref_date: date | None = None
    ref_provider: str | None = None
    resolves_to: str | None  # document that satisfies the reference, or null if it is missing
    quote: str


class Phrase(BaseModel):
    page: int = Field(ge=1)
    text: str


class Document(BaseModel):
    id: str
    batch: str
    type: DocType
    title: str
    date: date
    author: str
    pages: int = Field(ge=1)
    render: Literal["typed", "scanned", "fax", "handwritten"]
    duplicate_of: str | None = None
    fields: dict = Field(default_factory=dict)
    events: list[Event] = Field(default_factory=list)
    references: list[Reference] = Field(default_factory=list)
    phrases: list[Phrase] = Field(default_factory=list)

    def quotes(self) -> dict[str, int]:
        """Every verbatim string the renderer must place, mapped to its page within the document."""
        out = {e.quote: e.page for e in self.events}
        out.update({r.quote: r.page for r in self.references})
        out.update({p.text: p.page for p in self.phrases})
        return out


class Evidence(BaseModel):
    doc: str
    quote: str


class Gap(BaseModel):
    start: date
    end: date
    days: int


class Issue(BaseModel):
    id: str
    kind: FindingKind
    title: str
    detectable_in: str
    resolved_in: str | None
    resolved_by: str | None = None
    gap: Gap | None = None
    evidence: list[Evidence] = Field(min_length=1)
    action: str


class CaseFacts(BaseModel):
    case: dict
    providers: list[Provider]
    batches: list[Batch]
    documents: list[Document]
    issues: list[Issue]

    # ---------- lookups ----------
    def doc(self, doc_id: str) -> Document:
        return next(d for d in self.documents if d.id == doc_id)

    def batch_order(self) -> dict[str, int]:
        return {b.id: i for i, b in enumerate(self.batches)}

    def page_map(self) -> dict[str, tuple[int, int]]:
        """Document id -> (first_page, last_page), claim-level numbering."""
        order = self.batch_order()
        out, n = {}, 1
        for d in sorted(self.documents, key=lambda d: order[d.batch]):  # stable: keeps listed order in a batch
            out[d.id] = (n, n + d.pages - 1)
            n += d.pages
        return out

    def all_events(self) -> dict[str, tuple[Document, Event]]:
        return {e.id: (d, e) for d in self.documents for e in d.events}


def load(path: str | Path) -> CaseFacts:
    return CaseFacts.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def validate(cf: CaseFacts) -> list[str]:
    """Consistency checks the schema can't express. Returns a list of problems (empty = valid)."""
    errors: list[str] = []
    order = cf.batch_order()
    received = {b.id: b.received for b in cf.batches}
    providers = {p.id for p in cf.providers}
    docs = {d.id: d for d in cf.documents}
    doi = date.fromisoformat(str(cf.case["date_of_injury"]))

    ids: list[str] = [d.id for d in cf.documents] + [i.id for i in cf.issues]
    for d in cf.documents:
        ids += [e.id for e in d.events] + [r.id for r in d.references]
    dupes = {x for x in ids if ids.count(x) > 1}
    if dupes:
        errors.append(f"duplicate ids: {sorted(dupes)}")

    events = cf.all_events()
    for d in cf.documents:
        if d.batch not in order:
            errors.append(f"{d.id}: unknown batch {d.batch}")
            continue
        if d.author not in providers | NON_PROVIDER_AUTHORS:
            errors.append(f"{d.id}: unknown author {d.author}")
        if d.date > received[d.batch]:
            errors.append(f"{d.id}: dated after its batch was received")
        if d.duplicate_of:
            src = docs.get(d.duplicate_of)
            if not src:
                errors.append(f"{d.id}: duplicate_of unknown document {d.duplicate_of}")
            elif order[src.batch] > order[d.batch] or (src.type, src.pages, src.date) != (d.type, d.pages, d.date):
                errors.append(f"{d.id}: duplicate must match an earlier document's type, date and page count")
            if d.events or d.references:
                errors.append(f"{d.id}: a duplicate carries no events or references of its own")
        for q, page in d.quotes().items():
            if page > d.pages:
                errors.append(f"{d.id}: quote on page {page} but document has {d.pages} pages: {q[:40]}")
        for e in d.events:
            if e.provider and e.provider not in providers:
                errors.append(f"{e.id}: unknown provider {e.provider}")
            if e.date > received[d.batch]:
                errors.append(f"{e.id}: event dated after its batch was received")
            if e.provenance == Provenance.summarized:
                orig = events.get(e.original or "")
                if not orig:
                    errors.append(f"{e.id}: summarized event needs an existing `original`")
                elif orig[1].provenance == Provenance.summarized:
                    errors.append(f"{e.id}: original {e.original} is itself a summary")
            elif e.original:
                errors.append(f"{e.id}: only summarized events have an `original`")
        for r in d.references:
            if r.resolves_to and r.resolves_to not in docs:
                errors.append(f"{r.id}: resolves_to unknown document {r.resolves_to}")

    for i in cf.issues:
        for b in filter(None, [i.detectable_in, i.resolved_in]):
            if b not in order:
                errors.append(f"{i.id}: unknown batch {b}")
        for ev in i.evidence:
            d = docs.get(ev.doc)
            if not d:
                errors.append(f"{i.id}: evidence cites unknown document {ev.doc}")
            elif ev.quote not in d.quotes():
                errors.append(f"{i.id}: evidence quote not placed in {ev.doc}: {ev.quote[:50]}")
            elif order[d.batch] > order.get(i.detectable_in, 0):
                errors.append(f"{i.id}: evidence {ev.doc} arrives after detectable_in batch")
        if i.resolved_by and docs.get(i.resolved_by) and docs[i.resolved_by].batch != i.resolved_in:
            errors.append(f"{i.id}: resolved_by document is not in resolved_in batch")
        if i.gap:
            found = largest_treatment_gap(cf, upto_batch=i.detectable_in, since=doi)
            if not found or (found.start, found.end, found.days) != (i.gap.start, i.gap.end, i.gap.days):
                errors.append(f"{i.id}: declared gap {i.gap} does not match computed {found}")
    return errors


def largest_treatment_gap(cf: CaseFacts, upto_batch: str, since: date) -> Gap | None:
    """Largest gap between consecutive treatment dates (direct events only) on or after `since`."""
    order = cf.batch_order()
    dates = sorted({
        e.date for d in cf.documents if order[d.batch] <= order[upto_batch] and not d.duplicate_of
        for e in d.events if e.type in TREATMENT_EVENTS and e.provenance == Provenance.direct and e.date >= since
    })
    gaps = [Gap(start=a, end=b, days=(b - a).days) for a, b in zip(dates, dates[1:], strict=False)]
    return max(gaps, key=lambda g: g.days, default=None)


def answer_key(cf: CaseFacts) -> dict:
    """The expected output for the eval scorer (EVAL-2 to EVAL-6)."""
    pages = cf.page_map()
    order = cf.batch_order()
    docs = {d.id: d for d in cf.documents}

    def page_of(doc_id: str, page_in_doc: int) -> int:
        return pages[doc_id][0] + page_in_doc - 1

    events = cf.all_events()
    timeline, summarized = [], []
    for eid, (d, e) in events.items():
        row = {"event_id": eid, "batch": d.batch, "date": e.date.isoformat(), "type": e.type.value,
               "provenance": e.provenance.value, "provider": e.provider, "work_status": e.work_status.value if e.work_status else None,
               "page": page_of(d.id, e.page), "doc": d.id, "quote": e.quote, "summary": e.summary}
        if e.provenance == Provenance.summarized:
            od, oe = events[e.original]
            summarized.append({**row, "original_event_id": e.original, "original_page": page_of(od.id, oe.page)})
        else:
            timeline.append(row)
    timeline.sort(key=lambda r: (r["date"], r["page"]))

    duplicates = []
    for d in cf.documents:
        if d.duplicate_of:
            for k in range(d.pages):
                duplicates.append({"page": pages[d.id][0] + k, "duplicate_of_page": pages[d.duplicate_of][0] + k})

    references = [{
        "ref_id": r.id, "batch": d.batch, "page": page_of(d.id, r.page), "ref_type": r.ref_type.value,
        "ref_date": r.ref_date.isoformat() if r.ref_date else None, "quote": r.quote,
        "resolves_to": r.resolves_to, "resolved_in": docs[r.resolves_to].batch if r.resolves_to else None,
    } for d in cf.documents for r in d.references]

    findings = []
    for i in cf.issues:
        evidence = [{"doc": ev.doc, "page": page_of(ev.doc, docs[ev.doc].quotes()[ev.quote]), "quote": ev.quote} for ev in i.evidence]
        f = {"issue_id": i.id, "kind": i.kind.value, "title": i.title, "detectable_in": i.detectable_in,
             "resolved_in": i.resolved_in, "evidence": evidence, "action": i.action}
        if i.gap:
            f["gap"] = i.gap.model_dump(mode="json")
        findings.append(f)

    by_batch = {}
    for b in cf.batches:
        open_ = [f["issue_id"] for f in findings
                 if order[f["detectable_in"]] <= order[b.id] and not (f["resolved_in"] and order[f["resolved_in"]] <= order[b.id])]
        by_batch[b.id] = {
            "new": [f["issue_id"] for f in findings if f["detectable_in"] == b.id],
            "resolved": [f["issue_id"] for f in findings if f["resolved_in"] == b.id],
            "open_after": open_,
        }

    return {
        "case_id": cf.case["id"],
        "synthetic": True,
        "pages_total": sum(d.pages for d in cf.documents),
        "batches": [{"id": b.id, "label": b.label, "received": b.received.isoformat(),
                     "first_page": min(pages[d.id][0] for d in cf.documents if d.batch == b.id),
                     "last_page": max(pages[d.id][1] for d in cf.documents if d.batch == b.id)} for b in cf.batches],
        "documents": [{"doc": d.id, "batch": d.batch, "type": d.type.value, "date": d.date.isoformat(),
                       "author": d.author, "first_page": pages[d.id][0], "last_page": pages[d.id][1],
                       "render": d.render, "duplicate_of": d.duplicate_of} for d in cf.documents],
        "duplicate_pages": duplicates,
        "timeline": timeline,
        "summarized_events": summarized,
        "references": references,
        "findings": findings,
        "by_batch": by_batch,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path")
    ap.add_argument("--write", action="store_true", help="write answer_key.json next to the case facts")
    args = ap.parse_args(argv)
    cf = load(args.path)
    errors = validate(cf)
    if errors:
        print("\n".join(f"ERROR {e}" for e in errors), file=sys.stderr)
        return 1
    key = answer_key(cf)
    print(f"{key['case_id']}: valid. {key['pages_total']} pages, {len(cf.documents)} documents, "
          f"{len(key['timeline'])} timeline events, {len(key['summarized_events'])} summarized, "
          f"{len(key['duplicate_pages'])} duplicate pages, {len(key['findings'])} planted findings.")
    if args.write:
        out = Path(args.path).with_name("answer_key.json")
        out.write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
