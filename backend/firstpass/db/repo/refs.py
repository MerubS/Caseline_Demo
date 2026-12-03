from psycopg import Connection

from ...schemas import Citation, MissingRecord, ResolvedBy
from . import new_id, page_id

REF_KEYS = ("id", "page", "ref_type", "ref_date", "ref_provider", "quote", "span_start", "span_end", "verified",
            "verify_reason")


def insert_refs(conn: Connection, claim_id: str, rows: list[dict]) -> list[str]:
    """Bulk insert of document references (EXT-6). `page` is the claim-level page number."""
    prepared = []
    for r in rows:
        if unknown := set(r) - set(REF_KEYS):
            raise ValueError(f"unknown reference keys {sorted(unknown)}")
        if not r.get("page") or not r.get("ref_type") or not r.get("quote"):
            raise ValueError("a reference needs page, ref_type and quote")
        prepared.append({**{k: None for k in REF_KEYS}, "verified": False, **r, "id": r.get("id") or new_id("ref"),
                         "claim_id": claim_id, "page_id": page_id(claim_id, r["page"])})
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO doc_refs (id, claim_id, page_id, ref_type, ref_date, ref_provider, quote, span_start, span_end,
                                     verified, verify_reason)
               VALUES (%(id)s, %(claim_id)s, %(page_id)s, %(ref_type)s, %(ref_date)s, %(ref_provider)s, %(quote)s,
                       %(span_start)s, %(span_end)s, %(verified)s, %(verify_reason)s)""", prepared)
    return [r["id"] for r in prepared]


def set_ref_match(conn: Connection, ref_id: str, document_id: str | None) -> None:
    """Records the document that satisfies a reference (EXT-7), or clears it with None."""
    conn.execute(
        """UPDATE doc_refs SET matched_document_id = %(d)s,
                  matched_page = (SELECT first_page FROM documents WHERE id = %(d)s)
           WHERE id = %(r)s""", {"d": document_id, "r": ref_id})


def unmatched_refs(conn: Connection, claim_id: str) -> list[dict]:
    return conn.execute(
        """SELECT r.id, p.n AS page, r.ref_type, r.ref_date, r.ref_provider, r.quote
           FROM doc_refs r JOIN pages p ON p.id = r.page_id
           WHERE r.claim_id = %s AND r.matched_document_id IS NULL ORDER BY p.n, r.id""", (claim_id,)).fetchall()


def missing_records(conn: Connection, claim_id: str) -> list[MissingRecord]:
    """Unmatched references (missing), plus references matched only by a later batch (resolved by it)."""
    rows = conn.execute(
        """SELECT r.*, p.n AS page, d.id AS doc_id, d.batch_id AS doc_batch
           FROM doc_refs r
           JOIN pages p ON p.id = r.page_id
           LEFT JOIN documents d ON d.id = r.matched_document_id
           WHERE r.claim_id = %s
             AND (r.matched_document_id IS NULL OR (d.batch_id <> p.batch_id AND d.first_page > p.n))
           ORDER BY p.n, r.id""", (claim_id,)).fetchall()
    return [MissingRecord(
        id=r["id"], ref_type=r["ref_type"], ref_date=r["ref_date"], provider=r["ref_provider"],
        citation=Citation(page=r["page"], quote=r["quote"], span_start=r["span_start"], span_end=r["span_end"],
                          verified=r["verified"]),
        resolved_by=ResolvedBy(document_id=r["doc_id"], page=r["matched_page"], batch_id=r["doc_batch"]) if r["doc_id"] else None,
    ) for r in rows]


def refs_for_rules(conn: Connection, claim_id: str, through_page: int | None = None) -> list[dict]:
    """Reference rows for the rule checks, with the document each appears in. `matched` is as of `through_page`: a
    reference satisfied only by a later batch still counts as unmatched then."""
    return conn.execute(
        """SELECT r.id, p.n AS page, r.ref_type, r.ref_date, r.ref_provider, r.quote,
                  (m.id IS NOT NULL AND (%(t)s::int IS NULL OR m.first_page <= %(t)s)) AS matched,
                  d.doc_type, d.doc_date, d.author AS doc_author, d.author_facility AS doc_facility
           FROM doc_refs r JOIN pages p ON p.id = r.page_id
           LEFT JOIN documents d ON d.id = p.document_id
           LEFT JOIN documents m ON m.id = r.matched_document_id
           WHERE r.claim_id = %(c)s AND p.duplicate_of IS NULL AND (%(t)s::int IS NULL OR p.n <= %(t)s)
           ORDER BY p.n, r.id""", {"c": claim_id, "t": through_page}).fetchall()
