import hashlib
from dataclasses import asdict

from psycopg import Connection
from psycopg.types.json import Jsonb

from ...citations import normalize
from ...ocr import PageText
from ...schemas import PageInfo
from . import page_id


def text_hash(text: str) -> str | None:
    """SHA-256 of the normalized text, so a rescanned copy hashes like the original. None for empty pages."""
    norm = normalize(text)[0]
    return hashlib.sha256(norm.encode("utf-8")).hexdigest() if norm else None


def insert_pages(conn: Connection, batch_id: str, pages: list[PageText], first_n: int) -> list[str]:
    """Stores pages of a batch PDF. A page's claim number is first_n + its 0-based PDF index, so pages can be
    stored one at a time as they are read. Re-inserting the same page is a no-op."""
    claim_id = conn.execute("SELECT claim_id FROM batches WHERE id = %s", (batch_id,)).fetchone()["claim_id"]
    rows = []
    for p in pages:
        n = first_n + p.index
        rows.append((page_id(claim_id, n), batch_id, claim_id, n, p.index + 1, p.text, text_hash(p.text), p.source,
                     p.ocr_confidence, Jsonb([asdict(ln) for ln in p.lines]) if p.lines else None, p.failed_reason))
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO pages (id, batch_id, claim_id, n, page_in_batch, text, text_hash, text_source, ocr_conf,
                                  ocr_lines, failed_reason)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING""", rows)
    return [r[0] for r in rows]


def get_page(conn: Connection, claim_id: str, n: int) -> PageInfo | None:
    r = conn.execute("SELECT * FROM pages WHERE claim_id = %s AND n = %s", (claim_id, n)).fetchone()
    if not r:
        return None
    return PageInfo(n=r["n"], batch_id=r["batch_id"], page_in_batch=r["page_in_batch"], document_id=r["document_id"],
                    text=r["text"], scanned=(r["text_source"] or "text_layer") != "text_layer")


def find_duplicate(conn: Connection, claim_id: str, text_hash: str | None, before_n: int) -> dict | None:
    """The earliest original page (not itself a duplicate) with the same text, before page `before_n`."""
    if not text_hash:
        return None
    return conn.execute(
        """SELECT id, n FROM pages WHERE claim_id = %s AND text_hash = %s AND n < %s AND duplicate_of IS NULL
           ORDER BY n LIMIT 1""", (claim_id, text_hash, before_n)).fetchone()


def mark_duplicate(conn: Connection, page_id: str, original_page_id: str) -> None:
    conn.execute("UPDATE pages SET duplicate_of = %s WHERE id = %s", (original_page_id, page_id))


def pages_for_batch(conn: Connection, batch_id: str) -> list[dict]:
    """Rows for ingest steps (classification, extraction). Includes text; never log it."""
    return conn.execute(
        """SELECT id, n, page_in_batch, text, text_hash, text_source, ocr_conf, duplicate_of, document_id
           FROM pages WHERE batch_id = %s ORDER BY n""", (batch_id,)).fetchall()
