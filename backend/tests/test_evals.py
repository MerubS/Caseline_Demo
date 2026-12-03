"""Eval scorer: matching rules on small fixtures, and one end-to-end score of a tiny claim in Postgres."""
import uuid
from datetime import date

from firstpass.db.repo import batches, claims, documents, events, findings, pages, refs, runs
from firstpass.evals import Stored, match_events, score
from firstpass.evals.load import issues_for, load_stored
from firstpass.ocr import PageText

QUOTE = "Low back pain after lifting a box at work."


def key(**kw) -> dict:
    base = {"case_id": "t", "pages_total": 10,
            "batches": [{"id": "b1", "first_page": 1, "last_page": 5}, {"id": "b2", "first_page": 6, "last_page": 10}],
            "documents": [{"doc": "d1", "first_page": 1}, {"doc": "d9", "first_page": 9}],
            "duplicate_pages": [], "timeline": [], "summarized_events": [], "references": [], "findings": []}
    return {**base, **kw}


def exp(eid: str, page: int, d: str, type_: str = "visit", quote: str = QUOTE) -> dict:
    return {"event_id": eid, "page": page, "date": d, "type": type_, "provenance": "direct", "summary": "s", "quote": quote}


def got(sid: str, page: int, d: str | None, type_: str = "visit", provenance: str = "direct", original: str | None = None,
        original_page: int | None = None, verified: bool = True) -> dict:
    return {"id": sid, "page": page, "date": date.fromisoformat(d) if d else None, "type": type_, "provenance": provenance,
            "original_event_id": original, "original_page": original_page, "quote": "q", "verified": verified}


def issue(iid: str, kind: str, pages_: list[int], batch: str = "b1") -> dict:
    return {"issue_id": iid, "kind": kind, "title": iid, "detectable_in": batch, "evidence": [{"page": p} for p in pages_]}


def finding(fid: str, kind: str, pages_: list[int], verified: bool = True) -> dict:
    return {"id": fid, "kind": kind, "title": fid, "verified": verified, "status": "pending",
            "citations": [{"page": p} for p in pages_]}


# ---- events ------------------------------------------------------------------------------------------------------------
def test_exact_match_scores_one():
    m = score(key(timeline=[exp("e1", 3, "2026-02-10")]), Stored(events=[got("s1", 3, "2026-02-10")]))["metrics"]
    assert m["event_recall"] == 1.0 and m["event_precision"] == 1.0 and m["duplicate_rate"] == 0.0
    assert m["cost_per_60_pages"] == 0.0
    unpriced = score(key(), Stored(usage={"unpriced": ["some-model"], "cost_usd": 0.0}))["metrics"]
    assert "cost_per_file" not in unpriced and "cost_per_60_pages" not in unpriced


def test_date_off_by_one_matches_and_off_by_two_does_not():
    pairs, _ = match_events([exp("e1", 3, "2026-02-10")], [got("s1", 3, "2026-02-11")], {}, {})
    assert pairs["e1"]["id"] == "s1"
    pairs, misses = match_events([exp("e1", 3, "2026-02-10")], [got("s1", 3, "2026-02-12")], {}, {})
    assert pairs == {} and misses[0]["reason"] == "nearest on this page: visit 2026-02-12"


def test_wrong_page_is_a_miss_and_an_extra():
    _, misses = match_events([exp("e1", 3, "2026-02-10")], [got("s1", 4, "2026-02-10")], {}, {})
    assert [(m["kind"], m["reason"]) for m in misses] == [("missed", "found on p. 4 instead"),
                                                          ("extra", "not in the answer key")]


def test_visit_and_evaluation_are_compatible_but_imaging_is_not():
    assert match_events([exp("e1", 3, "2026-02-10", "evaluation")], [got("s1", 3, "2026-02-10", "visit")], {}, {})[0]
    _, misses = match_events([exp("e1", 3, "2026-02-10")], [got("s1", 3, "2026-02-10", "imaging")], {}, {})
    assert misses[0]["reason"] == "extracted as imaging"


def test_missed_event_says_whether_its_quote_is_in_the_page_text():
    _, ocr_ok = match_events([exp("e1", 3, "2026-02-10")], [], {}, {3: f"Subjective. {QUOTE} Plan."})
    _, ocr_miss = match_events([exp("e1", 3, "2026-02-10")], [], {}, {3: "L0w bak pa1n"})
    assert ocr_ok[0]["present_in_text"] is True and ocr_miss[0]["present_in_text"] is False


def test_duplicate_leak_is_an_extra_and_counts_in_the_duplicate_rate():
    k = key(timeline=[exp("e1", 1, "2026-02-10")], duplicate_pages=[{"page": 6, "duplicate_of_page": 1}])
    r = score(k, Stored(events=[got("s1", 1, "2026-02-10"), got("s2", 6, "2026-02-10")], duplicates=[]))
    assert r["metrics"]["duplicate_rate"] == 0.5 and r["metrics"]["duplicate_recall"] == 0.0
    leak = [m for m in r["misses"]["events"] if m["kind"] == "extra"][0]
    assert leak["reason"] == "p. 6 is a rescan of p. 1 that was not marked as a duplicate"
    marked = score(k, Stored(events=[got("s1", 1, "2026-02-10")], duplicates=[(6, 1)]))["metrics"]
    assert marked["duplicate_recall"] == 1.0 and marked["duplicate_precision"] == 1.0 and marked["duplicate_rate"] == 0.0


# ---- summaries ---------------------------------------------------------------------------------------------------------
def test_summary_link_must_point_at_the_expected_original():
    summary = {"event_id": "e9", "page": 9, "date": "2026-02-10", "type": "visit", "quote": "q", "original_event_id": "e1",
               "original_page": 3}
    k = key(timeline=[exp("e1", 3, "2026-02-10"), exp("e2", 4, "2026-02-10")], summarized_events=[summary])
    base = [got("s1", 3, "2026-02-10"), got("s2", 4, "2026-02-10")]
    right = score(k, Stored(events=[*base, got("x", 9, "2026-02-10", provenance="summarized", original="s1")]))
    wrong = score(k, Stored(events=[*base, got("x", 9, "2026-02-10", provenance="summarized", original="s2",
                                               original_page=4)]))
    assert right["metrics"]["summary_link_accuracy"] == 1.0
    assert wrong["metrics"]["summary_link_accuracy"] == 0.0
    assert wrong["misses"]["summaries"][0]["reason"] == "linked to p. 4 instead of p. 3"


# ---- references --------------------------------------------------------------------------------------------------------
def _ref(resolves_to: str | None) -> dict:
    return {"ref_id": "r1", "page": 2, "ref_type": "imaging_report", "ref_date": "2026-03-14", "quote": "q",
            "resolves_to": resolves_to}


def _stored_ref(matched_page: int | None, d: str = "2026-03-16") -> dict:
    return {"page": 2, "ref_type": "imaging_report", "ref_date": date.fromisoformat(d), "matched_page": matched_page, "quote": "q"}


def test_reference_resolved_in_a_later_batch():
    ok = score(key(references=[_ref("d9")]), Stored(refs=[_stored_ref(9)]))["metrics"]
    assert ok["reference_recall"] == 1.0 and ok["reference_resolution_accuracy"] == 1.0
    still_missing = score(key(references=[_ref("d9")]), Stored(refs=[_stored_ref(None)]))
    assert still_missing["metrics"]["reference_resolution_accuracy"] == 0.0
    assert still_missing["misses"]["references"][0]["reason"] == "still unmatched; expected p. 9"
    wrongly = score(key(references=[_ref(None)]), Stored(refs=[_stored_ref(9)]))
    assert wrongly["misses"]["references"][0]["reason"] == "matched p. 9, but it should stay missing"
    too_far = score(key(references=[_ref("d9")]), Stored(refs=[_stored_ref(9, "2026-03-17")]))["metrics"]
    assert too_far["reference_recall"] == 0.0 and too_far["reference_precision"] == 0.0


# ---- findings ----------------------------------------------------------------------------------------------------------
def test_findings_by_kind_precision_and_citation_accuracy():
    issues = [issue("i1", "treatment_gap", [18, 19]), issue("i2", "missing_record", [15, 19]),
              issue("i3", "qme_record_gap", [40])]
    stored = [finding("f1", "treatment_gap", [18, 21]),        # matches i1; p. 21 is not evidence
              finding("f2", "missing_record", [19]),           # also fits i2, but f3 cites its main page
              finding("f3", "missing_record", [15]),
              finding("f4", "payment_conflict", [23])]
    r = score(key(findings=issues), Stored(findings=stored))
    m = r["metrics"]
    assert m["finding_recall"] == round(2 / 3, 4) and m["finding_precision"] == 0.5
    assert m["finding_recall_treatment_gap"] == 1.0 and m["finding_recall_qme_record_gap"] == 0.0
    assert m["missing_recall"] == 1.0
    assert m["citation_accuracy"] == round(2 / 3, 4)   # f1: 1 of 2 on evidence; f3: 1 of 1
    reasons = {x["produced"]: x["reason"] for x in r["misses"]["findings"] if x["kind"] == "extra"}
    assert reasons == {"f2": "a second finding on an issue already matched",
                       "f4": "no planted issue of this kind cites these pages"}


def test_issues_for_a_batch_run_are_those_detectable_by_then():
    k = key(findings=[issue("i1", "treatment_gap", [3]), issue("i2", "prior_injury", [7], batch="b2")])
    assert [i["issue_id"] for i in issues_for(k, "b1")] == ["i1"]
    assert [i["issue_id"] for i in issues_for(k, None)] == ["i1", "i2"]


# ---- end to end against Postgres ---------------------------------------------------------------------------------------
def test_scores_a_tiny_claim_end_to_end(conn):
    cid = claims.create_claim(conn, id=f"clm_{uuid.uuid4().hex[:8]}", title="T", claimant="A", claim_number="1",
                              adj_number="2", injury_date=date(2026, 2, 9), body_parts=["lumbar spine"])
    b1 = batches.create_batch(conn, claim_id=cid, label="b1", first_page=1, last_page=3)
    pages.insert_pages(conn, b1, [PageText(i, t, "text_layer", None, []) for i, t in
                                  enumerate([f"PR-2. {QUOTE}", "MRI of the lumbar spine dated 03/14/2026 reviewed.", "Blank."])], 1)
    pages.mark_duplicate(conn, f"{cid}:p3", f"{cid}:p1")
    documents.insert_document(conn, claim_id=cid, batch_id=b1, doc_type="pr2", author="x", doc_date=date(2026, 2, 10),
                              first_page=1, last_page=2, id=f"{cid}_d1")
    events.insert_events(conn, cid, [
        {"page": 1, "service_date": date(2026, 2, 10), "event_type": "visit", "summary": "s", "quote": QUOTE, "verified": True},
        {"page": 3, "service_date": date(2026, 2, 10), "event_type": "visit", "summary": "s", "quote": QUOTE}])
    refs.insert_refs(conn, cid, [{"page": 2, "ref_type": "imaging_report", "ref_date": date(2026, 3, 14), "quote": "MRI"}])
    run_id = runs.create_run(conn, cid, None, {"type": "rules"})
    findings.insert_finding(conn, run_id=run_id, claim_id=cid, batch_id=None, kind="missing_record", fingerprint="x",
                            title="Missing MRI", rationale="r", suggested_action="a",
                            citations=[{"page": 2, "quote": "MRI", "verified": True}], verified=True)

    k = key(timeline=[exp("e1", 1, "2026-02-10"), exp("e2", 2, "2026-03-14", "imaging")],
            duplicate_pages=[{"page": 3, "duplicate_of_page": 1}],
            references=[{"ref_id": "r1", "page": 2, "ref_type": "imaging_report", "ref_date": "2026-03-14", "quote": "q",
                         "resolves_to": None}],
            findings=[issue("i1", "missing_record", [2])])
    stored = load_stored(conn, cid, run_id)
    assert [e["page"] for e in stored.events] == [1]          # the event on duplicate page 3 is left out
    m = score(k, stored)["metrics"]
    assert (m["event_recall"], m["event_precision"]) == (0.5, 1.0)
    assert (m["duplicate_recall"], m["reference_recall"], m["reference_resolution_accuracy"]) == (1.0, 1.0, 1.0)
    assert (m["finding_recall"], m["finding_precision"], m["citation_accuracy"]) == (1.0, 1.0, 1.0)
