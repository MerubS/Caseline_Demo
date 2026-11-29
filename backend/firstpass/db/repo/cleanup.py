from psycopg import Connection


def delete_batch_derived(conn: Connection, batch_id: str) -> list[tuple[str, str]]:
    """Deletes everything ingest derived from one batch (pages, documents, events, references, chunks) in one
    transaction (ING-8). Links from other batches into this one are cleared; the claim-wide link and match stage
    rebuilds them. Returns (page id, original page id) pairs of other batches' duplicate pages that pointed at
    this batch, so the caller can restore them once the pages exist again (page ids are stable: claim:pN).
    """
    with conn.transaction():
        gone_pages = [r["id"] for r in conn.execute("SELECT id FROM pages WHERE batch_id = %s", (batch_id,)).fetchall()]
        gone_docs = [r["id"] for r in conn.execute("SELECT id FROM documents WHERE batch_id = %s", (batch_id,)).fetchall()]
        p = {"b": batch_id, "pages": gone_pages, "docs": gone_docs}
        pointing = conn.execute(
            "SELECT id, duplicate_of FROM pages WHERE batch_id <> %(b)s AND duplicate_of = ANY(%(pages)s)", p).fetchall()
        conn.execute("UPDATE pages SET duplicate_of = NULL WHERE batch_id <> %(b)s AND duplicate_of = ANY(%(pages)s)", p)
        conn.execute(
            """UPDATE events SET original_event_id = NULL
               WHERE original_event_id IN (SELECT id FROM events WHERE page_id = ANY(%(pages)s))
                 AND NOT page_id = ANY(%(pages)s)""", p)
        conn.execute("UPDATE doc_refs SET matched_document_id = NULL, matched_page = NULL WHERE matched_document_id = ANY(%(docs)s)", p)
        conn.execute(
            """UPDATE documents SET duplicate_of_document_id = NULL
               WHERE duplicate_of_document_id = ANY(%(docs)s) AND NOT id = ANY(%(docs)s)""", p)
        conn.execute("DELETE FROM chunks WHERE page_id = ANY(%(pages)s)", p)
        conn.execute("DELETE FROM events WHERE page_id = ANY(%(pages)s)", p)
        conn.execute("DELETE FROM doc_refs WHERE page_id = ANY(%(pages)s)", p)
        conn.execute("DELETE FROM pages WHERE batch_id = %(b)s", p)
        conn.execute("DELETE FROM documents WHERE id = ANY(%(docs)s)", p)
        conn.execute(
            """UPDATE batches SET pages_done = 0, pages_failed = 0, stats = NULL, stage = NULL, status = 'pending'
               WHERE id = %(b)s""", p)
    return [(r["id"], r["duplicate_of"]) for r in pointing]
