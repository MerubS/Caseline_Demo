"""Runs the rule checks for a claim and stores the results as findings (AGT-4, AGT-9, INC-4)."""
import logging
import time

from psycopg import Connection

from .. import citations, db
from ..db.repo import audit, documents, events, findings, pages, refs, runs
from .checks import CHECKS, Candidate, ClaimData, fingerprint

log = logging.getLogger(__name__)

RULES_VERSION = "v1"
REVIEWED = {"accepted", "rejected"}
# Rule-based findings the rules may resolve once the evidence for them is gone (a missing record now in the file).
RESOLVABLE = {"pending", "unverified", "accepted"}


def against_previous(conn: Connection, claim_id: str, fp: str, pages_: set[int]) -> tuple[str, dict | None]:
    """How a finding detected now relates to the latest one with the same fingerprint (INC-1 to INC-3):

    - "new": none before, or the last one was resolved and it is back;
    - "supersede": it cites a page the previous one does not (new evidence); store it and supersede the old one;
    - "reviewed": accepted or rejected by a person, same evidence: not raised again;
    - "keep": still open with the same evidence: the old one stands.
    Fewer pages than before counts as the same evidence: the agent may have added citations the rules never make.
    """
    prev = findings.latest_by_fingerprint(conn, claim_id, fp)
    if prev is None:
        return "new", None
    if pages_ - {c["page"] for c in prev["citations"]}:
        return "supersede", prev
    if prev["status"] in REVIEWED:
        return "reviewed", prev
    return ("new", prev) if prev["status"] == "resolved" else ("keep", prev)


def latest_batch(conn: Connection, claim_id: str) -> str | None:
    row = conn.execute("SELECT id FROM batches WHERE claim_id = %s ORDER BY first_page DESC NULLS LAST, created_at DESC "
                       "LIMIT 1", (claim_id,)).fetchone()
    return row["id"] if row else None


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
    """Verifies and stores each candidate against the previous finding with its fingerprint (see `against_previous`).
    Returns one row per candidate for reporting: the finding id, or the existing finding it matched."""
    texts: dict[int, str] = {}
    out = []
    for c in cands:
        fp = fingerprint(c.kind, c.key)
        page_set = {x["page"] for x in c.citations}
        decision, prev = against_previous(conn, claim_id, fp, page_set)
        title = ("Check: " if c.confidence == "needs_judgment" else "") + c.title
        row = {"kind": str(c.kind), "title": title, "pages": sorted(page_set), "fingerprint": fp}
        if decision in ("reviewed", "keep"):
            out.append({**row, "title": prev["title"], "finding_id": prev["id"], "verified": prev["verified"],
                        "stored": f"existing ({prev['status']})"})
            continue
        cites = _verify(conn, claim_id, c.citations, texts)
        verified = all(x["verified"] for x in cites)
        fid = findings.insert_finding(conn, run_id=run_id, claim_id=claim_id, batch_id=batch_id, kind=str(c.kind),
                                      fingerprint=fp, title=title, rationale=c.rationale,
                                      suggested_action=c.suggested_action, citations=cites, verified=verified)
        if decision == "supersede":
            findings.supersede(conn, prev["id"], fid)
        audit.log(conn, claim_id, "rules", "finding.updated" if decision == "supersede" else "finding.created", "finding",
                  fid, {"run_id": run_id, "kind": str(c.kind), "fingerprint": fp, "verified": verified,
                        **({"supersedes": prev["id"]} if decision == "supersede" else {})})
        out.append({**row, "finding_id": fid, "verified": verified,
                    "stored": "updated" if decision == "supersede" else "new"})
    return out


def _resolving_page(conn: Connection, claim_id: str, finding: dict, through: int | None) -> int | None:
    """The first page of the document that now satisfies a missing-record finding's reference, if any."""
    quotes = [c["quote"] for c in finding["citations"]]
    row = conn.execute(
        """SELECT m.first_page FROM doc_refs r JOIN documents m ON m.id = r.matched_document_id
           WHERE r.claim_id = %(c)s AND r.quote = ANY(%(q)s) AND (%(t)s::int IS NULL OR m.first_page <= %(t)s)
           ORDER BY m.first_page LIMIT 1""", {"c": claim_id, "q": quotes, "t": through}).fetchone()
    return row["first_page"] if row else None


def resolve_findings(conn: Connection, claim_id: str, batch_id: str | None = None, detected: set[str] | None = None,
                     run_id: str | None = None) -> list[str]:
    """Resolves open rule-based findings the rule checks no longer detect as of `batch_id` (INC-2), recording the batch
    and, for a missing record, the page of the document that arrived. `detected` is the set of fingerprints the checks
    found now (computed here when not given). Agent findings are left to the agent. Returns the resolved ids."""
    if detected is None:
        data = load(conn, claim_id, batch_id)
        detected = {fingerprint(c.kind, c.key) for check in CHECKS for c in check(data)}
    through = None
    if batch_id:
        through = conn.execute("SELECT last_page FROM batches WHERE id = %s", (batch_id,)).fetchone()["last_page"]
    resolved_in = batch_id or latest_batch(conn, claim_id)
    rows = conn.execute(
        """SELECT * FROM findings f WHERE f.claim_id = %s AND f.source = 'rules' AND f.status = ANY(%s)
             AND NOT EXISTS (SELECT 1 FROM findings n WHERE n.supersedes_id = f.id)""",
        (claim_id, sorted(RESOLVABLE))).fetchall()
    out = []
    for f in rows:
        if f["fingerprint"] in detected:
            continue
        page = _resolving_page(conn, claim_id, f, through) if f["kind"] == "missing_record" else None
        findings.set_status(conn, f["id"], "resolved", resolved_batch_id=resolved_in)
        audit.log(conn, claim_id, "rules", "finding.resolved", "finding", f["id"],
                  {"run_id": run_id, "batch_id": resolved_in, "previous_status": f["status"],
                   "reason": "no longer detected by the rule checks", "evidence_page": page})
        out.append(f["id"])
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
    updated = sum(r["stored"] == "updated" for r in rows)
    runs.add_step(conn, run_id, "store_findings", {"summary": f"{len(rows)} candidates"},
                  f"{created} new, {updated} updated, {len(rows) - created - updated} already raised", 0,
                  round((time.perf_counter() - t0) * 1000))
    t0 = time.perf_counter()
    resolved = resolve_findings(conn, claim_id, batch_id, {r["fingerprint"] for r in rows}, run_id)
    runs.add_step(conn, run_id, "resolve_findings", {"summary": "open rule findings no longer detected"},
                  f"{len(resolved)} resolved", 0, round((time.perf_counter() - t0) * 1000))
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
