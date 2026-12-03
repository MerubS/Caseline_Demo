"""Repeat review across two batches (INC-1 to INC-4), with a fake model that finishes at once unless scripted."""
import uuid
from datetime import date

import pytest
from test_agent import FakeBedrock, reply

from firstpass import bedrock, config, db
from firstpass.agent import run_review
from firstpass.db.repo import batches, changes, claims, documents, events, findings, pages, refs, reviews
from firstpass.ocr import PageText

DOI = date(2026, 2, 9)
VISIT1 = "Seen today for low back pain radiating to the left leg after the work injury."
VISIT2 = "Follow-up visit for low back pain after a long period without treatment."
MRI_REF = "MRI of the lumbar spine dated 03/14/2026 from Cedar Point Imaging was reviewed today."
XRAY_REF = "Lumbar X-rays obtained 02/10/2026 at Cedar Point Imaging were read as normal."
PRIOR1 = "Low back pain for three days after moving furniture at home, treated with rest."
PRIOR2 = "Intermittent low back pain that flares with heavy lifting, managed with ibuprofen."
QME_REF = "Records reviewed include the physical therapy evaluation dated 03/03/2026 from Larkspur Therapy."
MRI_TEXT = "MRI lumbar spine. Impression: L4-5 disc protrusion contacting the left L5 nerve root."
# (batch, doc_type, document date, author, text)
PAGES = [
    (1, "pr2", date(2026, 2, 19), "Ann Lee, MD", f"PR-2 progress report. {VISIT1} {MRI_REF} {XRAY_REF}"),
    (1, "pr2", date(2026, 6, 19), "Ann Lee, MD", f"PR-2 progress report. {VISIT2}"),
    (1, "office_visit", date(2019, 6, 12), "Family Clinic", f"Office visit. {PRIOR1}"),
    (2, "imaging_report", date(2026, 3, 14), "Cedar Point Imaging", MRI_TEXT),
    (2, "office_visit", date(2021, 11, 3), "Family Clinic", f"Office visit. {PRIOR2}"),
    (2, "qme_report", date(2026, 7, 20), "Panel QME", f"Qualified medical evaluation. {QME_REF}"),
]


@pytest.fixture
def case(db_url, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", db_url)
    db.close_pool()
    with db.tx() as c:
        cid = claims.create_claim(c, id=f"clm_{uuid.uuid4().hex[:8]}", title="Test v. Repeat", claimant="A. Test",
                                  claim_number="T-7", adj_number="ADJ7", injury_date=DOI, body_parts=["lumbar spine"])
        b1 = batches.create_batch(c, claim_id=cid, label="b1", first_page=1, last_page=3)
        b2 = batches.create_batch(c, claim_id=cid, label="b2", first_page=4, last_page=6)
        for bid, first, rows in ((b1, 1, PAGES[:3]), (b2, 4, PAGES[3:])):
            pages.insert_pages(c, bid, [PageText(i, r[4], "text_layer", None, []) for i, r in enumerate(rows)], first)
        for n, (b, doc_type, d, author, _) in enumerate(PAGES, start=1):
            documents.insert_document(c, claim_id=cid, batch_id=b1 if b == 1 else b2, doc_type=doc_type, author=author,
                                      doc_date=d, first_page=n, last_page=n, id=f"{cid}_d{n}")
            documents.assign_pages_to_document(c, f"{cid}_d{n}")
        events.insert_events(c, cid, [
            {"page": 1, "service_date": date(2026, 2, 19), "event_type": "visit", "summary": "s", "quote": VISIT1},
            {"page": 2, "service_date": date(2026, 6, 19), "event_type": "visit", "summary": "s", "quote": VISIT2},
            {"page": 3, "service_date": date(2019, 6, 12), "event_type": "visit", "body_part": "low back", "summary": "s",
             "quote": PRIOR1},
            {"page": 5, "service_date": date(2021, 11, 3), "event_type": "visit", "body_part": "low back", "summary": "s",
             "quote": PRIOR2}])
        mri, _xray, _qme = refs.insert_refs(c, cid, [
            {"page": 1, "ref_type": "imaging_report", "ref_date": date(2026, 3, 14), "ref_provider": "Cedar Point Imaging",
             "quote": MRI_REF},
            {"page": 1, "ref_type": "imaging_report", "ref_date": date(2026, 2, 10), "ref_provider": "Cedar Point Imaging",
             "quote": XRAY_REF},
            {"page": 6, "ref_type": "pt_note", "ref_date": date(2026, 3, 3), "ref_provider": "Larkspur Therapy",
             "quote": QME_REF}])
        refs.set_ref_match(c, mri, f"{cid}_d4")   # the MRI arrives with batch 2
    yield cid, b1, b2
    bedrock.set_client(None)
    db.close_pool()


def review(cid: str, batch_id: str, script=()) -> tuple[str, FakeBedrock]:
    fake = FakeBedrock(list(script))
    bedrock.set_client(fake)
    return run_review(cid, batch_id), fake


def rows(cid: str) -> list[dict]:
    with db.tx() as c:
        return c.execute("SELECT * FROM findings WHERE claim_id = %s ORDER BY created_at", (cid,)).fetchall()


def one(cid: str, title_part: str) -> dict:
    [f] = [r for r in rows(cid) if title_part in r["title"] and not any(n["supersedes_id"] == r["id"] for n in rows(cid))]
    return f


def test_second_batch_resolves_updates_and_does_not_re_raise_reviewed_findings(case):
    cid, b1, b2 = case
    review(cid, b1)
    first = {r["title"]: r for r in rows(cid)}
    assert len(first) == 4  # treatment gap, the MRI and the X-ray missing, a prior injury candidate
    gap, xray, mri = one(cid, "Treatment gap"), one(cid, "02/10/2026"), one(cid, "03/14/2026")
    prior = one(cid, "Earlier low back")
    with db.tx() as c:
        reviews.review_finding(c, gap["id"], "accepted", None, None, "tester")
        reviews.review_finding(c, xray["id"], "rejected", "not_relevant", None, "tester")

    run_id, fake = review(cid, b2)
    after = {r["id"]: r for r in rows(cid)}
    # Reviewed findings are not raised again on the same evidence.
    assert [r["kind"] for r in after.values()].count("treatment_gap") == 1 and after[gap["id"]]["status"] == "accepted"
    assert after[xray["id"]]["status"] == "rejected"
    assert sum("02/10/2026" in r["title"] for r in after.values()) == 1
    # The MRI arrived: resolved in batch 2, with the page that resolves it in the audit log.
    assert after[mri["id"]]["status"] == "resolved" and after[mri["id"]]["resolved_batch_id"] == b2
    with db.tx() as c:
        detail = c.execute("SELECT detail FROM audit_log WHERE target_id = %s AND action = 'finding.resolved'",
                           (mri["id"],)).fetchone()["detail"]
    assert detail["evidence_page"] == 4
    # A later prior visit is new evidence: a new finding supersedes the old one.
    [updated] = [r for r in after.values() if r["supersedes_id"] == prior["id"]]
    assert updated["batch_id"] == b2 and {c["page"] for c in updated["citations"]} == {3, 5}
    # The QME's reference to a record not in the file is new in batch 2.
    [new] = [r for r in after.values() if "physical therapy note" in r["title"]]

    with db.tx() as c:
        ch = changes.changes_for_batch(c, cid, b2)
        current = {f.id for f in findings.current_findings(c, cid)}
    assert (ch.new, ch.resolved, ch.updated) == ([new["id"]], [mri["id"]], [updated["id"]])
    assert prior["id"] not in current and updated["id"] in current

    # The agent was told what batch 2 added and what was open before.
    intro = fake.calls[0]["messages"][0]["content"][0]["text"]
    assert "It added:" in intro and "p. 1 imaging_report 2026-03-14 -> now in the file at p. 4" in intro
    digest = intro.split("Claim summary:")[0]
    assert gap["id"] in digest and xray["id"] not in digest   # rejected findings are not open

    with pytest.raises(ValueError, match="batches run in order"):
        review(cid, b1)


def test_pending_finding_with_the_same_evidence_is_kept(case):
    cid, b1, b2 = case
    review(cid, b1)
    gap = one(cid, "Treatment gap")
    review(cid, b2)
    assert one(cid, "Treatment gap")["id"] == gap["id"]   # same pages, still pending: the old one stands


def test_agent_findings_are_resolved_by_the_agent_and_not_re_raised_once_reviewed(case):
    cid, b1, b2 = case
    created = {"kind": "inconsistency", "key": {"topic": "t"}, "title": "Two accounts", "rationale": "r",
               "suggested_action": "a", "citations": [{"page": 1, "quote": VISIT1}]}
    gap_claim = {"kind": "qme_record_gap", "key": {"topic": "records list"}, "title": "Records list incomplete",
                 "rationale": "r", "suggested_action": "a", "citations": [{"page": 2, "quote": VISIT2}]}
    review(cid, b1, [reply(("create_finding", created), ("create_finding", gap_claim))])
    agent_inc, agent_gap = one(cid, "Two accounts"), one(cid, "Records list incomplete")
    assert agent_inc["source"] == "agent"
    with db.tx() as c:
        reviews.review_finding(c, agent_inc["id"], "rejected", "not_supported", None, "tester")

    _, fake = review(cid, b2, [
        reply(("create_finding", created)),
        reply(("resolve_finding", {"id": agent_gap["id"], "reason": "The QME report lists it.",
                                   "citations": [{"page": 6, "quote": QME_REF}]}),
              ("resolve_finding", {"id": one(cid, "Treatment gap")["id"], "reason": "x",
                                   "citations": [{"page": 6, "quote": QME_REF}]})),
    ])
    [again] = [b["toolResult"] for b in fake.calls[1]["messages"][-1]["content"]]
    assert again["status"] == "error" and "not raised again" in again["content"][0]["text"]
    resolved, refused = [b["toolResult"] for b in fake.calls[2]["messages"][-1]["content"]]
    assert resolved["status"] == "success" and refused["status"] == "error"
    after = one(cid, "Records list incomplete")
    assert after["status"] == "resolved" and after["resolved_batch_id"] == b2
    with db.tx() as c:
        assert agent_gap["id"] in changes.changes_for_batch(c, cid, b2).resolved
