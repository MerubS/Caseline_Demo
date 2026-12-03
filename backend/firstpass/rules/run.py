"""Runs the rule checks for a claim and stores the results as findings (AGT-4, AGT-9, INC-4)."""
import logging
import time

from psycopg import Connection

from .. import citations, db
from ..db.repo import audit, documents, events, findings, pages, refs, runs
from .checks import CHECKS, Candidate, ClaimData, fingerprint

log = logging.getLogger(__name__)

RULES_VERSION = "v1"
# A finding already raised with this fingerprint is not raised again, whatever its review state. Only a resolved
# finding that comes back is raised anew.
KEEP_STATUSES = {"pending", "unverified", "accepted", "rejected"}


def load(conn: Connection, claim_id: str, batch_id: str | None = None) -> ClaimData:
    """The claim's rows as of `batch_id` (pages up to that batch's last page), or everything."""
    claim = conn.execute("SELECT injury_date, body_parts FROM claims WHERE id = %s", (claim_id,)).fetchone()
    if claim is None:
        raise LookupError(f"claim {claim_id} not found")
    through = None
    if batch_id:
        row = conn.execute("SELECT last_page FROM batches WHERE id = %s AND claim_id = %s", (batch_id, claim_id)).fetchone()
        if row is None:
            raise LookupError(f"batch {batch_id} not found for claim {claim_id}")
        through = row["last_page"]
    return ClaimData(injury_date=claim["injury_date"], body_parts=list(claim["body_parts"] or []),
                     events=events.events_for_rules(conn, claim_id, through), refs=refs.refs_for_rules(conn, claim_id, through),
                     documents=documents.documents_for_rules(conn, claim_id, through))


def _verify(conn: Connection, claim_id: str, cites: list[dict], texts: dict[int, str]) -> list[dict]:
    out = []
    for c in cites:
        if c["page"] not in texts:
            p = pages.get_page(conn, claim_id, c["page"])
            texts[c["page"]] = p.text if p else ""
        v = citations.verify(c["quote"], texts[c["page"]])
        out.append({"page": c["page"], "quote": c["quote"], "span_start": v.start, "span_end": v.end,
                    "verified": v.verified, **({} if v.verified else {"reason": v.reason})})
    return out


def store(conn: Connection, claim_id: str, batch_id: str | None, run_id: str, cands: list[Candidate]) -> list[dict]:
    """Verifies and inserts each candidate. Returns one row per candidate for reporting: the finding id, or the
    existing finding it matched."""
    texts: dict[int, str] = {}
    out = []
    for c in cands:
        fp = fingerprint(c.kind, c.key)
        prev = findings.latest_by_fingerprint(conn, claim_id, fp)
        title = ("Check: " if c.confidence == "needs_judgment" else "") + c.title
        row = {"kind": str(c.kind), "title": title, "pages": sorted({x["page"] for x in c.citations}), "fingerprint": fp}
        if prev and prev["status"] in KEEP_STATUSES:
            out.append({**row, "title": prev["title"], "finding_id": prev["id"], "verified": prev["verified"],
                        "stored": f"existing ({prev['status']})"})
            continue
        cites = _verify(conn, claim_id, c.citations, texts)
        verified = all(x["verified"] for x in cites)
        fid = findings.insert_finding(conn, run_id=run_id, claim_id=claim_id, batch_id=batch_id, kind=str(c.kind),
                                      fingerprint=fp, title=title, rationale=c.rationale,
                                      suggested_action=c.suggested_action, citations=cites, verified=verified)
        audit.log(conn, claim_id, "rules", "finding.created", "finding", fid,
                  {"run_id": run_id, "kind": str(c.kind), "fingerprint": fp, "verified": verified})
        out.append({**row, "finding_id": fid, "verified": verified, "stored": "new"})
    return out


def run_rules_in(conn: Connection, claim_id: str, batch_id: str | None = None,
                 run_id: str | None = None, finish: bool = True) -> tuple[str, list[dict]]:
    """The work of `run_rules` inside the caller's transaction. Uses `run_id` if given (see `create_rules_run`), else
    creates the run. With finish=False the run stays `running` (a review run continues with the agent). Returns the
    run id and the per-candidate rows."""
    data = load(conn, claim_id, batch_id)
    run_id = run_id or create_rules_run(conn, claim_id, batch_id)
    cands: list[Candidate] = []
    for check in CHECKS:  # one trace step per check (AGT-7)
        t0 = time.perf_counter()
        found = check(data)
        cands += found
        runs.add_step(conn, run_id, check.__name__,
                      {"summary": f"{len(data.events)} events, {len(data.refs)} references"},
                      f"{len(found)} candidate{'' if len(found) == 1 else 's'}", 0, round((time.perf_counter() - t0) * 1000))
    t0 = time.perf_counter()
    rows = store(conn, claim_id, batch_id, run_id, cands)
    created = sum(r["stored"] == "new" for r in rows)
    runs.add_step(conn, run_id, "store_findings", {"summary": f"{len(rows)} candidates"},
                  f"{created} new, {len(rows) - created} already raised", 0, round((time.perf_counter() - t0) * 1000))
    audit.log(conn, claim_id, "rules", "rules.done", "run", run_id,
              {"batch_id": batch_id, "candidates": len(rows), "created": created, "existing": len(rows) - created})
    if finish:
        runs.finish_run(conn, run_id, "done", 0, 0)
    log.info("rules run %s claim %s batch %s: %d candidates, %d new", run_id, claim_id, batch_id, len(rows), created)
    return run_id, rows


def newer_rules_batch(conn: Connection, claim_id: str, batch_id: str) -> str | None:
    """The id of a batch later than `batch_id` that already has a rules run, or None. A run without a batch counts as
    the claim's latest batch."""
    row = conn.execute(
        """SELECT b.id FROM runs r
           JOIN batches b ON b.id = coalesce(r.batch_id, (SELECT l.id FROM batches l WHERE l.claim_id = r.claim_id
                                                          ORDER BY l.first_page DESC NULLS LAST LIMIT 1))
           WHERE r.claim_id = %(c)s AND r.config->>'type' IN ('rules', 'review')
             AND b.first_page > (SELECT first_page FROM batches WHERE id = %(b)s)
           ORDER BY b.first_page DESC LIMIT 1""", {"c": claim_id, "b": batch_id}).fetchone()
    return row["id"] if row else None


def create_rules_run(conn: Connection, claim_id: str, batch_id: str | None) -> str:
    """A `running` rules run, so a caller can return its id before the work starts."""
    return runs.create_run(conn, claim_id, batch_id, {"type": "rules", "rules_version": RULES_VERSION})


def run_rules(claim_id: str, batch_id: str | None = None, run_id: str | None = None) -> str:
    """Runs the checks on the file as of `batch_id` (or all of it) and stores new findings. Batches run in order: a
    run for an earlier batch after a later one sees records missing that the file already has, and raises them again
    as new findings. The CLI and the API refuse that; other callers must not do it.

    With `run_id` (already committed), a failure marks that run `failed` instead of leaving it running."""
    try:
        with db.tx() as conn:
            return run_rules_in(conn, claim_id, batch_id, run_id)[0]
    except Exception:
        if run_id:
            with db.tx() as conn:
                runs.finish_run(conn, run_id, "failed", 0, 0)
        raise
