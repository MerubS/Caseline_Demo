"""API shapes match the frontend's types.ts key for key (camelCase), so the two cannot drift apart."""
from datetime import date, datetime

import pytest
from ts_types import interfaces

from firstpass import schemas as s

CIT = s.Citation(page=17, quote="Work status: TTD.", span_start=0, span_end=17, verified=True)
BATCH = s.Batch(id="b1", label="Batch 1", received=date(2026, 6, 24), first_page=1, last_page=23, status="done",
                pages_done=23, pages_failed=0, pdf_url="rendered/b1.pdf", failed_pages=[s.FailedPage(page=3, reason="x")])
SAMPLES = {
    "Batch": BATCH,
    "Claim": s.Claim(id="file_a", title="T", claimant="C", claim_number="N", adj_number="A", injury_date=date(2026, 2, 9),
                     body_parts=["lumbar spine"], batches=[BATCH], pages_total=42, latest_run_id="run_1"),
    "DocumentInfo": s.DocumentInfo(id="d1", batch_id="b1", doc_type="pr2", date=date(2026, 4, 2), author="x",
                                   first_page=16, last_page=17, duplicate_of=None),
    "PageInfo": s.PageInfo(n=17, batch_id="b1", page_in_batch=17, document_id="d1", text="t", scanned=False),
    "Citation": s.Citation(page=12, quote="q", verified=False, reason="best match 62 below 90"),
    "TimelineEvent": s.TimelineEvent(id="e1", date=date(2026, 4, 2), type="visit", provider="p", work_status="ttd",
                                     summary="s", provenance="summarized", page=39, quote="q", original_event_id="e0"),
    "Finding": s.Finding(id="f1", kind="treatment_gap", title="t", rationale="r", suggested_action="a", citations=[CIT],
                         verified=True, status="pending", batch_id="b1"),
    "MissingRecord": s.MissingRecord(id="r1", ref_type="imaging_report", ref_date=date(2026, 3, 14), provider="p",
                                     citation=CIT, resolved_by=s.ResolvedBy(document_id="d25", page=34, batch_id="b2")),
    "Changes": s.Changes(batch_id="b2", new=["i08"], resolved=["i06"], updated=[]),
    "Run": s.Run(id="run_1", status="done", started_at=datetime(2026, 8, 1), ended_at=datetime(2026, 8, 1), tokens=1, cost_usd=0.1),
    "AgentStep": s.AgentStep(seq=1, tool="get_documents", input_summary="i", output_summary="o", tokens=1, ms=2),
    "EvalRun": s.EvalRun(id="1", at=datetime(2026, 8, 1), config={}, metrics={"event_recall": 0.9}, misses={}),
    "ReviewInput": s.ReviewInput(decision="rejected", reason="other", note="n"),
}


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_api_shape_matches_types_ts(name):
    ts = interfaces()
    assert name in ts, f"interface {name} not found in types.ts"
    all_keys, required = ts[name]
    model = type(SAMPLES[name])
    aliases = {f.alias or k for k, f in model.model_fields.items()}
    assert aliases == all_keys, f"{name}: only in Python {aliases - all_keys}, only in TS {all_keys - aliases}"
    dumped = set(SAMPLES[name].to_json())
    assert required <= dumped <= all_keys


def test_nested_shapes_are_camel_case():
    j = SAMPLES["MissingRecord"].to_json()
    assert j["resolvedBy"] == {"documentId": "d25", "page": 34, "batchId": "b2"}
    assert set(j["citation"]) == {"page", "quote", "spanStart", "spanEnd", "verified", "reason"}
    assert SAMPLES["Batch"].to_json()["failedPages"] == [{"page": 3, "reason": "x"}]


def test_every_backend_interface_is_covered():
    """New interfaces in types.ts (other than frontend-only ones) need a backend model and a sample here."""
    frontend_only = {"Fixture"}
    assert set(interfaces()) - frontend_only == set(SAMPLES)
