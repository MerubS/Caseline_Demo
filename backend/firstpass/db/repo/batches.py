from datetime import date

from psycopg import Connection
from psycopg.types.json import Jsonb

from ...schemas import Batch
from . import new_id

STATUSES = {"pending", "processing", "done", "failed"}


def create_batch(conn: Connection, *, claim_id: str, label: str, received: date | None = None, pdf_key: str | None = None,
                 first_page: int | None = None, last_page: int | None = None, idempotency_key: str | None = None,
                 id: str | None = None) -> str:
    """Creates a batch. A repeated idempotency key returns the existing batch instead (ING-8)."""
    total = last_page - first_page + 1 if first_page and last_page else 0
    row = conn.execute(
        """INSERT INTO batches (id, claim_id, label, received, pdf_key, first_page, last_page, pages_total, idempotency_key)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (idempotency_key) DO NOTHING RETURNING id""",
        (id or new_id("bat"), claim_id, label, received, pdf_key, first_page, last_page, total, idempotency_key)).fetchone()
    if row:
        return row["id"]
    return conn.execute("SELECT id FROM batches WHERE idempotency_key = %s", (idempotency_key,)).fetchone()["id"]


def _to_batch(conn: Connection, row: dict) -> Batch:
    failed = conn.execute(
        """SELECT n, coalesce(failed_reason, 'unreadable page') AS reason FROM pages
           WHERE batch_id = %s AND (text_source = 'failed' OR failed_reason IS NOT NULL) ORDER BY n""",
        (row["id"],)).fetchall()
    return Batch(id=row["id"], label=row["label"], received=row["received"], first_page=row["first_page"],
                 last_page=row["last_page"], status=row["status"], pages_done=row["pages_done"],
                 pages_failed=row["pages_failed"], pdf_url=row["pdf_key"] or "",
                 failed_pages=[{"page": r["n"], "reason": r["reason"]} for r in failed])


def get_batch(conn: Connection, batch_id: str) -> Batch | None:
    row = conn.execute("SELECT * FROM batches WHERE id = %s", (batch_id,)).fetchone()
    return _to_batch(conn, row) if row else None


def batches_for_claim(conn: Connection, claim_id: str) -> list[Batch]:
    rows = conn.execute(
        "SELECT * FROM batches WHERE claim_id = %s ORDER BY first_page NULLS LAST, received NULLS LAST, created_at, id",
        (claim_id,)).fetchall()
    return [_to_batch(conn, r) for r in rows]


def set_batch_status(conn: Connection, batch_id: str, status: str, pages_total: int | None = None) -> None:
    if status not in STATUSES:
        raise ValueError(f"unknown batch status {status!r}")
    conn.execute("UPDATE batches SET status = %s, pages_total = coalesce(%s, pages_total) WHERE id = %s",
                 (status, pages_total, batch_id))


def set_stage(conn: Connection, batch_id: str, stage: str | None) -> None:
    """The ingest stage the UI shows while a batch is processing (ING-7)."""
    conn.execute("UPDATE batches SET stage = %s WHERE id = %s", (stage, batch_id))


def set_page_range(conn: Connection, batch_id: str, first_page: int, last_page: int) -> None:
    conn.execute("UPDATE batches SET first_page = %s, last_page = %s, pages_total = %s WHERE id = %s",
                 (first_page, last_page, last_page - first_page + 1, batch_id))


def set_stats(conn: Connection, batch_id: str, stats: dict) -> None:
    conn.execute("UPDATE batches SET stats = %s WHERE id = %s", (Jsonb(stats), batch_id))


def get_batch_row(conn: Connection, batch_id: str) -> dict | None:
    """The raw row, including stage, stats and pdf_key (internal use)."""
    return conn.execute("SELECT * FROM batches WHERE id = %s", (batch_id,)).fetchone()


def bump_progress(conn: Connection, batch_id: str, done: int = 1, failed: int = 0) -> dict:
    """Atomic increment; safe from many workers at once. Returns the new counts."""
    return conn.execute(
        """UPDATE batches SET pages_done = pages_done + %s, pages_failed = pages_failed + %s
           WHERE id = %s RETURNING pages_done, pages_failed, pages_total""", (done, failed, batch_id)).fetchone()


def next_page_number(conn: Connection, claim_id: str) -> int:
    """Next claim-level page number. Locks the claim row so two batches never get the same numbers."""
    conn.execute("SELECT 1 FROM claims WHERE id = %s FOR UPDATE", (claim_id,))
    row = conn.execute(
        """SELECT greatest((SELECT coalesce(max(n), 0) FROM pages WHERE claim_id = %(c)s),
                           (SELECT coalesce(max(last_page), 0) FROM batches WHERE claim_id = %(c)s)) + 1 AS n""",
        {"c": claim_id}).fetchone()
    return row["n"]
