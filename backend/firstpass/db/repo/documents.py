from datetime import date

from psycopg import Connection

from ...schemas import DocumentInfo
from . import new_id


def insert_document(conn: Connection, *, claim_id: str, batch_id: str, doc_type: str, author: str | None,
                    doc_date: date | None, first_page: int, last_page: int, id: str | None = None,
                    author_facility: str | None = None, duplicate_of_document_id: str | None = None) -> str:
    did = id or new_id("doc")
    conn.execute(
        """INSERT INTO documents (id, claim_id, batch_id, doc_type, author, author_facility, doc_date, first_page, last_page,
                                  duplicate_of_document_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (did, claim_id, batch_id, doc_type, author, author_facility, doc_date, first_page, last_page, duplicate_of_document_id))
    return did


def assign_pages_to_document(conn: Connection, document_id: str) -> int:
    """Points the document's page range at it. Returns the number of pages updated."""
    cur = conn.execute(
        """UPDATE pages p SET document_id = d.id FROM documents d
           WHERE d.id = %s AND p.claim_id = d.claim_id AND p.n BETWEEN d.first_page AND d.last_page""", (document_id,))
    return cur.rowcount


def list_documents(conn: Connection, claim_id: str) -> list[DocumentInfo]:
    """Documents in page order. A document whose pages are all duplicates names the original's document."""
    rows = conn.execute(
        """SELECT d.*,
                  (SELECT bool_and(p.duplicate_of IS NOT NULL) FROM pages p
                    WHERE p.claim_id = d.claim_id AND p.n BETWEEN d.first_page AND d.last_page) AS all_dup,
                  (SELECT o.document_id FROM pages p JOIN pages o ON o.id = p.duplicate_of
                    WHERE p.claim_id = d.claim_id AND p.n = d.first_page) AS dup_doc
           FROM documents d WHERE d.claim_id = %s ORDER BY d.first_page""", (claim_id,)).fetchall()
    return [DocumentInfo(id=r["id"], batch_id=r["batch_id"], doc_type=r["doc_type"], date=r["doc_date"], author=r["author"],
                         first_page=r["first_page"], last_page=r["last_page"],
                         duplicate_of=r["duplicate_of_document_id"] or (r["dup_doc"] if r["all_dup"] else None))
            for r in rows]


def documents_for_rules(conn: Connection, claim_id: str, through_page: int | None = None) -> list[dict]:
    """Documents in the file (not rescanned duplicates), optionally only those up to `through_page`."""
    return conn.execute(
        """SELECT id, doc_type, doc_date, author, author_facility, first_page FROM documents
           WHERE claim_id = %(c)s AND duplicate_of_document_id IS NULL AND (%(t)s::int IS NULL OR first_page <= %(t)s)
           ORDER BY first_page""", {"c": claim_id, "t": through_page}).fetchall()
