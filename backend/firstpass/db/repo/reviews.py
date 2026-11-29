from psycopg import Connection
from psycopg.types.json import Jsonb

from . import audit

REASONS = {"wrong_date", "not_supported", "duplicate", "not_relevant", "other"}


class ReviewError(ValueError):
    """The review is not allowed (unknown finding, missing reason, or accepting an unverified finding)."""


def review_finding(conn: Connection, finding_id: str, decision: str, reason: str | None, note: str | None,
                   reviewer: str) -> dict:
    """Accept or reject a finding, all in one transaction (REV-1 to REV-4, WL-1):
    the review row, the new status, an audit row, a task on accept, and a regression eval case on reject."""
    if decision not in ("accepted", "rejected"):
        raise ReviewError(f"decision must be accepted or rejected, not {decision!r}")
    if decision == "rejected":
        if reason not in REASONS:
            raise ReviewError(f"a rejection needs a reason: one of {sorted(REASONS)}")
        if reason == "other" and not (note or "").strip():
            raise ReviewError("a rejection for 'other' needs a note")
    with conn.transaction():
        f = conn.execute("SELECT * FROM findings WHERE id = %s FOR UPDATE", (finding_id,)).fetchone()
        if not f:
            raise ReviewError(f"finding {finding_id} not found")
        if decision == "accepted" and (not f["verified"] or f["status"] == "unverified"):
            raise ReviewError("an unverified finding cannot be accepted; check the cited page or reject it")
        review_id = conn.execute(
            "INSERT INTO reviews (finding_id, decision, reason, note, reviewer) VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (finding_id, decision, reason, note, reviewer)).fetchone()["id"]
        conn.execute("UPDATE findings SET status = %s WHERE id = %s", (decision, finding_id))
        out: dict = {"review_id": review_id, "task_id": None, "eval_case_id": None}
        if decision == "accepted":
            out["task_id"] = conn.execute(
                "INSERT INTO tasks (finding_id, claim_id, action) VALUES (%s, %s, %s) RETURNING id",
                (finding_id, f["claim_id"], f["suggested_action"] or f["title"])).fetchone()["id"]
        else:
            expected = {"finding_id": finding_id, "kind": f["kind"], "fingerprint": f["fingerprint"], "title": f["title"],
                        "citations": f["citations"], "decision": "rejected", "reason": reason, "note": note}
            out["eval_case_id"] = conn.execute(
                "INSERT INTO eval_cases (source, claim_ref, expected) VALUES ('review', %s, %s) RETURNING id",
                (f["claim_id"], Jsonb(expected))).fetchone()["id"]
        audit.log(conn, f["claim_id"], reviewer, f"finding.{decision}", "finding", finding_id,
                  {"reason": reason, "note": note, "previous_status": f["status"], **{k: v for k, v in out.items() if v}})
        return out
