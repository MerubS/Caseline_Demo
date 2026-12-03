"""Ingest one batch PDF (ING-1 to ING-8, EXT-1 to EXT-10, RET-1).

Stages: validate, text (text layer or OCR), duplicates, classify and group, extract and verify, link and match
across the claim, chunk and embed, finish. Model calls run in thread pools; every database write happens on
the calling thread in short transactions, so progress is visible while the batch runs. One bad page or one
bad document never fails the batch: it is counted, stored with a reason, and skipped by later stages.

Logs carry batch ids, page numbers, stage timings and error types. Never page text (SEC-5).
"""
from __future__ import annotations

import io
import logging
import math
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field

from pypdf import PdfReader

from .. import bedrock, config, db, ocr
from ..db.repo import audit, batches, chunks, cleanup, documents, events, pages, refs
from ..extract.classify import PROMPT as CLASSIFY_PROMPT
from ..extract.classify import classify_page
from ..extract.events import PROMPT as EXTRACT_PROMPT
from ..extract.events import extract_document
from ..extract.group import group_pages
from ..extract.link import link_summaries, match_references
from ..extract.types import DocCandidate, DocGroup, DocReferenceOut, ExtractedEventOut, PageClass
from ..extract.verify import verify_extraction
from ..llm.embed import BATCH as EMBED_BATCH
from ..llm.embed import embed_with_usage
from ..models import DocType
from . import dedupe
from .chunking import chunk_text

log = logging.getLogger(__name__)

_DEFAULT = object()


class IngestError(Exception):
    """The batch cannot be ingested (not a PDF, too many pages, page numbers taken). Safe to show the user."""


@dataclass
class _Page:
    n: int
    text: str
    source: str
    duplicate_of_n: int | None = None
    document_id: str | None = None

    @property
    def usable(self) -> bool:
        return self.source != "failed" and bool(self.text.strip())


@dataclass
class _Usage:
    """Tokens and cost by model id."""
    models: dict[str, dict] = field(default_factory=lambda: defaultdict(lambda: {"calls": 0, "input_tokens": 0,
                                                                                    "output_tokens": 0, "cost_usd": 0.0}))

    lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, model_id: str, calls: int, tokens_in: int, tokens_out: int, cost: float) -> None:
        with self.lock:
            self._add(model_id, calls, tokens_in, tokens_out, cost)

    def _add(self, model_id: str, calls: int, tokens_in: int, tokens_out: int, cost: float) -> None:
        m = self.models[model_id]
        m["calls"] += calls
        m["input_tokens"] += tokens_in
        m["output_tokens"] += tokens_out
        m["cost_usd"] = round(m["cost_usd"] + cost, 6)

    def to_json(self) -> dict:
        return {k: dict(v) for k, v in self.models.items()}


def ingest_batch(claim_id: str, batch_id: str, pdf_bytes: bytes, *, force: bool = False, ocr_provider=_DEFAULT) -> dict:
    """Ingests one batch and returns its stats. A batch already `done` is returned as is unless force=True (ING-8);
    any other earlier attempt is cleaned up and rerun."""
    with db.tx() as c:
        row = batches.get_batch_row(c, batch_id)
        if not row or row["claim_id"] != claim_id:
            raise IngestError(f"batch {batch_id} does not belong to claim {claim_id}")
        if row["status"] == "done" and not force:
            return row["stats"] or {}
    with db.tx() as c:
        restore = cleanup.delete_batch_derived(c, batch_id)
        audit.log(c, claim_id, "ingest", "ingest.start", "batch", batch_id, {"force": force, "bytes": len(pdf_bytes)})
    provider = ocr.get_provider() if ocr_provider is _DEFAULT else ocr_provider
    run = _Run(claim_id, batch_id, row["first_page"])
    try:
        return run.go(pdf_bytes, provider, restore)
    except Exception as e:
        reason = str(e) if isinstance(e, IngestError) else type(e).__name__
        with db.tx() as c:
            batches.set_batch_status(c, batch_id, "failed")
            batches.set_stage(c, batch_id, None)
            batches.set_stats(c, batch_id, {**run.stats, "error": reason})
            audit.log(c, claim_id, "ingest", "ingest.failed", "batch", batch_id, {"error": reason})
        log.error("batch %s failed in stage %s: %s", batch_id, run.current, reason)
        raise


class _Run:
    def __init__(self, claim_id: str, batch_id: str, planned_first: int | None):
        self.claim_id, self.batch_id, self.planned_first = claim_id, batch_id, planned_first
        self.usage = _Usage()
        self.stats: dict = {"seconds": {}}
        self.current = "validate"
        self.pages: list[_Page] = []
        self.first = 0

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        self.current = name
        with db.tx() as c:
            batches.set_stage(c, self.batch_id, name)
        t0 = time.perf_counter()
        yield
        secs = round(time.perf_counter() - t0, 2)
        self.stats["seconds"][name] = secs
        log.info("batch %s: %s took %.2fs", self.batch_id, name, secs)

    def go(self, pdf_bytes: bytes, provider, restore: list[tuple[str, str]]) -> dict:
        with self.stage("validate"):
            n = self._validate(pdf_bytes)
        with self.stage("text"):
            self._text(pdf_bytes, provider, n, restore)
        with self.stage("duplicates"):
            self._duplicates()
        with self.stage("classify"):
            groups = self._classify_and_group()
        with self.stage("extract"):
            self._extract(groups)
        with self.stage("link"):
            self.stats["claim"] = relink_claim(self.claim_id)
            self._batch_ref_stats()
        with self.stage("embed"):
            self._chunks()
        return self._finish()

    # 1 ---------------------------------------------------------------------------------------------
    def _validate(self, pdf_bytes: bytes) -> int:
        if not pdf_bytes[:1024].lstrip().startswith(b"%PDF-"):
            raise IngestError("the file is not a PDF")
        try:
            n = len(PdfReader(io.BytesIO(pdf_bytes)).pages)
        except Exception as e:
            raise IngestError("the PDF could not be read") from e
        if n == 0:
            raise IngestError("the PDF has no pages")
        if n > config.MAX_PDF_PAGES:
            raise IngestError(f"the PDF has {n} pages; the limit is {config.MAX_PDF_PAGES}")
        with db.tx() as c:
            first = self.planned_first or batches.next_page_number(c, self.claim_id)
            taken = c.execute("SELECT min(n) AS n FROM pages WHERE claim_id = %s AND batch_id <> %s AND n BETWEEN %s AND %s",
                              (self.claim_id, self.batch_id, first, first + n - 1)).fetchone()["n"]
            if taken:
                raise IngestError(f"claim pages {first}-{first + n - 1} overlap another batch (page {taken})")
            batches.set_page_range(c, self.batch_id, first, first + n - 1)
            batches.set_batch_status(c, self.batch_id, "processing")
        self.first = first
        return n

    # 2 ---------------------------------------------------------------------------------------------
    def _text(self, pdf_bytes: bytes, provider, n: int, restore: list[tuple[str, str]]) -> None:
        def store(p: ocr.PageText) -> None:
            with db.tx() as c:
                pages.insert_pages(c, self.batch_id, [p], self.first)
                failed = p.source == "failed"
                batches.bump_progress(c, self.batch_id, done=0 if failed else 1, failed=1 if failed else 0)
            self.pages.append(_Page(self.first + p.index, p.text, p.source))
            if failed:
                log.warning("batch %s: page %d failed: %s", self.batch_id, self.first + p.index, p.failed_reason)

        result = ocr.extract_pages(pdf_bytes, provider, on_page=store)
        if restore:
            with db.tx() as c, c.cursor() as cur:
                cur.executemany("UPDATE pages SET duplicate_of = %s WHERE id = %s AND EXISTS (SELECT 1 FROM pages WHERE id = %s)",
                                [(orig, pid, orig) for pid, orig in restore])
        src = Counter(p.source for p in result)
        self.stats["pages"] = {"total": n, "text_layer": src["text_layer"], "ocr": src["ocr"], "failed": src["failed"]}
        self.stats["failed_pages"] = [{"page": self.first + p.index, "reason": p.failed_reason} for p in result if p.source == "failed"]
        if isinstance(provider, ocr.CachedOcr):
            self.stats["ocr"] = {"provider_calls": provider.misses, "cache_hits": provider.hits}

    # 3 ---------------------------------------------------------------------------------------------
    def _duplicates(self) -> None:
        """Exact (same normalized-text hash) or near duplicates of any earlier page of the claim (ING-6).

        Near: see dedupe.py (similar text and the same dates in the same order), which catches a rescanned (OCR)
        copy of a typed page without merging two reports on the same form.
        shortcut: brute force over earlier pages, O(n^2); fine for a few hundred pages. For 1,000+ page files,
        use MinHash signatures with LSH buckets to find candidate pairs, then score only those.
        """
        with db.tx() as c:
            rows = c.execute(
                """SELECT n, text, text_hash, duplicate_of IS NOT NULL AS dup FROM pages
                   WHERE claim_id = %s AND n < %s AND batch_id <> %s AND text_source <> 'failed' ORDER BY n""",
                (self.claim_id, self.first, self.batch_id)).fetchall()
        earlier = [(r["n"], *dedupe.prepare(r["text"]), r["text_hash"])
                   for r in rows if not r["dup"] and r["text"].strip()]
        found = []
        for p in sorted(self.pages, key=lambda p: p.n):
            if not p.usable:
                continue
            norm, ds = dedupe.prepare(p.text)
            h = pages.text_hash(p.text)
            match = next(((n, "exact", 100.0) for n, *_, eh in earlier if eh and eh == h), None)
            if match is None:
                best = None
                for n, other_norm, other_dates, _ in earlier:
                    score = dedupe.near_duplicate_score(norm, ds, other_norm, other_dates)
                    if score is not None and (best is None or score > best[2]):
                        best = (n, "near", score)
                match = best
            if match:
                p.duplicate_of_n = match[0]
                found.append({"page": p.n, "duplicate_of": match[0], "match": match[1], "score": match[2]})
            else:
                earlier.append((p.n, norm, ds, h))
        if found:
            with db.tx() as c:
                for d in found:
                    pages.mark_duplicate(c, f"{self.claim_id}:p{d['page']}", f"{self.claim_id}:p{d['duplicate_of']}")
        self.stats["duplicates"] = found

    # 4 ---------------------------------------------------------------------------------------------
    def _runs(self) -> list[tuple[str, list[_Page]]]:
        """Consecutive usable pages, split into runs of originals ("doc") and of duplicates ("dup"). Failed pages break runs."""
        out: list[tuple[str, list[_Page]]] = []
        prev_n = None
        for p in sorted(self.pages, key=lambda p: p.n):
            if not p.usable:
                prev_n = None
                continue
            kind = "dup" if p.duplicate_of_n else "doc"
            if out and out[-1][0] == kind and prev_n == p.n - 1:
                out[-1][1].append(p)
            else:
                out.append((kind, [p]))
            prev_n = p.n
        return out

    def _classify_one(self, text: str, prev: PageClass | None) -> PageClass:
        try:
            c = classify_page(text, prev)
        except Exception as e:  # one page never fails the batch
            log.warning("batch %s: classification failed: %s", self.batch_id, type(e).__name__)
            with self.usage.lock:
                self.stats["classify_failures"] = self.stats.get("classify_failures", 0) + 1
            return PageClass(doc_type=DocType.other, continues_previous=False, confidence=0.0)
        self.usage.add(c.model_id, 1, c.input_tokens, c.output_tokens, c.cost_usd)
        return c

    def _classify_and_group(self) -> list[tuple[DocGroup, list[_Page]]]:
        runs = self._runs()
        originals = [p for kind, ps in runs if kind == "doc" for p in ps]
        # Each worker classifies a contiguous segment in order, passing the previous page's class along. The
        # first page of a segment that continues a run is classified again afterwards with its real predecessor.
        size = max(4, math.ceil(len(originals) / max(1, config.CLASSIFY_WORKERS)))
        segments: list[list[_Page]] = []
        for kind, ps in runs:
            if kind == "doc":
                segments += [ps[i:i + size] for i in range(0, len(ps), size)]
        classes: dict[int, PageClass] = {}

        def work(seg: list[_Page]) -> list[tuple[int, PageClass]]:
            out, prev = [], None
            for p in seg:
                prev = self._classify_one(p.text, prev)
                out.append((p.n, prev))
            return out

        with ThreadPoolExecutor(max_workers=config.CLASSIFY_WORKERS) as pool:
            for res in pool.map(work, segments):
                classes.update(res)
        run_starts = {ps[0].n for kind, ps in runs if kind == "doc"}
        for seg in segments:
            if seg[0].n not in run_starts:
                classes[seg[0].n] = self._classify_one(seg[0].text, classes[seg[0].n - 1])

        groups: list[tuple[DocGroup, list[_Page]]] = []
        with db.tx() as c:
            for kind, ps in runs:
                if kind != "doc":
                    continue
                for g in group_pages([classes[p.n] for p in ps]):
                    members = [ps[i] for i in g.pages]
                    doc_id = documents.insert_document(
                        c, claim_id=self.claim_id, batch_id=self.batch_id, doc_type=g.doc_type.value, author=g.author,
                        author_facility=g.author_facility, doc_date=g.doc_date, first_page=members[0].n, last_page=members[-1].n)
                    documents.assign_pages_to_document(c, doc_id)
                    for p in members:
                        p.document_id = doc_id
                    groups.append((g, members))
            dup_docs = self._duplicate_documents(c, [ps for kind, ps in runs if kind == "dup"])
        types = Counter(g.doc_type.value for g, _ in groups)
        self.stats["documents"] = {"total": len(groups) + dup_docs, "duplicates": dup_docs, "by_type": dict(types)}
        return groups

    def _duplicate_documents(self, c, dup_runs: list[list[_Page]]) -> int:
        """Each run of duplicate pages whose originals are consecutive pages of one document becomes a document
        pointing at that original document."""
        count = 0
        for ps in dup_runs:
            originals = {r["n"]: r for r in c.execute(
                """SELECT p.n, p.document_id, d.doc_type, d.doc_date, d.author, d.author_facility
                   FROM pages p LEFT JOIN documents d ON d.id = p.document_id
                   WHERE p.claim_id = %s AND p.n = ANY(%s)""", (self.claim_id, [p.duplicate_of_n for p in ps])).fetchall()}
            current: list[_Page] = []
            for p in ps + [None]:  # type: ignore[list-item]
                if current and (p is None or originals.get(p.duplicate_of_n, {}).get("document_id")
                                != originals.get(current[-1].duplicate_of_n, {}).get("document_id")
                                or p.duplicate_of_n != current[-1].duplicate_of_n + 1):
                    o = originals.get(current[0].duplicate_of_n) or {}
                    doc_id = documents.insert_document(
                        c, claim_id=self.claim_id, batch_id=self.batch_id, doc_type=o.get("doc_type") or "other",
                        author=o.get("author"), author_facility=o.get("author_facility"), doc_date=o.get("doc_date"),
                        first_page=current[0].n, last_page=current[-1].n, duplicate_of_document_id=o.get("document_id"))
                    documents.assign_pages_to_document(c, doc_id)
                    count += 1
                    current = []
                if p is not None:
                    current.append(p)
        return count

    # 5 ---------------------------------------------------------------------------------------------
    def _extract(self, groups: list[tuple[DocGroup, list[_Page]]]) -> None:
        def work(item: tuple[DocGroup, list[_Page]]):
            g, members = item
            page_list = [(p.n, p.text) for p in members]
            try:
                return item, verify_extraction(extract_document(page_list, g), dict(page_list)), None
            except Exception as e:  # one document never fails the batch
                return item, None, type(e).__name__

        ev_stats: Counter = Counter()
        ref_stats: Counter = Counter()
        failures = []
        with ThreadPoolExecutor(max_workers=config.EXTRACT_WORKERS) as pool:
            for (_g, members), ext, error in pool.map(work, groups):
                doc_pages = [p.n for p in members]
                if error:
                    failures.append({"pages": doc_pages, "error": error})
                    log.warning("batch %s: extraction failed for pages %s: %s", self.batch_id, doc_pages, error)
                    continue
                self.usage.add(ext.model_id, ext.calls, ext.input_tokens, ext.output_tokens, ext.cost_usd)
                doc_id = members[0].document_id
                ev_rows = [_event_row(e, doc_id, doc_pages) for e in ext.events]
                ref_rows = [_ref_row(r, doc_pages) for r in ext.references]
                with db.tx() as c:
                    events.insert_events(c, self.claim_id, ev_rows)
                    refs.insert_refs(c, self.claim_id, ref_rows)
                for e in ext.events:
                    ev_stats["total"] += 1
                    ev_stats["verified" if e.verified else "unverified"] += 1
                    ev_stats[f"provenance:{e.provenance.value}"] += 1
                    ev_stats["page_corrected"] += e.page_corrected
                for r in ext.references:
                    ref_stats["total"] += 1
                    ref_stats["verified" if r.verified else "unverified"] += 1
        self.stats["events"] = {
            "total": ev_stats["total"], "verified": ev_stats["verified"], "unverified": ev_stats["unverified"],
            "page_corrected": ev_stats["page_corrected"],
            "by_provenance": {k.split(":", 1)[1]: v for k, v in ev_stats.items() if k.startswith("provenance:")}}
        self.stats["references"] = {"total": ref_stats["total"], "verified": ref_stats["verified"],
                                    "unverified": ref_stats["unverified"]}
        self.stats["extract_failures"] = failures

    def _batch_ref_stats(self) -> None:
        with db.tx() as c:
            r = c.execute(
                """SELECT count(*) FILTER (WHERE r.matched_document_id IS NOT NULL) AS matched,
                          count(*) FILTER (WHERE r.matched_document_id IS NULL) AS unmatched
                   FROM doc_refs r JOIN pages p ON p.id = r.page_id WHERE p.batch_id = %s""", (self.batch_id,)).fetchone()
        self.stats["references"].update(matched=r["matched"], unmatched=r["unmatched"])

    # 7 ---------------------------------------------------------------------------------------------
    def _chunks(self) -> None:
        with db.tx() as c:
            types = {r["n"]: r["doc_type"] for r in c.execute(
                """SELECT p.n, d.doc_type FROM pages p LEFT JOIN documents d ON d.id = p.document_id
                   WHERE p.batch_id = %s""", (self.batch_id,)).fetchall()}
        items = [{"page": p.n, "doc_type": types.get(p.n), "text": t}
                 for p in sorted(self.pages, key=lambda p: p.n) if p.usable and not p.duplicate_of_n
                 for t in chunk_text(p.text, config.CHUNK_SIZE, config.CHUNK_OVERLAP)]

        def work(group: list[dict]) -> tuple[list[dict], int, str | None]:
            try:
                vecs, tokens = embed_with_usage([i["text"] for i in group])
                return [{**i, "embedding": v} for i, v in zip(group, vecs, strict=True)], tokens, None
            except Exception as e:  # stored without vectors: still found by full-text search
                return [{**i, "embedding": None} for i in group], 0, type(e).__name__

        rows, failed, tokens = [], Counter(), 0
        groups = [items[i:i + EMBED_BATCH] for i in range(0, len(items), EMBED_BATCH)]
        with ThreadPoolExecutor(max_workers=config.EMBED_WORKERS) as pool:
            for group_rows, t, err in pool.map(work, groups):
                rows += group_rows
                tokens += t
                if err:
                    failed[err] += len(group_rows)
        if rows:
            with db.tx() as c:
                chunks.insert_chunks(c, self.claim_id, rows)
        embedded = len(rows) - sum(failed.values())
        if embedded:
            cost = bedrock.usage_cost(bedrock.Usage(config.EMBED_MODEL_ID, tokens, 0))
            self.usage.add(config.EMBED_MODEL_ID, embedded, tokens, 0, cost)
        self.stats["chunks"] = {"total": len(rows), "embedded": embedded, "embed_failed": dict(failed)}

    # 8 ---------------------------------------------------------------------------------------------
    def _finish(self) -> dict:
        self.stats["models"] = self.usage.to_json()
        self.stats["tokens"] = sum(m["input_tokens"] + m["output_tokens"] for m in self.stats["models"].values())
        self.stats["cost_usd"] = round(sum(m["cost_usd"] for m in self.stats["models"].values()), 6)
        self.stats["prompt_versions"] = [CLASSIFY_PROMPT, EXTRACT_PROMPT]
        self.stats["first_page"], self.stats["last_page"] = self.first, self.first + self.stats["pages"]["total"] - 1
        all_failed = self.stats["pages"]["failed"] == self.stats["pages"]["total"]
        status = "failed" if all_failed else "done"
        with db.tx() as c:
            batches.set_stats(c, self.batch_id, self.stats)
            batches.set_batch_status(c, self.batch_id, status)
            batches.set_stage(c, self.batch_id, None)
            audit.log(c, self.claim_id, "ingest", f"ingest.{status}", "batch", self.batch_id,
                      {"pages": self.stats["pages"], "seconds": self.stats["seconds"], "cost_usd": self.stats["cost_usd"]})
        return self.stats


def _clamp_page(page: int, reason: str | None, doc_pages: list[int]) -> tuple[int, str | None]:
    """Unverified items can name a page outside the document; store them on its first page and say so."""
    if page in doc_pages:
        return page, reason
    return doc_pages[0], f"{reason or 'not verified'} (model gave p. {page})"


def _event_row(e: ExtractedEventOut, doc_id: str | None, doc_pages: list[int]) -> dict:
    page, reason = _clamp_page(e.page, e.verify_reason, doc_pages)
    return {"page": page, "document_id": doc_id, "service_date": e.service_date, "provider": e.provider,
            "event_type": e.event_type.value, "body_part": e.body_part, "dx": e.diagnosis, "treatment": e.treatment,
            "work_status": e.work_status.value if e.work_status else None, "restrictions": e.restrictions,
            "summary": e.summary, "provenance": e.provenance.value, "quote": e.quote, "span_start": e.span_start,
            "span_end": e.span_end, "verified": e.verified, "verify_reason": reason, "summarized_date": e.summarized_date}


def _ref_row(r: DocReferenceOut, doc_pages: list[int]) -> dict:
    page, reason = _clamp_page(r.page, r.verify_reason, doc_pages)
    return {"page": page, "ref_type": r.ref_type.value, "ref_date": r.ref_date, "ref_provider": r.ref_provider,
            "quote": r.quote, "span_start": r.span_start, "span_end": r.span_end, "verified": r.verified,
            "verify_reason": reason}


# 6 ---------------------------------------------------------------------------------------------

def relink_claim(claim_id: str) -> dict:
    """Links summaries to originals and matches references to documents across the whole claim (EXT-5, EXT-7),
    so a later batch can link to and resolve earlier ones. Safe to run any time; it recomputes everything."""
    with db.tx() as c:
        # Duplicate documents point at the current document of their first page's original.
        c.execute(
            """UPDATE documents d SET duplicate_of_document_id = o.document_id
               FROM pages p JOIN pages o ON o.id = p.duplicate_of
               WHERE d.claim_id = %s AND p.claim_id = d.claim_id AND p.n = d.first_page
                 AND d.duplicate_of_document_id IS DISTINCT FROM o.document_id""", (claim_id,))
        ev_rows = c.execute(
            """SELECT e.id, p.n AS page, e.quote, e.summary, e.service_date, e.summarized_date, e.event_type, e.provenance,
                      e.provider, e.original_event_id
               FROM events e JOIN pages p ON p.id = e.page_id
               WHERE e.claim_id = %s AND p.duplicate_of IS NULL""", (claim_id,)).fetchall()
        evs = [ExtractedEventOut(id=r["id"], page=r["page"], quote=r["quote"], summary=r["summary"], service_date=r["service_date"],
                                 summarized_date=r["summarized_date"], event_type=r["event_type"], provenance=r["provenance"],
                                 provider=r["provider"]) for r in ev_rows]
        current = {r["id"]: r["original_event_id"] for r in ev_rows}
        linked = [e for e in link_summaries(evs) if e.provenance.value == "summarized"]
        changes = [(e.original_event_id, e.id) for e in linked if current[e.id] != e.original_event_id]
        if changes:
            with c.cursor() as cur:
                cur.executemany("UPDATE events SET original_event_id = %s WHERE id = %s", changes)

        ref_rows = c.execute(
            """SELECT r.id, p.n AS page, r.ref_type, r.ref_date, r.ref_provider, r.quote, r.matched_document_id
               FROM doc_refs r JOIN pages p ON p.id = r.page_id WHERE r.claim_id = %s""", (claim_id,)).fetchall()
        docs = [DocCandidate(id=r["id"], doc_type=r["doc_type"], doc_date=r["doc_date"], first_page=r["first_page"],
                             last_page=r["last_page"], author=r["author"], author_facility=r["author_facility"], batch_id=r["batch_id"])
                for r in c.execute("SELECT * FROM documents WHERE claim_id = %s AND duplicate_of_document_id IS NULL",
                                   (claim_id,)).fetchall()]
        refs_out = [DocReferenceOut(id=r["id"], page=r["page"], ref_type=r["ref_type"], ref_date=r["ref_date"],
                                    ref_provider=r["ref_provider"], quote=r["quote"]) for r in ref_rows]
        matches = match_references(refs_out, docs)
        for r in ref_rows:
            m = matches.get(r["id"])
            target = m.document_id if m else None
            if target != r["matched_document_id"]:
                refs.set_ref_match(c, r["id"], target)
    return {"summaries_linked": sum(1 for e in linked if e.original_event_id),
            "summaries_without_original": sum(1 for e in linked if e.original_missing),
            "references_matched": len(matches), "references_unmatched": len(ref_rows) - len(matches)}
