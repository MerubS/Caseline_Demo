"""Reads what the pipeline stored for a claim, and a case's answer key, into the shapes `score` takes."""
import json
from pathlib import Path

from psycopg import Connection

from .. import config
from ..db.seed import REPO_ROOT
from ..rules.run import RULES_VERSION
from .score import Stored

CASES = REPO_ROOT / "data" / "cases"


def case_dir(case: str) -> Path:
    """A case id (file_a) or a path to a case folder."""
    p = Path(case)
    return p if (p / "answer_key.json").exists() else CASES / case


def load_key(case: str) -> tuple[dict, dict | None]:
    d = case_dir(case)
    key = json.loads((d / "answer_key.json").read_text(encoding="utf-8"))
    ocr = d / "rendered" / "ocr_report.json"
    return key, json.loads(ocr.read_text(encoding="utf-8")) if ocr.exists() else None


def latest_rules_run(conn: Connection, claim_id: str) -> str | None:
    row = conn.execute("""SELECT id FROM runs WHERE claim_id = %s AND config->>'type' IN ('rules', 'review')
                          ORDER BY started_at DESC, id DESC LIMIT 1""", (claim_id,)).fetchone()
    return row["id"] if row else None


def run_batch_label(conn: Connection, key: dict, run_id: str) -> str | None:
    """The key's batch id (b1, b2) that a run was limited to, matched on first page; None for the whole claim."""
    row = conn.execute("""SELECT b.first_page FROM runs r JOIN batches b ON b.id = r.batch_id WHERE r.id = %s""",
                       (run_id,)).fetchone()
    if not row:
        return None
    return next((b["id"] for b in key["batches"] if b["first_page"] == row["first_page"]), None)


def issues_for(key: dict, batch: str | None) -> list[dict]:
    """Planted issues a run could see: those detectable in its batch or an earlier one (all, without a batch)."""
    if batch is None:
        return key["findings"]
    order = [b["id"] for b in key["batches"]]
    return [i for i in key["findings"] if order.index(i["detectable_in"]) <= order.index(batch)]


def load_stored(conn: Connection, claim_id: str, run_id: str | None) -> Stored:
    """Rows on duplicate pages are left out (they are scored through `duplicates`). Findings are what a reviewer sees
    after `run_id`: the claim's findings from that run and earlier ones, not superseded."""
    events = conn.execute(
        """SELECT e.id, p.n AS page, e.service_date AS date, e.event_type AS type, e.provenance, e.original_event_id,
                  o.n AS original_page, e.quote, e.verified
           FROM events e JOIN pages p ON p.id = e.page_id
           LEFT JOIN events oe ON oe.id = e.original_event_id LEFT JOIN pages o ON o.id = oe.page_id
           WHERE e.claim_id = %s AND p.duplicate_of IS NULL ORDER BY p.n, e.id""", (claim_id,)).fetchall()
    refs = conn.execute(
        """SELECT p.n AS page, r.ref_type, r.ref_date, r.matched_page, r.quote FROM doc_refs r JOIN pages p ON p.id = r.page_id
           WHERE r.claim_id = %s AND p.duplicate_of IS NULL ORDER BY p.n, r.id""", (claim_id,)).fetchall()
    dups = conn.execute(
        """SELECT p.n AS page, o.n AS original FROM pages p JOIN pages o ON o.id = p.duplicate_of
           WHERE p.claim_id = %s ORDER BY p.n""", (claim_id,)).fetchall()
    texts = {r["n"]: r["text"] for r in conn.execute("SELECT n, text FROM pages WHERE claim_id = %s", (claim_id,)).fetchall()}
    findings = [] if run_id is None else conn.execute(
        """SELECT f.id, f.kind, f.title, f.verified, f.status, f.citations FROM findings f JOIN runs r ON r.id = f.run_id
           WHERE f.claim_id = %(c)s AND r.started_at <= (SELECT started_at FROM runs WHERE id = %(r)s)
             AND NOT EXISTS (SELECT 1 FROM findings n WHERE n.supersedes_id = f.id)
           ORDER BY f.created_at, f.id""", {"c": claim_id, "r": run_id}).fetchall()
    return Stored(events=events, refs=refs, duplicates=[(d["page"], d["original"]) for d in dups], findings=findings,
                  page_texts=texts, usage=usage(conn, claim_id, run_id))


def usage(conn: Connection, claim_id: str, run_id: str | None) -> dict:
    """Tokens, dollars and seconds from ingest (batch stats) plus the scored run (EVAL-7)."""
    stats = [r["stats"] or {} for r in conn.execute(
        "SELECT stats FROM batches WHERE claim_id = %s ORDER BY first_page", (claim_id,)).fetchall()]
    run = conn.execute("SELECT tokens, cost_usd, started_at, ended_at FROM runs WHERE id = %s", (run_id,)).fetchone() \
        if run_id else None
    unpriced = sorted({m for s in stats for m, v in (s.get("models") or {}).items()
                       if (v.get("input_tokens", 0) + v.get("output_tokens", 0)) and not v.get("cost_usd")})
    run_seconds = (run["ended_at"] - run["started_at"]).total_seconds() if run and run["ended_at"] else 0.0
    return {
        "tokens": sum(s.get("tokens", 0) for s in stats) + (run["tokens"] if run else 0),
        "cost_usd": sum(float(s.get("cost_usd", 0)) for s in stats) + (float(run["cost_usd"]) if run else 0.0),
        "seconds": sum(sum((s.get("seconds") or {}).values()) for s in stats) + run_seconds,
        "pages": sum((s.get("pages") or {}).get("total", 0) for s in stats),
        "failed_pages": sum((s.get("pages") or {}).get("failed", 0) for s in stats),
        "unpriced": unpriced,
        "models": sorted({m for s in stats for m in (s.get("models") or {})}),
        "prompt_versions": next((s["prompt_versions"] for s in stats if s.get("prompt_versions")), {}),
    }


def run_config(case: str, label: str, run_id: str | None, stored: Stored) -> dict:
    """The full configuration stored with an eval run (EVAL-9). `*_model` keys feed the Evals page summary."""
    models = stored.usage.get("models", [])
    pv = stored.usage.get("prompt_versions") or []
    pv = [f"{k} {v}" for k, v in sorted(pv.items())] if isinstance(pv, dict) else [str(x) for x in pv]
    return {
        "label": label, "case": case, "run_id": run_id, "rules_version": RULES_VERSION,
        "llm_model": ", ".join(m for m in models if "embed" not in m) or None,
        "embed_model": ", ".join(m for m in models if "embed" in m) or None,
        "prompt_version": ", ".join(pv) or None,
        "threshold": config.CITATION_MATCH_THRESHOLD,
        "near_dup_min_score": config.NEAR_DUP_MIN_SCORE, "near_dup_dated_min_score": config.NEAR_DUP_DATED_MIN_SCORE,
        "chunk_size": config.CHUNK_SIZE,
        "chunk_overlap": config.CHUNK_OVERLAP, "treatment_gap_days": config.TREATMENT_GAP_DAYS,
        "ur_window_days": config.UR_WINDOW_DAYS, "unpriced_models": stored.usage.get("unpriced", []),
    }
