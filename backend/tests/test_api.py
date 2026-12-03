"""HTTP API against the test database: shapes match types.ts, run flow, steps paging, review flow, PDF streaming."""
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from ts_types import interfaces

from firstpass import config, db, main
from firstpass.db.repo import batches, claims, documents, events, pages, refs
from firstpass.ocr import PageText

DOI = date(2026, 1, 5)
PDF = b"%PDF-1.4\n% synthetic test file\n%%EOF\n"
TS = interfaces()


def shape(name: str, obj: dict, extra: set[str] = frozenset()) -> None:
    """The object has every required key of the types.ts interface and no key it does not declare."""
    all_keys, required = TS[name]
    assert required <= set(obj) <= all_keys | extra, f"{name}: {sorted(set(obj) ^ all_keys)}"


@dataclass
class Case:
    claim: str
    b1: str
    b2: str


@pytest.fixture
def client(db_url, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE_URL", db_url)
    monkeypatch.setattr(config, "ACCESS_CODE", "")
    monkeypatch.setattr(config, "RUN_MODE", "rules")
    monkeypatch.setattr(main, "start_background", lambda fn: fn())  # run inline so tests see the result
    db.close_pool()
    with TestClient(main.app) as c:
        yield c
    db.close_pool()


@pytest.fixture
def case(client, tmp_path) -> Case:
    """b1 (pages 1-3, with a PDF): two visits 199 days apart and a reference to an MRI that arrives in b2 (pages 4-6)."""
    pdf = tmp_path / "b1.pdf"
    pdf.write_bytes(PDF)
    day = lambda n: DOI + timedelta(days=n)  # noqa: E731
    with db.tx() as c:
        cid = claims.create_claim(c, id=f"clm_{uuid.uuid4().hex[:8]}", title="Test v. Api", claimant="A. Test",
                                  claim_number="T-3", adj_number="ADJ3", injury_date=DOI, body_parts=["lumbar spine"])
        b1 = batches.create_batch(c, claim_id=cid, label="b1", first_page=1, last_page=3, pdf_key=str(pdf))
        b2 = batches.create_batch(c, claim_id=cid, label="b2", first_page=4, last_page=6)
        texts = ["PR-2. Seen today for low back pain. MRI of the lumbar spine was reviewed.",
                 "PR-2. Follow-up for low back pain after a long absence.", "PR-2. Plan unchanged.",
                 "MRI report. Lumbar spine.", "Blank.", "Blank."]
        pages.insert_pages(c, b1, [PageText(i, t, "text_layer", None, []) for i, t in enumerate(texts[:3])], 1)
        pages.insert_pages(c, b2, [PageText(i, t, "text_layer", None, []) for i, t in enumerate(texts[3:])], 4)
        for n, batch, doc_type in ((1, b1, "pr2"), (2, b1, "pr2"), (4, b2, "imaging_report")):
            documents.insert_document(c, claim_id=cid, batch_id=batch, doc_type=doc_type, author="Ann Lee, MD",
                                      doc_date=day(n), first_page=n, last_page=n, id=f"{cid}_d{n}")
            documents.assign_pages_to_document(c, f"{cid}_d{n}")
        events.insert_events(c, cid, [
            {"page": 1, "service_date": day(1), "event_type": "visit", "summary": "visit", "provider": "Ann Lee, MD",
             "quote": "Seen today for low back pain"},
            {"page": 2, "service_date": day(200), "event_type": "visit", "summary": "visit", "provider": "Ann Lee, MD",
             "quote": "Follow-up for low back pain after a long absence"}])
        [ref_id] = refs.insert_refs(c, cid, [{"page": 1, "ref_type": "imaging_report", "ref_date": day(4),
                                              "ref_provider": "Ann Lee, MD", "quote": "MRI of the lumbar spine was reviewed"}])
        refs.set_ref_match(c, ref_id, f"{cid}_d4")
    return Case(cid, b1, b2)


def error_shape(res, status: int, code: str) -> None:
    assert res.status_code == status, res.text
    body = res.json()
    assert set(body) == {"error", "message", "requestId"} and body["error"] == code and body["requestId"]


# ---- reads ---------------------------------------------------------------------------------------------------------------
def test_claim_documents_pages_timeline_and_missing_records_match_types_ts(client, case):
    claim = client.get(f"/api/claims/{case.claim}").json()
    shape("Claim", claim)
    assert claim["latestRunId"] is None and claim["pagesTotal"] == 6
    for b in claim["batches"]:
        shape("Batch", b)
    assert claim["batches"][0]["pdfUrl"] == f"/api/batches/{case.b1}/pdf" and claim["batches"][1]["pdfUrl"] == ""

    docs = client.get(f"/api/claims/{case.claim}/documents").json()
    assert [d["firstPage"] for d in docs] == [1, 2, 4]
    shape("DocumentInfo", docs[0])

    page = client.get(f"/api/claims/{case.claim}/pages/2").json()
    shape("PageInfo", page)
    assert page["text"].startswith("PR-2. Follow-up") and page["batchId"] == case.b1

    timeline = client.get(f"/api/claims/{case.claim}/timeline").json()
    assert [e["page"] for e in timeline] == [1, 2]
    shape("TimelineEvent", timeline[0])
    assert client.get(f"/api/claims/{case.claim}/timeline", params={"eventType": "imaging"}).json() == []
    assert len(client.get(f"/api/claims/{case.claim}/timeline",
                          params={"docType": "pr2", "provider": "Ann Lee, MD", "includeSummarized": "true"}).json()) == 2

    [missing] = client.get(f"/api/claims/{case.claim}/missing-records").json()
    shape("MissingRecord", missing)
    assert missing["resolvedBy"] == {"documentId": f"{case.claim}_d4", "page": 4, "batchId": case.b2}

    batch = client.get(f"/api/batches/{case.b2}").json()
    shape("Batch", batch)
    assert client.get("/api/evals/runs").json() == []


@pytest.mark.parametrize("path", ["/api/claims/nope", "/api/claims/nope/documents", "/api/claims/nope/timeline",
                                  "/api/claims/nope/missing-records", "/api/runs/nope", "/api/runs/nope/steps",
                                  "/api/runs/nope/findings", "/api/batches/nope", "/api/batches/nope/pdf",
                                  "/api/evals/runs/1", "/api/evals/runs/x", "/api/no/such/route"])
def test_unknown_ids_are_404_with_the_error_shape(client, path):
    error_shape(client.get(path), 404, "not_found")


def test_unknown_page_and_foreign_batch_are_404(client, case):
    error_shape(client.get(f"/api/claims/{case.claim}/pages/99"), 404, "not_found")
    error_shape(client.get(f"/api/claims/{case.claim}/changes", params={"batch": "bat_other"}), 404, "not_found")
    error_shape(client.get(f"/api/claims/{case.claim}/changes"), 422, "invalid_request")


# ---- runs, steps, findings ---------------------------------------------------------------------------------------------
def test_rule_run_records_steps_and_findings(client, case):
    res = client.post(f"/api/claims/{case.claim}/runs", json={"batchId": case.b1})
    assert res.status_code == 202
    started = res.json()
    shape("Run", started, extra={"runId"})
    run_id = started["runId"]
    assert started["id"] == run_id and started["status"] == "running"

    run = client.get(f"/api/runs/{run_id}").json()
    shape("Run", run)
    assert run["status"] == "done" and run["tokens"] == 0 and run["costUsd"] == 0

    steps = client.get(f"/api/runs/{run_id}/steps").json()
    assert [s["seq"] for s in steps] == list(range(1, 10))
    assert steps[0]["tool"] == "treatment_gaps" and steps[-1]["tool"] == "resolve_findings"
    shape("AgentStep", steps[0])
    assert [s["seq"] for s in client.get(f"/api/runs/{run_id}/steps", params={"after": 6}).json()] == [7, 8, 9]

    found = client.get(f"/api/runs/{run_id}/findings").json()
    assert sorted(f["kind"] for f in found) == ["missing_record", "treatment_gap"]  # MRI missing as of b1
    for f in found:
        shape("Finding", f)
        shape("Citation", f["citations"][0])
        assert f["batchId"] == case.b1 and f["verified"]
    assert [f["kind"] for f in client.get(f"/api/runs/{run_id}/findings", params={"kind": "treatment_gap"}).json()] == [
        "treatment_gap"]

    changes = client.get(f"/api/claims/{case.claim}/changes", params={"batch": case.b1}).json()
    shape("Changes", changes)
    assert sorted(changes["new"]) == sorted(f["id"] for f in found)
    assert client.get(f"/api/claims/{case.claim}").json()["latestRunId"] == run_id

    # The whole claim next; then b1 again is out of order.
    whole = client.post(f"/api/claims/{case.claim}/runs", json={}).json()["runId"]
    assert client.get(f"/api/claims/{case.claim}").json()["latestRunId"] == whole
    error_shape(client.post(f"/api/claims/{case.claim}/runs", json={"batchId": case.b1}), 409, "batch_order")


def test_run_errors(client, case, monkeypatch):
    error_shape(client.post("/api/claims/nope/runs", json={}), 404, "not_found")
    error_shape(client.post(f"/api/claims/{case.claim}/runs", json={"batchId": "bat_other"}), 404, "not_found")
    monkeypatch.setattr(config, "RUN_MODE", "something-else")
    error_shape(client.post(f"/api/claims/{case.claim}/runs", json={}), 501, "not_implemented")


def test_a_failing_run_is_marked_failed(client, case, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr("firstpass.rules.run.run_rules_in", boom)
    run_id = client.post(f"/api/claims/{case.claim}/runs", json={}).json()["runId"]
    assert client.get(f"/api/runs/{run_id}").json()["status"] == "failed"


# ---- review ------------------------------------------------------------------------------------------------------------
def test_review_flow(client, case):
    run_id = client.post(f"/api/claims/{case.claim}/runs", json={}).json()["runId"]
    [gap] = client.get(f"/api/runs/{run_id}/findings", params={"kind": "treatment_gap"}).json()
    url = f"/api/findings/{gap['id']}/review"

    error_shape(client.post(url, json={"decision": "rejected"}), 400, "invalid_review")       # reason required
    error_shape(client.post(url, json={"decision": "maybe"}), 422, "invalid_request")
    error_shape(client.post("/api/findings/nope/review", json={"decision": "accepted"}), 404, "not_found")

    res = client.post(url, json={"decision": "accepted", "note": "agreed"}, headers={"X-Reviewer": "pat"})
    assert res.status_code == 204 and res.content == b""
    [after] = client.get(f"/api/runs/{run_id}/findings", params={"kind": "treatment_gap"}).json()
    assert after["status"] == "accepted"
    with db.tx() as c:
        audit = c.execute("SELECT actor FROM audit_log WHERE target_id = %s AND action = 'finding.accepted'",
                          (gap["id"],)).fetchone()
        task = c.execute("SELECT 1 FROM tasks WHERE finding_id = %s", (gap["id"],)).fetchone()
    assert audit["actor"] == "pat" and task


def test_access_code_guards_post_routes(client, case, monkeypatch):
    monkeypatch.setattr(config, "ACCESS_CODE", "letmein")
    error_shape(client.post(f"/api/claims/{case.claim}/runs", json={}), 401, "access_code_required")
    error_shape(client.post(f"/api/claims/{case.claim}/runs", json={}, headers={"X-Access-Code": "wrong"}), 401,
                "access_code_required")
    assert client.post(f"/api/claims/{case.claim}/runs", json={}, headers={"X-Access-Code": "letmein"}).status_code == 202
    assert client.get(f"/api/claims/{case.claim}").status_code == 200  # reads stay open


# ---- batches -----------------------------------------------------------------------------------------------------------
def test_batch_pdf_streams_and_missing_pdf_is_404(client, case):
    res = client.get(f"/api/batches/{case.b1}/pdf")
    assert res.status_code == 200 and res.content == PDF
    assert res.headers["content-type"] == "application/pdf"
    error_shape(client.get(f"/api/batches/{case.b2}/pdf"), 404, "not_found")


def test_upload_and_ingest_are_501(client, case):
    error_shape(client.post(f"/api/claims/{case.claim}/batches/upload-url", json={"filename": "x.pdf"}), 501,
                "not_implemented")
    error_shape(client.put(f"/api/batches/{case.b2}/file", content=PDF), 501, "not_implemented")
    error_shape(client.post(f"/api/batches/{case.b2}/ingest"), 501, "not_implemented")


def test_health_degrades_without_database(monkeypatch):
    def fail(*a, **k):
        raise OSError("no db")
    monkeypatch.setattr(db, "connect", fail)
    body = TestClient(main.app).get("/api/health").json()
    assert body["status"] == "degraded"
    assert body["checks"]["database"] == "unavailable"
    assert "no db" not in str(body)  # no internals leak to the client


def test_cors_allows_the_dev_frontend(client):
    res = client.options("/api/claims/x", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"})
    assert res.headers["access-control-allow-origin"] == "http://localhost:3000"
    res = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in res.headers
