"""Ingest end to end: fake OCR, fake Bedrock (canned replies driven by marker lines on each page), real Postgres.

Pages carry marker lines the fake model reads:
  TYPE <doc_type> DATE <yyyy-mm-dd> AUTHOR <name> LABEL <label> CONT yes|no      -> classification
  EVENT <type> <date> <provenance> <provider> | <quote>                             -> an event with that quote
  BADEVENT ...                                                                      -> an event whose quote is invented
  REF <type> <date> <provider> | <quote>                                            -> a document reference
Underscores in names and labels stand for spaces.
"""
import io
import json
import re

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

from firstpass import bedrock, config, db
from firstpass.db.repo import batches, claims
from firstpass.ingest import IngestError, SyncRunner, ingest_batch
from firstpass.ocr import FakeOcr, OcrLine

P1 = ["PRIMARY TREATING PHYSICIAN'S PROGRESS REPORT",
      "TYPE pr2 DATE 2026-04-02 AUTHOR Jane_Roe,_MD LABEL Page_1_of_2 CONT no",
      "EVENT visit 2026-04-02 direct Jane_Roe,_MD | Patient reports increased pain with prolonged standing at work today.",
      "REF imaging_report 2026-03-14 Valley_Imaging | MRI of the lumbar spine dated 03/14/2026 from Valley Imaging was reviewed.",
      "Signed by the treating physician."]
P2 = ["PROGRESS REPORT CONTINUED",
      "TYPE pr2 DATE 2026-04-02 AUTHOR Jane_Roe,_MD LABEL Page_2_of_2 CONT yes",
      "EVENT work_status 2026-04-02 direct Jane_Roe,_MD | Work status: temporarily totally disabled until the next visit in four weeks.",
      "BADEVENT visit 2026-04-02 direct Jane_Roe,_MD | placeholder"]
P4 = ["PHYSICAL THERAPY DAILY NOTE",
      "TYPE pt_note DATE 2026-04-07 AUTHOR Pat_Therapist,_DPT LABEL Page_1_of_1 CONT no",
      "EVENT therapy 2026-04-07 direct Pat_Therapist,_DPT | Visit nine of physical therapy, pain five out of ten, tolerated exercises."]
P5 = ["DECLARATION OF CUSTODIAN OF RECORDS",
      "TYPE custodian_declaration DATE 2026-07-08 AUTHOR Custodian LABEL Page_1_of_1 CONT no",
      "I declare under penalty of perjury that the records produced are true copies."]
P7 = ["MRI LUMBAR SPINE WITHOUT CONTRAST",
      "TYPE imaging_report DATE 2026-03-14 AUTHOR Valley_Imaging LABEL Page_1_of_1 CONT no",
      "EVENT imaging 2026-03-14 direct Valley_Imaging | Impression: disc protrusion at L4-5 contacting the traversing nerve root."]
P8 = ["PANEL QUALIFIED MEDICAL EVALUATION, REVIEW OF RECORDS",
      "TYPE qme_report DATE 2026-07-20 AUTHOR Sam_Evaluator,_MD LABEL Page_1_of_1 CONT no",
      "EVENT visit 2026-04-02 summarized Dr._Jane_Roe | 04/02/2026 progress report by Dr. Roe: placed on temporary total disability."]
INVENTED = "This sentence was invented by the model and does not appear in the record at all."

# OCR text of the rescanned copy of P1: small OCR differences plus the copy service's stamp.
RESCAN_OF_P1 = [line.replace("standing", "standinq").replace("Valley", "VaIley") for line in P1] + [
    "PRODUCED BY CUSTODIAN 07/08/2026"]
GRAY_FAIL, GRAY_RESCAN = 50, 120


def typed(lines: list[str]) -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf)
    y = 760
    for line in lines:
        c.setFont("Helvetica", 7)
        c.drawString(30, y, line)
        y -= 12
    c.showPage()
    c.save()
    return buf.getvalue()


def image(gray: int) -> bytes:
    buf = io.BytesIO()
    Image.new("L", (425, 550), gray).save(buf, "PDF", resolution=50)
    return buf.getvalue()


def join(*parts: bytes) -> bytes:
    w = PdfWriter()
    for p in parts:
        for page in PdfReader(io.BytesIO(p)).pages:
            w.add_page(page)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


B1 = join(typed(P1), typed(P2), image(GRAY_FAIL), typed(P4))
B2 = join(typed(P5), image(GRAY_RESCAN), typed(P7), typed(P8))


def fake_ocr(png: bytes) -> list[OcrLine]:
    gray = Image.open(io.BytesIO(png)).getpixel((5, 5))
    if gray == GRAY_FAIL:
        raise RuntimeError("unreadable")
    return [OcrLine(t, 0.88, (0.05, 0.05 + i * 0.02, 0.9, 0.015)) for i, t in enumerate(RESCAN_OF_P1)]


def _name(s: str) -> str | None:
    return None if s == "-" else s.replace("_", " ")


class FakeBedrock:
    """Answers classification and extraction from the marker lines, and returns small embeddings."""

    def __init__(self) -> None:
        self.calls = {"classify": 0, "extract": 0, "embed": 0}

    def converse(self, **kw):
        tool = kw["toolConfig"]["tools"][0]["toolSpec"]["name"]
        text = kw["messages"][0]["content"][0]["text"]
        if tool == "record_page_class":
            self.calls["classify"] += 1
            m = re.search(r"TYPE (\S+) DATE (\S+) AUTHOR (\S+) LABEL (\S+) CONT (\w+)", text)
            data = ({"doc_type": m[1], "doc_date": m[2], "author": _name(m[3]), "page_label": _name(m[4]),
                     "continues_previous": m[5] == "yes", "confidence": 0.95} if m
                    else {"doc_type": "other", "continues_previous": False, "confidence": 0.2})
        else:
            self.calls["extract"] += 1
            data = {"events": [], "references": []}
            for n, body in re.findall(r"=== PAGE (\d+) ===\n(.*?)(?=\n=== PAGE |\Z)", text, re.S):
                for kind, fields, quote in re.findall(r"^(EVENT|BADEVENT|REF) (.*?) \| (.*)$", body, re.M):
                    f = fields.split()
                    if kind == "REF":
                        data["references"].append({"page": int(n), "ref_type": f[0], "ref_date": f[1],
                                                   "ref_provider": _name(f[2]), "quote": quote.strip()})
                    else:
                        data["events"].append({"page": int(n), "event_type": f[0], "service_date": f[1], "provenance": f[2],
                                               "provider": _name(f[3]), "summary": f"{f[0]} event",
                                               "quote": INVENTED if kind == "BADEVENT" else quote.strip()})
        return {"output": {"message": {"role": "assistant", "content": [
            {"toolUse": {"toolUseId": "t", "name": tool, "input": data}}]}},
            "stopReason": "tool_use", "usage": {"inputTokens": 50, "outputTokens": 10}}

    def invoke_model(self, **kw):
        self.calls["embed"] += 1
        vec = [0.0] * 1024
        vec[len(json.loads(kw["body"])["inputText"]) % 1024] = 1.0
        return {"body": io.BytesIO(json.dumps({"embedding": vec, "inputTextTokenCount": 7}).encode())}


@pytest.fixture
def env(db_url, monkeypatch):
    """Pipeline writes through db.tx(): point the pool at the test schema; fake models; a fresh claim."""
    monkeypatch.setattr(config, "DATABASE_URL", db_url)
    monkeypatch.setattr(config, "CLASSIFY_WORKERS", 2)
    db.close_pool()
    fake = FakeBedrock()
    bedrock.set_client(fake)
    with db.tx() as c:
        cid = claims.create_claim(c, title="Test v. Test", claimant="A. Person", claim_number="T-1", adj_number="ADJ1",
                                  injury_date=None, body_parts=["lumbar spine"])
        b1 = batches.create_batch(c, claim_id=cid, label="first")
        b2 = batches.create_batch(c, claim_id=cid, label="second")
    yield cid, b1, b2, fake
    bedrock.set_client(None)
    db.close_pool()


def run(cid, bid, pdf, **kw):
    return ingest_batch(cid, bid, pdf, ocr_provider=FakeOcr(fake_ocr), **kw)


def q(sql: str, *params):
    with db.tx() as c:
        return c.execute(sql, params).fetchall()


def test_two_batches_end_to_end(env):
    cid, b1, b2, fake = env
    s1 = run(cid, b1, B1)
    assert s1["pages"] == {"total": 4, "text_layer": 3, "ocr": 0, "failed": 1}
    assert s1["documents"] == {"total": 2, "duplicates": 0, "by_type": {"pr2": 1, "pt_note": 1}}
    assert s1["events"]["total"] == 4 and s1["events"]["verified"] == 3 and s1["events"]["unverified"] == 1
    assert s1["references"] == {"total": 1, "verified": 1, "unverified": 0, "matched": 0, "unmatched": 1}
    assert set(s1["seconds"]) == {"validate", "text", "duplicates", "classify", "extract", "link", "embed"}
    assert s1["models"][config.EXTRACT_MODEL_ID]["calls"] == 2 and s1["prompt_versions"] == ["classify_v1", "extract_v1"]
    assert s1["chunks"]["total"] == 3 and s1["chunks"]["embedded"] == 3

    s2 = run(cid, b2, B2)
    assert (s2["first_page"], s2["last_page"]) == (5, 8)
    assert s2["pages"] == {"total": 4, "text_layer": 3, "ocr": 1, "failed": 0}
    assert s2["documents"]["total"] == 4 and s2["documents"]["duplicates"] == 1
    docs = q("SELECT doc_type, first_page, last_page, duplicate_of_document_id FROM documents WHERE claim_id = %s ORDER BY first_page", cid)
    assert [(d["doc_type"], d["first_page"], d["last_page"]) for d in docs] == [
        ("pr2", 1, 2), ("pt_note", 4, 4), ("custodian_declaration", 5, 5), ("pr2", 6, 6), ("imaging_report", 7, 7),
        ("qme_report", 8, 8)]
    pr2 = q("SELECT id FROM documents WHERE claim_id = %s AND first_page = 1", cid)[0]["id"]
    assert docs[3]["duplicate_of_document_id"] == pr2
    for bid, total in ((b1, 4), (b2, 4)):
        b = q("SELECT status, stage, pages_total, pages_done, pages_failed FROM batches WHERE id = %s", bid)[0]
        assert b["status"] == "done" and b["stage"] is None
        assert b["pages_done"] + b["pages_failed"] == b["pages_total"] == total  # 7. progress adds up
    assert [r["action"] for r in q("SELECT action FROM audit_log WHERE claim_id = %s ORDER BY id", cid)] == [
        "ingest.start", "ingest.done", "ingest.start", "ingest.done"]


def test_rescanned_duplicate_is_detected_and_not_extracted(env):
    cid, b1, b2, fake = env
    run(cid, b1, B1)
    s2 = run(cid, b2, B2)
    assert [(d["page"], d["duplicate_of"], d["match"]) for d in s2["duplicates"]] == [(6, 1, "near")]
    assert q("SELECT duplicate_of FROM pages WHERE id = %s", f"{cid}:p6")[0]["duplicate_of"] == f"{cid}:p1"
    assert q("SELECT count(*) AS n FROM events WHERE page_id = %s", f"{cid}:p6")[0]["n"] == 0
    assert q("SELECT count(*) AS n FROM chunks WHERE page_id = %s", f"{cid}:p6")[0]["n"] == 0
    assert q("SELECT text_source, ocr_conf FROM pages WHERE id = %s", f"{cid}:p6")[0]["text_source"] == "ocr"


def test_failed_ocr_page_is_counted_and_stored_with_a_reason(env):
    cid, b1, _, _ = env
    s1 = run(cid, b1, B1)
    assert s1["failed_pages"] == [{"page": 3, "reason": "ocr error: RuntimeError"}]
    p3 = q("SELECT text_source, failed_reason, document_id FROM pages WHERE id = %s", f"{cid}:p3")[0]
    assert p3["text_source"] == "failed" and p3["failed_reason"] == "ocr error: RuntimeError" and p3["document_id"] is None
    with db.tx() as c:
        assert [f.page for f in batches.get_batch(c, b1).failed_pages] == [3]


def test_reference_resolves_after_the_later_batch(env):
    cid, b1, b2, _ = env
    run(cid, b1, B1)
    ref = q("SELECT matched_document_id, matched_page FROM doc_refs WHERE claim_id = %s", cid)
    assert ref == [{"matched_document_id": None, "matched_page": None}]
    s2 = run(cid, b2, B2)
    ref = q("SELECT r.matched_page, d.doc_type FROM doc_refs r JOIN documents d ON d.id = r.matched_document_id WHERE r.claim_id = %s", cid)
    assert ref == [{"matched_page": 7, "doc_type": "imaging_report"}]
    assert s2["claim"]["references_matched"] == 1 and s2["claim"]["references_unmatched"] == 0


def test_summary_in_batch_2_links_to_its_batch_1_original(env):
    cid, b1, b2, _ = env
    run(cid, b1, B1)
    run(cid, b2, B2)
    rows = q("""SELECT s.provenance, o.page_id AS original_page FROM events s JOIN events o ON o.id = s.original_event_id
                WHERE s.claim_id = %s""", cid)
    assert rows == [{"provenance": "summarized", "original_page": f"{cid}:p1"}]


def test_rerun_is_a_noop_and_force_rebuilds_without_duplicates(env):
    cid, b1, b2, fake = env
    first = run(cid, b1, B1)
    run(cid, b2, B2)

    def counts():
        return q("""SELECT (SELECT count(*) FROM pages WHERE claim_id = %s) AS pages,
                           (SELECT count(*) FROM documents WHERE claim_id = %s) AS docs,
                           (SELECT count(*) FROM events WHERE claim_id = %s) AS events,
                           (SELECT count(*) FROM doc_refs WHERE claim_id = %s) AS refs,
                           (SELECT count(*) FROM chunks WHERE claim_id = %s) AS chunks""", cid, cid, cid, cid, cid)[0]

    before, calls = counts(), dict(fake.calls)
    assert run(cid, b1, B1) == first and fake.calls == calls  # done: no-op, no model calls
    SyncRunner(ocr_provider=FakeOcr(fake_ocr), force=True).start(cid, b1, B1)
    assert counts() == before and fake.calls["extract"] > calls["extract"]
    # Links from batch 2 into the rebuilt batch 1 come back.
    assert q("SELECT duplicate_of FROM pages WHERE id = %s", f"{cid}:p6")[0]["duplicate_of"] == f"{cid}:p1"
    assert q("SELECT matched_page FROM doc_refs WHERE claim_id = %s", cid)[0]["matched_page"] == 7
    assert q("SELECT count(*) AS n FROM events WHERE claim_id = %s AND original_event_id IS NOT NULL", cid)[0]["n"] == 1


def test_unverified_extractions_are_stored_with_their_reason(env):
    cid, b1, _, _ = env
    run(cid, b1, B1)
    bad = q("SELECT verified, verify_reason, page_id FROM events WHERE claim_id = %s AND quote = %s", cid, INVENTED)
    assert len(bad) == 1 and bad[0]["verified"] is False and "below" in bad[0]["verify_reason"]
    assert bad[0]["page_id"] == f"{cid}:p2"  # kept on the page the model named
    ok = q("SELECT verified, span_start, span_end FROM events WHERE claim_id = %s AND event_type = 'therapy'", cid)[0]
    assert ok["verified"] and ok["span_end"] > ok["span_start"]


def test_rejects_files_that_are_not_pdfs(env):
    cid, b1, _, _ = env
    with pytest.raises(IngestError, match="not a PDF"):
        run(cid, b1, b"hello")
    assert q("SELECT status FROM batches WHERE id = %s", b1)[0]["status"] == "failed"
