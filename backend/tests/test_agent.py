"""Review agent with a fake Bedrock client scripted through tool calls (MOD-4: no paid calls)."""
import uuid
from datetime import date

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

from firstpass import bedrock, config, db, main
from firstpass.agent import SyncRunner, run_review
from firstpass.db.repo import batches, claims, documents, events, pages
from firstpass.ocr import PageText

DOI = date(2026, 2, 9)
LIFT = "I was lifting a heavy box from the floor and felt a sharp pain in my lower back."
SLIP = "The employee stated he slipped on a wet floor near the loading dock and fell on his side."
TTD = "Work status: temporarily totally disabled until the next visit."
MOD = "Patient reports he returned to modified duty at work this week."
PAGES = [("dwc1", None, f"Employee's claim form. How did the injury happen: {LIFT}"),
         ("employer_report", None, f"Employer's report of injury. {SLIP}"),
         ("pr2", date(2026, 3, 1), f"Progress report. Date of examination 03/01/2026. {TTD}"),
         ("pt_note", date(2026, 3, 5), f"Therapy note 03/05/2026. {MOD}"),
         ("qme_report", date(2026, 6, 1), "Records reviewed: claim form; employer's report; progress report of 03/01/2026.")]


class FakeBedrock:
    """Returns scripted Converse responses in order; an entry may be a function of the request (to look up ids)."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def converse(self, **kw):
        self.calls.append({**kw, "messages": list(kw.get("messages", []))})  # the loop keeps appending to its list
        step = self.script.pop(0) if self.script else reply(("finish", {"summary": "done"}))
        if isinstance(step, Exception):
            raise step
        return step(kw) if callable(step) else step


def reply(*uses, inp=100, out=20, cache_read=0):
    content = [{"toolUse": {"toolUseId": f"t{uuid.uuid4().hex[:6]}", "name": n, "input": a}} for n, a in uses]
    return {"output": {"message": {"role": "assistant", "content": content or [{"text": "done"}]}},
            "stopReason": "tool_use" if uses else "end_turn",
            "usage": {"inputTokens": inp, "outputTokens": out, "cacheReadInputTokens": cache_read}}


@pytest.fixture
def env(db_url, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", db_url)
    monkeypatch.setattr(config, "AGENT_MAX_STEPS", 25)
    monkeypatch.setattr(config, "AGENT_MAX_TOKENS", 200_000)
    db.close_pool()
    with db.tx() as c:
        cid = claims.create_claim(c, id=f"clm_{uuid.uuid4().hex[:8]}", title="Test v. Agent", claimant="A. Test",
                                  claim_number="T-9", adj_number="ADJ9", injury_date=DOI, body_parts=["lumbar spine"])
        b1 = batches.create_batch(c, claim_id=cid, label="b1", first_page=1, last_page=len(PAGES))
        pages.insert_pages(c, b1, [PageText(i, t, "text_layer", None, []) for i, (_, _, t) in enumerate(PAGES)], 1)
        for n, (doc_type, d, _) in enumerate(PAGES, start=1):
            documents.insert_document(c, claim_id=cid, batch_id=b1, doc_type=doc_type, author="Ann Lee, MD", doc_date=d,
                                      first_page=n, last_page=n, id=f"{cid}_d{n}")
            documents.assign_pages_to_document(c, f"{cid}_d{n}")
        events.insert_events(c, cid, [
            {"page": 1, "service_date": DOI, "event_type": "injury", "provenance": "reported", "summary": "s", "quote": LIFT},
            {"page": 2, "service_date": DOI, "event_type": "injury", "provenance": "reported", "summary": "s", "quote": SLIP},
            {"page": 3, "service_date": date(2026, 3, 1), "event_type": "work_status", "work_status": "ttd",
             "summary": "s", "quote": TTD},
            {"page": 4, "service_date": date(2026, 3, 5), "event_type": "work_status", "work_status": "modified_duty",
             "provenance": "reported", "summary": "s", "quote": MOD}])
    yield cid
    bedrock.set_client(None)
    db.close_pool()


def q(sql: str, *params):
    with db.tx() as c:
        return c.execute(sql, params).fetchall()


def finding_id(cid: str, kind: str) -> str:
    rows = q("SELECT f.id FROM findings f WHERE f.claim_id = %s AND f.kind = %s ORDER BY f.created_at", cid, kind)
    return rows[0]["id"]


def run(cid: str, script) -> tuple[str, FakeBedrock]:
    fake = FakeBedrock(script)
    bedrock.set_client(fake)
    return run_review(cid), fake


def results_of(fake: FakeBedrock, call: int) -> list[dict]:
    """The tool results the agent sent back in a given model call."""
    return [b["toolResult"] for b in fake.calls[call]["messages"][-1]["content"] if "toolResult" in b]


def test_confirms_downgrades_and_creates_findings_with_gap_free_steps(env):
    cid = env
    run_id, fake = run(cid, [
        reply(("read_page", {"n": 4})),
        lambda kw: reply(("confirm_finding", {
            "id": finding_id(cid, "work_status_conflict"), "title": "Physician says TTD while therapy note reports work",
            "rationale": "The 03/01 report keeps the applicant off work; the 03/05 therapy note records a return to work.",
            "suggested_action": "Ask the treating physician to confirm work status; check wage records.",
            "citations": [{"page": 4, "quote": MOD}]})),
        lambda kw: reply(("mark_unverified", {"id": finding_id(cid, "inconsistency"), "reason": "Accounts agree."})),
        reply(("create_finding", {
            "kind": "inconsistency", "key": {"topic": "description_of_fall"}, "title": "Lifting or a slip and fall",
            "rationale": "The claim form describes lifting; the employer's report describes a slip and fall.",
            "suggested_action": "Depose the applicant on how the injury happened.",
            "citations": [{"page": 1, "quote": LIFT}, {"page": 2, "quote": SLIP}]})),
        reply(("finish", {"summary": "Confirmed one finding, downgraded one, added one."}), cache_read=50),
    ])
    r = q("SELECT status, tokens FROM runs WHERE id = %s", run_id)[0]
    assert r["status"] == "done"
    assert r["tokens"] == 5 * 120 + 50  # cached input counts

    wsc = q("SELECT title, status, citations FROM findings WHERE claim_id = %s AND kind = 'work_status_conflict'", cid)[0]
    assert not wsc["title"].startswith("Check:") and wsc["status"] == "pending" and len(wsc["citations"]) == 2

    incs = q("SELECT title, status, rationale, verified FROM findings WHERE claim_id = %s AND kind = 'inconsistency' "
             "ORDER BY created_at", cid)
    assert incs[0]["title"].startswith("Check:") and incs[0]["status"] == "unverified"
    assert incs[0]["rationale"].startswith("Not confirmed by the review: Accounts agree.")
    assert incs[1]["status"] == "pending" and incs[1]["verified"]

    steps = q("SELECT seq, tool FROM agent_steps WHERE run_id = %s ORDER BY seq", run_id)
    assert [s["seq"] for s in steps] == list(range(1, len(steps) + 1))
    assert steps[0]["tool"] == "treatment_gaps" and steps[8]["tool"] == "resolve_findings"   # rule steps first
    assert [s["tool"] for s in steps[9:]] == ["read_page", "confirm_finding", "mark_unverified", "create_finding", "finish"]
    assert "Claim summary" in fake.calls[0]["messages"][0]["content"][0]["text"]   # AGT-3: summary and open findings
    assert "Check: " in fake.calls[0]["messages"][0]["content"][0]["text"]


def test_fabricated_quote_duplicate_key_and_tool_errors_are_reported_and_the_loop_goes_on(env):
    cid = env
    run_id, fake = run(cid, [
        reply(("create_finding", {
            "kind": "prior_injury", "key": {"body_part": "low back"}, "title": "Earlier back treatment",
            "rationale": "r", "suggested_action": "a",
            "citations": [{"page": 3, "quote": "The applicant treated for low back pain in 2019 at another clinic."}]})),
        reply(("create_finding", {
            "kind": "inconsistency", "key": {"topic": "mechanism_of_injury"}, "title": "Accounts differ",
            "rationale": "r", "suggested_action": "a", "citations": [{"page": 1, "quote": LIFT}]})),
        reply(("read_page", {"n": 999}), ("get_payments", {})),
        reply(("finish", {"summary": "done"})),
    ])
    assert q("SELECT status FROM runs WHERE id = %s", run_id)[0]["status"] == "done"
    fabricated = q("SELECT status, verified FROM findings WHERE claim_id = %s AND kind = 'prior_injury'", cid)[0]
    assert fabricated["status"] == "unverified" and not fabricated["verified"]
    assert "did not verify" in results_of(fake, 1)[0]["content"][0]["text"]

    [dup] = results_of(fake, 2)
    assert dup["status"] == "error" and "already exists" in dup["content"][0]["text"]
    assert len(q("SELECT 1 FROM findings WHERE claim_id = %s AND kind = 'inconsistency'", cid)) == 1

    bad, good = results_of(fake, 3)
    assert bad["status"] == "error" and "page 999 is not in this file" in bad["content"][0]["text"]
    assert good["status"] == "success"


def test_step_limit_ends_the_run_as_limited(env, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MAX_STEPS", 2)
    run_id, _ = run(env, [reply(("read_page", {"n": 1}))] * 5)
    assert q("SELECT status FROM runs WHERE id = %s", run_id)[0]["status"] == "limited"
    assert q("SELECT count(*) AS n FROM agent_steps WHERE run_id = %s AND tool = 'read_page'", run_id)[0]["n"] == 2


def test_token_limit_ends_the_run_as_limited_and_keeps_findings(env, monkeypatch):
    monkeypatch.setattr(config, "AGENT_MAX_TOKENS", 200)
    run_id, fake = run(env, [reply(("read_page", {"n": 1}))] * 5)
    assert q("SELECT status, tokens FROM runs WHERE id = %s", run_id)[0] == {"status": "limited", "tokens": 240}
    assert len(fake.calls) == 2
    assert len(q("SELECT 1 FROM findings WHERE claim_id = %s", env)) == 2   # the rule findings stay


def test_model_failure_fails_the_run_but_keeps_rule_findings(env):
    err = ClientError({"Error": {"Code": "ServiceUnavailableException", "Message": "down"}}, "Converse")
    run_id, _ = run(env, [err])
    assert q("SELECT status FROM runs WHERE id = %s", run_id)[0]["status"] == "failed"
    assert len(q("SELECT 1 FROM findings WHERE claim_id = %s", env)) == 2


def test_rule_findings_computed_from_dates_cannot_be_marked_unverified(env):
    cid = env
    run(cid, [reply(("finish", {"summary": "s"}))])  # the rule checks store their findings
    with db.tx() as c:  # make one look computed (no "Check:" prefix), then try to downgrade it in a second review
        c.execute("UPDATE findings SET title = 'Plain title' WHERE claim_id = %s AND kind = 'work_status_conflict'", (cid,))
    _, fake = run(cid, [lambda kw: reply(("mark_unverified", {"id": finding_id(cid, "work_status_conflict"), "reason": "x"}))])
    [res] = results_of(fake, 1)
    assert res["status"] == "error" and "stays" in res["content"][0]["text"]


def test_api_starts_a_review_run_when_run_mode_is_agent(env, monkeypatch):
    monkeypatch.setattr(config, "RUN_MODE", "agent")
    monkeypatch.setattr(main, "review_runner", SyncRunner())
    bedrock.set_client(FakeBedrock([reply(("get_documents", {})), reply(("finish", {"summary": "s"}))]))
    with TestClient(main.app) as client:
        res = client.post(f"/api/claims/{env}/runs", json={})
        assert res.status_code == 202
        run_id = res.json()["runId"]
        assert client.get(f"/api/runs/{run_id}").json()["status"] == "done"
        tools = [s["tool"] for s in client.get(f"/api/runs/{run_id}/steps").json()]
    assert tools[7:9] == ["store_findings", "resolve_findings"] and tools[9:] == ["get_documents", "finish"]


def test_converse_counts_cached_input_tokens(monkeypatch):
    bedrock.set_client(FakeBedrock([reply(("finish", {"summary": "s"}), inp=10, out=5, cache_read=90)]))
    try:
        r = bedrock.converse("m", "s", [{"role": "user", "content": [{"text": "hi"}]}])
    finally:
        bedrock.set_client(None)
    assert (r.input_tokens, r.output_tokens) == (100, 5)
