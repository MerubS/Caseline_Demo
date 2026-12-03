"""Rule checks (AGT-9): each check on in-memory rows, hits and near misses, plus run_rules against Postgres."""
import uuid
from datetime import date, timedelta

import pytest

from firstpass.db.repo import batches, claims, documents, events, findings, pages, refs
from firstpass.ocr import PageText
from firstpass.rules import ClaimData, fingerprint, run_rules_in
from firstpass.rules import checks as c
from firstpass.rules.run import newer_rules_batch

DOI = date(2026, 1, 5)


def day(n: int) -> date:
    return DOI + timedelta(days=n)


def ev(page: int, d: date | None, event_type: str, provenance: str = "direct", doc_type: str = "pr2", **kw) -> dict:
    row = {"id": f"e{page}{event_type}", "page": page, "document_id": f"doc{page}", "doc_type": doc_type,
           "service_date": d, "event_type": event_type, "provenance": provenance, "provider": None, "body_part": None,
           "treatment": None, "work_status": None, "summary": event_type, "quote": f"quote on page {page}"}
    return {**row, **kw}


def ref(page: int, ref_type: str, ref_date: date | None = None, provider: str | None = None, matched: bool = False,
        doc_type: str = "pr2", doc_date: date | None = None, doc_author: str | None = None) -> dict:
    return {"id": f"r{page}{ref_type}", "page": page, "ref_type": ref_type, "ref_date": ref_date, "ref_provider": provider,
            "quote": f"reference on page {page}", "matched": matched, "doc_type": doc_type, "doc_date": doc_date,
            "doc_author": doc_author, "doc_facility": None}


def data(events=(), refs_=(), docs=(), body_parts=("lumbar spine",)) -> ClaimData:
    return ClaimData(injury_date=DOI, body_parts=list(body_parts), events=list(events), refs=list(refs_), documents=list(docs))


# fingerprint --------------------------------------------------------------------------------------------------------
def test_fingerprint_normalizes_dates_case_and_key_order():
    a = fingerprint("missing_record", {"ref_type": "imaging_report", "ref_date": date(2026, 2, 10), "provider": "Cedar Point"})
    b = fingerprint("missing_record", {"provider": " cedar  POINT", "ref_date": "02/10/2026", "ref_type": "imaging_report"})
    assert a == b
    assert a != fingerprint("treatment_gap", {"ref_type": "imaging_report", "ref_date": date(2026, 2, 10),
                                              "provider": "Cedar Point"})


# 1 treatment gaps ---------------------------------------------------------------------------------------------------
def test_treatment_gap_over_60_days_cites_both_sides():
    out = c.treatment_gaps(data([ev(3, day(1), "visit"), ev(5, day(62), "therapy", doc_type="pt_note")]))
    assert len(out) == 1
    assert out[0].key == {"start": day(1), "end": day(62)}
    assert [x["page"] for x in out[0].citations] == [3, 5]
    assert out[0].confidence == "high" and "61 days" in out[0].title


@pytest.mark.parametrize("days", [59, 60])
def test_gap_of_60_days_or_less_is_not_a_finding(days):
    assert c.treatment_gaps(data([ev(3, day(1), "visit"), ev(5, day(1 + days), "visit")])) == []


def test_gap_ignores_pre_injury_summarized_reported_and_non_treatment_events():
    rows = [ev(1, day(-300), "visit"), ev(2, day(1), "visit"), ev(3, day(30), "visit", provenance="summarized"),
            ev(4, day(40), "billing"), ev(5, day(45), "work_status"), ev(6, day(100), "imaging")]
    out = c.treatment_gaps(data(rows))
    assert [o.key for o in out] == [{"start": day(1), "end": day(100)}]


# 2 missing records --------------------------------------------------------------------------------------------------
def test_unmatched_reference_is_a_missing_record():
    out = c.missing_records(data(refs_=[ref(3, "imaging_report", day(1), "Cedar Point Imaging"),
                                        ref(4, "imaging_report", day(1), "Cedar Point Imaging", matched=True)]))
    assert len(out) == 1
    assert out[0].key == {"ref_type": "imaging_report", "ref_date": day(1), "provider": "Cedar Point Imaging"}
    assert out[0].citations == [{"page": 3, "quote": "reference on page 3"}]


def test_same_record_referenced_twice_is_one_finding_with_two_citations():
    out = c.missing_records(data(refs_=[ref(3, "rfa", day(1), "Ann Lee, MD"), ref(9, "rfa", day(1), "ann lee, md")]))
    assert len(out) == 1 and [x["page"] for x in out[0].citations] == [3, 9]


def test_self_reference_is_excluded():
    own_title = ref(5, "pr2", day(20), "Dr. Lee", doc_type="pr2", doc_date=day(20), doc_author="Ann Lee, MD")
    other_date = ref(5, "pr2", day(10), "Dr. Lee", doc_type="pr2", doc_date=day(20), doc_author="Ann Lee, MD")
    out = c.missing_records(data(refs_=[own_title, other_date]))
    assert [o.key["ref_date"] for o in out] == [day(10)]


def test_reference_without_date_or_provider_is_never_a_self_reference_and_needs_judgment():
    undated = ref(5, "pr2", doc_type="pr2", doc_date=day(20), doc_author="Ann Lee, MD")
    out = c.missing_records(data(refs_=[undated]))
    assert len(out) == 1 and out[0].confidence == "needs_judgment"


def test_reference_with_a_date_or_provider_is_high_confidence():
    out = c.missing_records(data(refs_=[ref(3, "imaging_report", day(1)), ref(4, "rfa", provider="Ann Lee, MD")]))
    assert [o.confidence for o in out] == ["high", "high"]


def test_custodian_declarations_and_bills_already_in_the_file_are_excluded():
    docs = [{"id": "d1", "doc_type": "bill", "doc_date": day(30), "author": "Ann Lee, MD", "author_facility": "Westgate",
             "first_page": 21},
            {"id": "d2", "doc_type": "custodian_declaration", "doc_date": day(90), "author": "Juniper Clinic",
             "author_facility": None, "first_page": 24}]
    rows = [ref(22, "bill", None, "Westgate", doc_type="eor"), ref(25, "custodian_declaration", day(90), "Juniper Clinic"),
            ref(26, "bill", None, "Other Hospital", doc_type="eor")]
    out = c.missing_records(data(refs_=rows, docs=docs))
    assert [o.key["provider"] for o in out] == ["Other Hospital"]


# 3 requests without UR ----------------------------------------------------------------------------------------------
def _rfa(d: date, treatment: str = "Lumbar epidural steroid injection L4-5") -> dict:
    return ev(15, d, "treatment_request", doc_type="rfa", treatment=treatment)


def _ur(d: date, treatment: str = "epidural steroid injection lumbar L4-5") -> dict:
    return ev(16, d, "ur_decision", doc_type="ur_decision", treatment=treatment)


def test_request_with_timely_matching_ur_is_not_a_finding():
    assert c.requests_without_ur(data([_rfa(day(10)), _ur(day(40))])) == []


def test_ur_on_day_31_does_not_count():
    out = c.requests_without_ur(data([_rfa(day(10)), _ur(day(41))]))
    assert len(out) == 1 and out[0].key == {"ref_type": "ur_decision", "for_request_date": day(10)}
    assert out[0].kind == "missing_record" and out[0].citations[0]["page"] == 15


def test_ur_on_different_treatment_does_not_count_and_non_rfa_requests_are_ignored():
    rows = [_rfa(day(10)), _ur(day(12), treatment="MRI of the knee"),
            ev(5, day(10), "treatment_request", doc_type="pr2", treatment="Acupuncture")]
    out = c.requests_without_ur(data(rows))
    assert [o.citations[0]["page"] for o in out] == [15]


# 4 work status conflicts ---------------------------------------------------------------------------------------------
def _ttd(d: date) -> dict:
    return ev(17, d, "work_status", work_status="ttd")


def _reported(d: date, status: str = "modified_duty") -> dict:
    return ev(18, d, "work_status", provenance="reported", doc_type="pt_note", work_status=status)


def test_physician_ttd_and_reported_modified_duty_within_14_days_conflict():
    out = c.work_status_conflicts(data([_ttd(day(80)), _reported(day(85))]))
    assert len(out) == 1
    assert out[0].key == {"physician_date": day(80), "other_date": day(85)}
    assert out[0].confidence == "needs_judgment"


@pytest.mark.parametrize("rows", [
    [_ttd(day(80)), _reported(day(95))],                              # 15 days apart
    [_ttd(day(80)), _reported(day(85), "ttd")],                       # same status
    [ev(17, day(80), "work_status", doc_type="pt_note", work_status="ttd"), _reported(day(85))],  # not a physician
])
def test_work_status_near_misses(rows):
    assert c.work_status_conflicts(data(rows)) == []


# 5 payment conflicts -------------------------------------------------------------------------------------------------
def _stop(d: date) -> dict:
    return ev(23, d, "payment", doc_type="payment_log", quote="TD terminated effective that day.")


def test_benefits_stopped_then_physician_ttd_is_a_conflict():
    out = c.payment_conflicts(data([_ttd(day(80)), _stop(day(120)), ev(20, day(160), "work_status", work_status="ttd")]))
    assert len(out) == 1 and out[0].key == {"payment_event_date": day(120)}
    assert [x["page"] for x in out[0].citations] == [23, 20]


def test_physician_return_to_work_in_between_or_no_stop_is_not_a_conflict():
    rtw = ev(19, day(130), "work_status", work_status="modified_duty")
    later_ttd = ev(20, day(160), "work_status", work_status="ttd")
    assert c.payment_conflicts(data([_stop(day(120)), rtw, later_ttd])) == []
    paid = ev(23, day(120), "payment", doc_type="payment_log", quote="TD paid through that day.")
    assert c.payment_conflicts(data([paid, later_ttd])) == []


# 6 prior injury ------------------------------------------------------------------------------------------------------
def test_pre_injury_treatment_of_the_same_region_is_a_candidate():
    rows = [ev(25, date(2019, 6, 12), "visit", doc_type="office_visit", body_part="Low back"),
            ev(28, date(2021, 11, 3), "visit", doc_type="office_visit", body_part="lower back")]
    out = c.prior_injury_candidates(data(rows))
    assert len(out) == 1
    assert out[0].key == {"body_part": "low back", "earliest_prior_date": date(2019, 6, 12)}
    assert [x["page"] for x in out[0].citations] == [25, 28] and out[0].confidence == "needs_judgment"


def test_prior_event_on_a_different_body_part_or_reported_is_not_a_candidate():
    rows = [ev(25, date(2019, 6, 12), "visit", doc_type="office_visit", body_part="right knee"),
            ev(26, date(2020, 1, 1), "injury", provenance="reported", body_part="lumbar")]
    assert c.prior_injury_candidates(data(rows)) == []


# 7 mechanism -----------------------------------------------------------------------------------------------------------
def _account(page: int, quote: str, d: date | None = DOI) -> dict:
    return ev(page, d, "injury", provenance="reported", doc_type="dwc1", quote=quote)


def test_differing_accounts_from_two_documents_are_a_candidate():
    out = c.mechanism_candidates(data([_account(1, "Lifting a heavy box from the floor, felt a pull in the back."),
                                       _account(3, "Slipped on a wet floor and fell onto his left side.")]))
    assert len(out) == 1 and out[0].key == {"topic": "mechanism_of_injury"} and out[0].kind == "inconsistency"
    assert [x["page"] for x in out[0].citations] == [1, 3]


def test_same_account_one_document_or_earlier_injury_is_not_a_candidate():
    story = "Lifting a heavy box from the floor, felt a pull in the back."
    assert c.mechanism_candidates(data([_account(1, story), _account(3, story + " ")])) == []
    assert c.mechanism_candidates(data([_account(1, story)])) == []
    assert c.mechanism_candidates(data([_account(1, story), _account(25, "Moving furniture.", date(2019, 6, 9))])) == []


# run_rules against Postgres --------------------------------------------------------------------------------------------
PAGE_TEXTS = ["PR-2. Seen today for low back pain. Plan: continue therapy.",
              "PR-2. Follow-up for low back pain after a long absence.",
              "Doctor's first report. Lumbar X-rays obtained at Cedar Point Imaging."]


def _claim(conn) -> str:
    cid = claims.create_claim(conn, id=f"clm_{uuid.uuid4().hex[:8]}", title="Test v. Rules", claimant="A. Test",
                              claim_number="T-1", adj_number="ADJ1", injury_date=DOI, body_parts=["lumbar spine"])
    bid = batches.create_batch(conn, claim_id=cid, label="b1", first_page=1, last_page=3)
    pages.insert_pages(conn, bid, [PageText(i, t, "text_layer", None, []) for i, t in enumerate(PAGE_TEXTS)], 1)
    for n in (1, 2, 3):
        documents.insert_document(conn, claim_id=cid, batch_id=bid, doc_type="pr2" if n < 3 else "doctor_first_report",
                                  author="Ann Lee, MD", doc_date=day(n * 100), first_page=n, last_page=n, id=f"{cid}_d{n}")
        documents.assign_pages_to_document(conn, f"{cid}_d{n}")
    events.insert_events(conn, cid, [
        {"page": 1, "service_date": day(1), "event_type": "visit", "summary": "visit", "quote": "Seen today for low back pain"},
        {"page": 2, "service_date": day(200), "event_type": "visit", "summary": "visit",
         "quote": "Follow-up for low back pain after a long absence"}])
    refs.insert_refs(conn, cid, [
        {"page": 3, "ref_type": "imaging_report", "ref_date": day(1), "ref_provider": "Cedar Point Imaging",
         "quote": "Lumbar X-rays obtained at Cedar Point Imaging"},
        {"page": 3, "ref_type": "rfa", "ref_date": day(2), "ref_provider": "Ann Lee, MD",
         "quote": "this sentence is not on the page at all"}])
    return cid


def test_run_rules_stores_verified_findings_and_rerun_does_not_duplicate(conn):
    cid = _claim(conn)
    run_id, rows = run_rules_in(conn, cid)
    stored = conn.execute("SELECT kind, status, verified, title, citations FROM findings WHERE claim_id = %s ORDER BY title",
                          (cid,)).fetchall()
    assert [(r["kind"], r["status"], r["verified"]) for r in stored] == [
        ("missing_record", "pending", True), ("missing_record", "unverified", False), ("treatment_gap", "pending", True)]
    assert stored[0]["citations"][0]["span_start"] is not None
    assert "reason" in stored[1]["citations"][0]
    run = conn.execute("SELECT status, tokens, cost_usd, config FROM runs WHERE id = %s", (run_id,)).fetchone()
    assert run["status"] == "done" and run["tokens"] == 0 and run["config"] == {"type": "rules", "rules_version": "v1"}
    assert conn.execute("SELECT count(*) AS n FROM audit_log WHERE claim_id = %s AND action = 'finding.created'",
                        (cid,)).fetchone()["n"] == 3

    gap = next(r for r in rows if r["kind"] == "treatment_gap")
    findings.set_status(conn, gap["finding_id"], "rejected")
    _, again = run_rules_in(conn, cid)
    assert {r["stored"] for r in again} == {"existing (pending)", "existing (unverified)", "existing (rejected)"}
    assert conn.execute("SELECT count(*) AS n FROM findings WHERE claim_id = %s", (cid,)).fetchone()["n"] == 3


def _two_batches(conn) -> tuple[str, str, str]:
    """b1 (pages 1-3) references an imaging report that only arrives in b2 (page 4, pages 4-6)."""
    cid = claims.create_claim(conn, id=f"clm_{uuid.uuid4().hex[:8]}", title="Test v. Batches", claimant="A. Test",
                              claim_number="T-2", adj_number="ADJ2", injury_date=DOI, body_parts=["lumbar spine"])
    b1 = batches.create_batch(conn, claim_id=cid, label="b1", first_page=1, last_page=3)
    b2 = batches.create_batch(conn, claim_id=cid, label="b2", first_page=4, last_page=6)
    pages.insert_pages(conn, b1, [PageText(i, f"Batch one page {i + 1}. MRI of the lumbar spine was reviewed.",
                                           "text_layer", None, []) for i in range(3)], 1)
    pages.insert_pages(conn, b2, [PageText(i, f"Batch two page {i + 4}. MRI report.", "text_layer", None, [])
                                  for i in range(3)], 4)
    mri = documents.insert_document(conn, claim_id=cid, batch_id=b2, doc_type="imaging_report", author="Cedar Point",
                                    doc_date=day(30), first_page=4, last_page=4)
    [ref_id] = refs.insert_refs(conn, cid, [{"page": 1, "ref_type": "imaging_report", "ref_date": day(30),
                                             "ref_provider": "Cedar Point", "quote": "MRI of the lumbar spine was reviewed"}])
    refs.set_ref_match(conn, ref_id, mri)
    return cid, b1, b2


def test_reference_resolved_by_a_later_batch_is_missing_as_of_the_earlier_batch(conn):
    cid, b1, _ = _two_batches(conn)
    _, as_of_b1 = run_rules_in(conn, cid, b1)
    assert [(r["kind"], r["pages"], r["stored"]) for r in as_of_b1] == [("missing_record", [1], "new")]
    _, whole_file = run_rules_in(conn, cid)
    assert [r for r in whole_file if r["kind"] == "missing_record"] == []


def test_a_batch_older_than_one_already_run_is_reported(conn):
    cid, b1, b2 = _two_batches(conn)
    assert newer_rules_batch(conn, cid, b1) is None
    run_rules_in(conn, cid, b1)
    assert newer_rules_batch(conn, cid, b1) is None            # rerunning the same batch is fine
    run_rules_in(conn, cid, b2)
    assert newer_rules_batch(conn, cid, b1) == b2
    assert newer_rules_batch(conn, cid, b2) is None


def test_a_run_without_batch_counts_as_the_latest_batch(conn):
    cid, b1, b2 = _two_batches(conn)
    run_rules_in(conn, cid)
    assert newer_rules_batch(conn, cid, b1) == b2


def test_needs_judgment_findings_get_the_check_prefix(conn):
    cid = _claim(conn)
    events.insert_events(conn, cid, [
        {"page": 1, "service_date": date(2019, 6, 12), "event_type": "visit", "summary": "visit", "body_part": "low back",
         "quote": "Seen today for low back pain"}])
    _, rows = run_rules_in(conn, cid)
    assert any(r["kind"] == "prior_injury" and r["title"].startswith("Check: Earlier low back") for r in rows)
