"""Repositories against real Postgres + pgvector (skipped without TEST_DATABASE_URL)."""
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from conftest import open_conn
from ts_types import interfaces

from firstpass import config, db
from firstpass.db.repo import (
    audit,
    batches,
    changes,
    chunks,
    claims,
    documents,
    evals,
    events,
    findings,
    pages,
    refs,
    reviews,
    runs,
)
from firstpass.ocr import OcrLine, PageText


def make_claim(conn, cid: str | None = None) -> tuple[str, str, str]:
    """A claim with batch 1 (pages 1-3) and batch 2 (pages 4-6), no pages stored yet."""
    cid = claims.create_claim(conn, id=cid or f"clm_{uuid.uuid4().hex[:8]}", title="Ortega v. Harbor Crest Distribution",
                              claimant="Daniel R. Ortega", claim_number="GMC-26-004817", adj_number="ADJ99000417",
                              injury_date=date(2026, 2, 9), body_parts=["lumbar spine"])
    b1 = batches.create_batch(conn, claim_id=cid, label="Initial file", received=date(2026, 6, 24), first_page=1, last_page=3)
    b2 = batches.create_batch(conn, claim_id=cid, label="Subpoenaed records", received=date(2026, 8, 4), first_page=4, last_page=6)
    return cid, b1, b2


def page(text: str, source: str = "text_layer", index: int = 0) -> PageText:
    if source == "ocr":
        return PageText(index, text, "ocr", 0.9, [OcrLine(text, 0.9, (0.1, 0.1, 0.5, 0.02))])
    return PageText(index, text, source, None, [])


TEXTS = ["Work status: temporarily totally disabled (TTD) until next visit.",
         "MRI of the lumbar spine dated 03/14/2026 from Cedar Point Imaging reviewed.",
         "Visit 9. Pain 5/10. Patient reports he returned to modified duty at work this week.",
         "Records reviewed: Employee's Claim Form; PR-2 reports.",
         "WORK STATUS:   temporarily totally disabled (TTD)\nuntil next visit",  # rescan of page 1
         "Panel QME review of records."]


def with_pages(conn, cid, b1, b2):
    pages.insert_pages(conn, b1, [page(t, index=i) for i, t in enumerate(TEXTS[:3])], 1)
    pages.insert_pages(conn, b2, [page(TEXTS[3], index=0), page(TEXTS[4], "ocr", 1), page(TEXTS[5], index=2)], 4)


def vec(axis: int, other: int | None = None) -> list[float]:
    """A 1024-dim unit-ish vector along one axis (optionally mixed with a second)."""
    v = [0.0] * 1024
    v[axis] = 1.0
    if other is not None:
        v[other] = 0.3
    return v


# 1 -------------------------------------------------------------------------------------------

def test_claim_round_trips_with_camel_case_keys(conn):
    cid, b1, b2 = make_claim(conn)
    c = claims.get_claim(conn, cid)
    j = c.to_json()
    ts = interfaces()
    assert set(j) == ts["Claim"][0]
    assert set(j["batches"][0]) == ts["Batch"][0]
    assert [b["id"] for b in j["batches"]] == [b1, b2]
    assert j["pagesTotal"] == 6 and j["injuryDate"] == "2026-02-09" and j["bodyParts"] == ["lumbar spine"]
    json.dumps(j)
    assert cid in {x.id for x in claims.list_claims(conn)}
    assert claims.get_claim(conn, "nope") is None


# 2 -------------------------------------------------------------------------------------------

def test_batch_idempotency_key_returns_the_same_batch(conn):
    cid, _, _ = make_claim(conn)
    a = batches.create_batch(conn, claim_id=cid, label="Upload", idempotency_key=f"k-{cid}")
    b = batches.create_batch(conn, claim_id=cid, label="Upload again", idempotency_key=f"k-{cid}")
    assert a == b
    assert batches.get_batch(conn, a).label == "Upload"


def test_bump_progress_is_atomic_under_20_threads(db_url):
    with open_conn(db_url) as c:
        cid, b1, _ = make_claim(c)
        batches.set_batch_status(c, b1, "processing", pages_total=40)
        c.commit()

    def bump(_):
        with open_conn(db_url) as c:
            batches.bump_progress(c, b1, done=1, failed=1 if _ % 5 == 0 else 0)
            c.commit()

    with ThreadPoolExecutor(20) as pool:
        list(pool.map(bump, range(20)))
    with open_conn(db_url) as c:
        b = batches.get_batch(c, b1)
    assert (b.pages_done, b.pages_failed) == (20, 4)


def test_next_page_number_follows_batches_and_pages(conn):
    cid, b1, _ = make_claim(conn)
    assert batches.next_page_number(conn, cid) == 7  # after the planned range of batch 2
    with_pages(conn, cid, b1, _)
    assert batches.next_page_number(conn, cid) == 7


# 3 -------------------------------------------------------------------------------------------

def test_pages_store_ocr_fields_and_duplicates_map_to_the_earlier_page(conn):
    cid, b1, b2 = make_claim(conn)
    with_pages(conn, cid, b1, b2)
    p5 = pages.get_page(conn, cid, 5)
    assert p5.scanned and p5.page_in_batch == 2 and p5.batch_id == b2
    rows = {r["n"]: r for r in pages.pages_for_batch(conn, b2)}
    assert rows[5]["text_source"] == "ocr" and rows[5]["ocr_conf"] == pytest.approx(0.9)
    assert rows[5]["text_hash"] == pages.text_hash(TEXTS[0])  # same normalized text as page 1
    dup = pages.find_duplicate(conn, cid, rows[5]["text_hash"], before_n=5)
    assert dup["n"] == 1
    pages.mark_duplicate(conn, rows[5]["id"], dup["id"])
    assert pages.find_duplicate(conn, cid, rows[5]["text_hash"], before_n=10)["n"] == 1  # never a duplicate itself
    assert pages.find_duplicate(conn, cid, None, before_n=10) is None
    # Re-inserting the same batch is a no-op (ING-8).
    pages.insert_pages(conn, b2, [page("changed", index=i) for i in range(3)], 4)
    assert pages.get_page(conn, cid, 4).text == TEXTS[3]


def test_failed_pages_show_on_the_batch(conn):
    cid, b1, _ = make_claim(conn)
    pages.insert_pages(conn, b1, [page(TEXTS[0]), PageText(1, "", "failed", None, [], "textract error: Throttling")], 1)
    b = batches.get_batch(conn, b1)
    assert [(f.page, f.reason) for f in b.failed_pages] == [(2, "textract error: Throttling")]
    assert pages.get_page(conn, cid, 2).text == ""


# 4 -------------------------------------------------------------------------------------------

def timeline_fixture(conn):
    cid, b1, b2 = make_claim(conn)
    with_pages(conn, cid, b1, b2)
    d1 = documents.insert_document(conn, claim_id=cid, batch_id=b1, doc_type="pr2", author="westgate",
                                   doc_date=date(2026, 4, 2), first_page=1, last_page=2)
    d2 = documents.insert_document(conn, claim_id=cid, batch_id=b1, doc_type="pt_note", author="larkspur",
                                   doc_date=date(2026, 4, 7), first_page=3, last_page=3)
    d3 = documents.insert_document(conn, claim_id=cid, batch_id=b2, doc_type="pr2", author="westgate",
                                   doc_date=date(2026, 4, 2), first_page=5, last_page=5)
    d4 = documents.insert_document(conn, claim_id=cid, batch_id=b2, doc_type="qme_report", author="whitfield",
                                   doc_date=date(2026, 7, 20), first_page=6, last_page=6)
    for d in (d1, d2, d3, d4):
        documents.assign_pages_to_document(conn, d)
    pages.mark_duplicate(conn, f"{cid}:p5", f"{cid}:p1")
    ids = events.insert_events(conn, cid, [
        {"page": 6, "service_date": date(2026, 4, 2), "event_type": "visit", "summary": "QME summary of 04/02 PR-2",
         "provenance": "summarized", "original_event_id": "evt_orig_" + cid, "quote": "04/02/2026 PR-2: TTD."},
        {"id": "evt_orig_" + cid, "page": 1, "service_date": date(2026, 4, 2), "event_type": "work_status",
         "provider": "Priya Raman, MD", "work_status": "ttd", "summary": "TTD", "quote": TEXTS[0], "verified": True},
        {"page": 3, "service_date": date(2026, 4, 7), "event_type": "work_status", "provider": "Jordan Ellis, DPT",
         "work_status": "modified_duty", "summary": "Patient says modified duty", "provenance": "reported", "quote": TEXTS[2]},
        {"page": 3, "service_date": date(2026, 3, 1), "event_type": "therapy", "provider": "Jordan Ellis, DPT",
         "summary": "Earlier therapy", "quote": "Visit 9."},
        {"page": 5, "service_date": date(2026, 4, 2), "event_type": "work_status", "provider": "Priya Raman, MD",
         "summary": "Rescanned copy", "quote": TEXTS[4]},
    ])
    return cid, ids, (d1, d2, d3, d4)


def test_timeline_skips_duplicates_and_summaries_and_orders_by_date(conn):
    cid, ids, _ = timeline_fixture(conn)
    summary, orig, reported, earlier, dup = ids
    t = events.timeline(conn, cid)
    assert [e.id for e in t] == [earlier, orig, reported]
    assert t[2].provenance == "reported" and t[1].page == 1
    nested = events.timeline(conn, cid, include_summarized=True)
    assert [e.id for e in nested] == [earlier, orig, summary, reported]
    assert nested[2].original_event_id == orig
    assert [e.id for e in events.timeline(conn, cid, provider="Jordan Ellis, DPT")] == [earlier, reported]
    assert [e.id for e in events.timeline(conn, cid, doc_type="pr2")] == [orig]
    assert [e.id for e in events.timeline(conn, cid, event_type="therapy")] == [earlier]
    assert {e.id for e in events.events_by_ids(conn, [dup, summary])} == {dup, summary}


def test_documents_list_names_the_original_of_a_duplicate(conn):
    cid, _, (d1, d2, d3, d4) = timeline_fixture(conn)
    docs = {d.id: d for d in documents.list_documents(conn, cid)}
    assert [d.id for d in documents.list_documents(conn, cid)] == [d1, d2, d3, d4]
    assert docs[d3].duplicate_of == d1 and docs[d1].duplicate_of is None
    assert pages.get_page(conn, cid, 3).document_id == d2


# 5 -------------------------------------------------------------------------------------------

def test_missing_records_show_unmatched_and_later_batch_matches(conn):
    cid, _, (d1, d2, d3, d4) = timeline_fixture(conn)
    xray, mri, same = refs.insert_refs(conn, cid, [
        {"page": 1, "ref_type": "imaging_report", "ref_date": date(2026, 2, 10), "ref_provider": "Cedar Point Imaging",
         "quote": "Lumbar X-rays obtained today", "verified": True},
        {"page": 2, "ref_type": "imaging_report", "ref_date": date(2026, 3, 14), "quote": TEXTS[1], "span_start": 0,
         "span_end": len(TEXTS[1]), "verified": True},
        {"page": 2, "ref_type": "pr2", "quote": "per the PR-2 of 04/02/2026"},
    ])
    refs.set_ref_match(conn, mri, d4)  # arrives in batch 2
    refs.set_ref_match(conn, same, d1)  # already in batch 1: not missing
    assert {r["id"] for r in refs.unmatched_refs(conn, cid)} == {xray}
    out = {m.id: m for m in refs.missing_records(conn, cid)}
    assert set(out) == {xray, mri}
    assert out[xray].resolved_by is None and out[xray].citation.page == 1
    assert out[mri].resolved_by.model_dump() == {"document_id": d4, "page": 6, "batch_id": out[mri].resolved_by.batch_id}
    assert out[mri].to_json()["resolvedBy"]["page"] == 6
    assert out[mri].citation.span_end == len(TEXTS[1])


# 6 -------------------------------------------------------------------------------------------

def test_hybrid_search_finds_exact_terms_by_text_and_paraphrases_by_vector(conn):
    cid, b1, b2 = make_claim(conn)
    other, ob1, ob2 = make_claim(conn)
    with_pages(conn, cid, b1, b2)
    with_pages(conn, other, ob1, ob2)
    chunks.insert_chunks(conn, cid, [
        {"page": 1, "doc_type": "pr2", "text": "Claim number GMC-26-004817 for the low back injury.", "embedding": vec(0)},
        {"page": 2, "doc_type": "pr2", "text": "The worker's lower back hurts after lifting boxes.", "embedding": vec(1)},
        {"page": 4, "doc_type": "qme_report", "text": "Unrelated record review.", "embedding": vec(2)},
    ])
    chunks.insert_chunks(conn, other, [
        {"page": 1, "text": "Claim number GMC-26-004817 again, other claim.", "embedding": vec(1)}])

    exact = chunks.search(conn, cid, vec(1), "GMC-26-004817", k=3)
    hit = next(r for r in exact if "GMC-26-004817" in r["text"])
    assert hit["text_rank"] == 1 and hit["vector_rank"] > 1  # found by full text, its vector is far
    assert all("other claim" not in r["text"] for r in exact)
    assert exact[0]["text"] == hit["text"]  # in both lists, so it ranks first

    para = chunks.search(conn, cid, vec(1, other=5), "lumbar pain radiating", k=2)
    assert para[0]["page"] == 2 and para[0]["vector_rank"] == 1 and para[0]["text_rank"] is None

    only_qme = chunks.search(conn, cid, vec(1), "record", doc_types=["qme_report"])
    assert [r["page"] for r in only_qme] == [4]
    in_b2 = chunks.search(conn, cid, vec(0), "claim", batch_id=b2)
    assert {r["page"] for r in in_b2} == {4}


# 7 -------------------------------------------------------------------------------------------

def test_add_step_seq_is_gap_free_under_concurrency(db_url):
    with open_conn(db_url) as c:
        cid, b1, _ = make_claim(c)
        run_id = runs.create_run(c, cid, b1, {"model": "fake"})
        c.commit()

    def step(i):
        with open_conn(db_url) as c:
            seq = runs.add_step(c, run_id, "read_page", {"n": i}, f"page {i}", 10, 5)
            c.commit()
            return seq

    with ThreadPoolExecutor(10) as pool:
        seqs = list(pool.map(step, range(20)))
    assert sorted(seqs) == list(range(1, 21))
    with open_conn(db_url) as c:
        after = runs.steps_after(c, run_id, 15)
        assert [s.seq for s in after] == [16, 17, 18, 19, 20]
        assert after[0].input_summary.startswith('{"n": ')
        assert runs.steps_after(c, run_id, 0, limit=3)[-1].seq == 3
        runs.finish_run(c, run_id, "done", 1234, 0.05)
        r = runs.get_run(c, run_id)
        assert (r.status, r.tokens, r.cost_usd) == ("done", 1234, pytest.approx(0.05)) and r.ended_at
        with pytest.raises(ValueError):
            runs.finish_run(c, run_id, "running", 0, 0)
        c.rollback()


# 8 -------------------------------------------------------------------------------------------

def run_with_findings(conn):
    cid, b1, b2 = make_claim(conn)
    with_pages(conn, cid, b1, b2)
    run_id = runs.create_run(conn, cid, None, {})
    cite = [{"page": 1, "quote": TEXTS[0], "span_start": 0, "span_end": len(TEXTS[0]), "verified": True}]
    ok = findings.insert_finding(conn, run_id=run_id, claim_id=cid, batch_id=b1, kind="work_status_conflict",
                                 fingerprint="wsc:2026-04", title="PR-2 TTD vs therapy note", rationale="r",
                                 suggested_action="Ask the employer for payroll records.", citations=cite, verified=True)
    bad = findings.insert_finding(conn, run_id=run_id, claim_id=cid, batch_id=b1, kind="treatment_gap", fingerprint="gap:x",
                                  title="Unverified", rationale="r", suggested_action="Check",
                                  citations=[{**cite[0], "verified": False, "reason": "best match 62 below 90"}], verified=False)
    return cid, b1, b2, run_id, ok, bad


def test_review_accept_creates_task_and_audit(conn):
    cid, _, _, run_id, ok, _ = run_with_findings(conn)
    out = reviews.review_finding(conn, ok, "accepted", None, None, "reviewer@example.test")
    assert out["task_id"] and out["eval_case_id"] is None
    task = conn.execute("SELECT * FROM tasks WHERE id = %s", (out["task_id"],)).fetchone()
    assert task["action"] == "Ask the employer for payroll records." and task["status"] == "open"
    assert [f.status for f in findings.findings_for_run(conn, run_id, kind="work_status_conflict")] == ["accepted"]
    log = audit.audit_for_claim(conn, cid)
    assert log[0]["action"] == "finding.accepted" and log[0]["target_id"] == ok


def test_review_reject_creates_eval_case_and_audit(conn):
    cid, _, _, _, ok, bad = run_with_findings(conn)
    out = reviews.review_finding(conn, ok, "rejected", "not_supported", None, "r")
    case = conn.execute("SELECT * FROM eval_cases WHERE id = %s", (out["eval_case_id"],)).fetchone()
    assert case["source"] == "review" and case["expected"]["reason"] == "not_supported"
    assert case["expected"]["fingerprint"] == "wsc:2026-04"
    assert any(c["id"] == case["id"] for c in evals.review_cases(conn))
    assert audit.audit_for_claim(conn, cid)[0]["action"] == "finding.rejected"
    # Rejecting an unverified finding is allowed; accepting one is refused.
    reviews.review_finding(conn, bad, "rejected", "other", "quote is not on the page", "r")
    assert findings.get_finding(conn, bad)["status"] == "rejected"


def test_accepting_an_unverified_finding_is_refused(conn):
    _, _, _, _, ok, bad = run_with_findings(conn)
    with pytest.raises(reviews.ReviewError, match="unverified"):
        reviews.review_finding(conn, bad, "accepted", None, None, "r")
    with pytest.raises(reviews.ReviewError, match="note"):
        reviews.review_finding(conn, ok, "rejected", "other", " ", "r")
    with pytest.raises(reviews.ReviewError, match="reason"):
        reviews.review_finding(conn, ok, "rejected", None, None, "r")
    assert conn.execute("SELECT count(*) AS n FROM reviews WHERE finding_id = ANY(%s)", ([ok, bad],)).fetchone()["n"] == 0


def test_findings_store_citations_and_fingerprints(conn):
    cid, _, _, run_id, ok, bad = run_with_findings(conn)
    fs = {f.id: f for f in findings.findings_for_run(conn, run_id)}
    assert fs[bad].status == "unverified" and fs[bad].citations[0].reason == "best match 62 below 90"
    assert fs[ok].to_json()["citations"][0]["spanEnd"] == len(TEXTS[0])
    assert [f.id for f in findings.findings_for_run(conn, run_id, status="unverified")] == [bad]
    assert findings.latest_by_fingerprint(conn, cid, "wsc:2026-04")["id"] == ok


# 9 -------------------------------------------------------------------------------------------

def test_changes_for_batch(conn):
    cid, b1, b2, run_id, ok, bad = run_with_findings(conn)
    run2 = runs.create_run(conn, cid, b2, {})
    common = dict(claim_id=cid, rationale="r", suggested_action="a", verified=True,
                  citations=[{"page": 4, "quote": TEXTS[3], "verified": True}])
    new = findings.insert_finding(conn, run_id=run2, batch_id=b2, kind="prior_injury", fingerprint="prior:2019", title="n", **common)
    updated = findings.insert_finding(conn, run_id=run2, batch_id=b2, kind="work_status_conflict", fingerprint="wsc:2026-04",
                                      title="u", supersedes_id=ok, **common)
    unverified = findings.insert_finding(conn, run_id=run2, claim_id=cid, batch_id=b2, kind="qme_record_gap", fingerprint="q",
                                         title="x", rationale="r", suggested_action="a", citations=[], verified=False)
    gap = findings.insert_finding(conn, run_id=run_id, batch_id=b1, kind="missing_record", fingerprint="mri:2026-03-14",
                                  title="MRI missing", **common)
    findings.set_status(conn, gap, "resolved", resolved_batch_id=b2)
    other = findings.insert_finding(conn, run_id=run2, batch_id=b2, kind="inconsistency", fingerprint="o", title="o", **common)
    findings.supersede(conn, ok, other)  # supersede() marks an existing finding as the update

    ch = changes.changes_for_batch(conn, cid, b2)
    assert ch.new == [new]
    assert ch.resolved == [gap]
    assert ch.updated == [updated, other]
    assert unverified not in ch.new
    b1_changes = changes.changes_for_batch(conn, cid, b1)
    assert set(b1_changes.new) == {ok, gap} and b1_changes.resolved == []
    assert findings.latest_by_fingerprint(conn, cid, "wsc:2026-04")["id"] == updated


# 10 ------------------------------------------------------------------------------------------

def test_schema_applies_twice(db_url):
    with db.connect(db_url) as c:
        db.apply_schema(c)
        db.apply_schema(c)
        cols = {r[0] for r in c.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'batches' AND table_schema = current_schema()")}
    assert {"received", "pdf_key", "first_page", "last_page"} <= cols


def test_eval_runs_round_trip(conn):
    eid = evals.insert_eval_run(conn, {"prompt_version": "v3"}, {"event_recall": 0.93}, {"events": [{"page": 26}]})
    run = evals.get_eval_run(conn, eid)
    assert run.metrics == {"event_recall": 0.93} and run.misses["events"][0]["page"] == 26
    assert eid in {r.id for r in evals.list_eval_runs(conn)}


def test_pool_transaction_commits_and_rolls_back(db_url, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", db_url)
    db.close_pool()
    cid = f"clm_pool_{uuid.uuid4().hex[:6]}"
    try:
        with pytest.raises(RuntimeError), db.tx() as c:
            make_claim(c, cid)
            raise RuntimeError("roll back")
        with db.tx() as c:
            assert claims.get_claim(c, cid) is None
            make_claim(c, cid)
        with db.tx() as c:
            assert claims.get_claim(c, cid).title.startswith("Ortega")
    finally:
        db.close_pool()
