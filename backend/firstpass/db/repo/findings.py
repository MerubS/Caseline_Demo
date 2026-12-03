from psycopg import Connection
from psycopg.types.json import Jsonb

from ...schemas import Citation, Finding
from . import new_id

STATUSES = {"pending", "accepted", "rejected", "unverified", "resolved"}


def insert_finding(conn: Connection, *, run_id: str, claim_id: str, batch_id: str | None, kind: str, fingerprint: str,
                   title: str, rationale: str, suggested_action: str, citations: list[dict], verified: bool,
                   supersedes_id: str | None = None, source: str = "rules") -> str:
    """Stores a finding. `citations` are dicts with page, quote, span_start, span_end, verified (and reason when
    unverified). An unverified finding is stored as `unverified` and never shown as fact (CIT-3)."""
    fid = new_id("fnd")
    # clock_timestamp(), not now(): findings created in one transaction still sort in creation order.
    conn.execute(
        """INSERT INTO findings (id, run_id, claim_id, batch_id, kind, fingerprint, title, rationale, suggested_action,
                                 citations, verified, status, supersedes_id, source, created_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, clock_timestamp())""",
        (fid, run_id, claim_id, batch_id, kind, fingerprint, title, rationale, suggested_action, Jsonb(citations),
         verified, "pending" if verified else "unverified", supersedes_id, source))
    return fid


def update_finding(conn: Connection, finding_id: str, *, title: str, rationale: str, suggested_action: str,
                   citations: list[dict], verified: bool, status: str) -> None:
    """Rewrites a finding the review agent confirmed or downgraded. Kind and fingerprint never change."""
    if status not in STATUSES:
        raise ValueError(f"unknown finding status {status!r}")
    conn.execute(
        """UPDATE findings SET title = %s, rationale = %s, suggested_action = %s, citations = %s, verified = %s,
                  status = %s WHERE id = %s""",
        (title, rationale, suggested_action, Jsonb(citations), verified, status, finding_id))


def to_finding(r: dict) -> Finding:
    return Finding(id=r["id"], kind=r["kind"], title=r["title"], rationale=r["rationale"],
                   suggested_action=r["suggested_action"] or "", citations=[Citation.model_validate(c) for c in r["citations"]],
                   verified=r["verified"], status=r["status"], batch_id=r["batch_id"])


def findings_for_run(conn: Connection, run_id: str, kind: str | None = None, status: str | None = None) -> list[Finding]:
    rows = conn.execute(
        """SELECT * FROM findings WHERE run_id = %s AND (%s::text IS NULL OR kind = %s) AND (%s::text IS NULL OR status = %s)
           ORDER BY created_at, id""", (run_id, kind, kind, status, status)).fetchall()
    return [to_finding(r) for r in rows]


def current_findings(conn: Connection, claim_id: str, kind: str | None = None, status: str | None = None) -> list[Finding]:
    """The claim's findings that no later finding supersedes, oldest first, from every run so far."""
    rows = conn.execute(
        """SELECT * FROM findings f WHERE f.claim_id = %(c)s
             AND NOT EXISTS (SELECT 1 FROM findings n WHERE n.supersedes_id = f.id)
             AND (%(k)s::text IS NULL OR f.kind = %(k)s) AND (%(s)s::text IS NULL OR f.status = %(s)s)
           ORDER BY f.created_at, f.id""", {"c": claim_id, "k": kind, "s": status}).fetchall()
    return [to_finding(r) for r in rows]


def get_finding(conn: Connection, finding_id: str) -> dict | None:
    return conn.execute("SELECT * FROM findings WHERE id = %s", (finding_id,)).fetchone()


def latest_by_fingerprint(conn: Connection, claim_id: str, fingerprint: str) -> dict | None:
    """The newest finding with this fingerprint (INC-4), to match findings across runs."""
    return conn.execute(
        "SELECT * FROM findings WHERE claim_id = %s AND fingerprint = %s ORDER BY created_at DESC, id DESC LIMIT 1",
        (claim_id, fingerprint)).fetchone()


def set_status(conn: Connection, finding_id: str, status: str, resolved_batch_id: str | None = None) -> None:
    """Sets the status. Resolving records the batch whose records resolved it (for What changed)."""
    if status not in STATUSES:
        raise ValueError(f"unknown finding status {status!r}")
    conn.execute(
        """UPDATE findings SET status = %s,
                  resolved_batch_id = CASE WHEN %s = 'resolved' THEN %s ELSE resolved_batch_id END
           WHERE id = %s""", (status, status, resolved_batch_id, finding_id))


def supersede(conn: Connection, old_id: str, new_id_: str) -> None:
    """Marks `new_id_` as the updated version of `old_id` (INC-3: shown as updated, with the new citation)."""
    conn.execute("UPDATE findings SET supersedes_id = %s WHERE id = %s", (old_id, new_id_))
