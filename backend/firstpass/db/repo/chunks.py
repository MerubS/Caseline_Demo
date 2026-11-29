from collections.abc import Sequence

from pgvector import Vector
from psycopg import Connection

from . import page_id

RRF_K = 60  # reciprocal rank fusion constant
CANDIDATES = 30  # taken from each list before fusing


def insert_chunks(conn: Connection, claim_id: str, rows: list[dict]) -> int:
    """Bulk insert. Each row: page (claim-level n), text, doc_type (optional), embedding (list of floats, optional)."""
    data = [(page_id(claim_id, r["page"]), claim_id, r.get("doc_type"), r["text"],
             Vector(r["embedding"]) if r.get("embedding") is not None else None) for r in rows]
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO chunks (page_id, claim_id, doc_type, text, embedding) VALUES (%s, %s, %s, %s, %s)", data)
    return len(data)


def search(conn: Connection, claim_id: str, query_embedding: Sequence[float] | None, query_text: str, k: int = 8,
           doc_types: list[str] | None = None, batch_id: str | None = None) -> list[dict]:
    """Hybrid search (RET-2, RET-3): top 30 by cosine distance and top 30 by full-text rank, fused by RRF.

    Full text finds exact terms (claim numbers, drug names) that embeddings blur; vectors find paraphrases.
    Returns text, page, score, and the rank in each list (None when the chunk was not in that list).
    """
    params = {"claim": claim_id, "q": Vector(query_embedding) if query_embedding is not None else None,
              "text": query_text, "types": doc_types, "batch": batch_id, "n": CANDIDATES, "rrf": RRF_K, "k": k}
    return conn.execute(
        """
        WITH scope AS (
            SELECT c.id, c.embedding, c.tsv FROM chunks c JOIN pages p ON p.id = c.page_id
            WHERE c.claim_id = %(claim)s
              AND (%(types)s::text[] IS NULL OR c.doc_type = ANY(%(types)s::text[]))
              AND (%(batch)s::text IS NULL OR p.batch_id = %(batch)s)
        ),
        vec AS (
            SELECT id, row_number() OVER (ORDER BY embedding <=> %(q)s::vector) AS rnk FROM scope
            WHERE %(q)s::vector IS NOT NULL AND embedding IS NOT NULL
            ORDER BY embedding <=> %(q)s::vector LIMIT %(n)s
        ),
        fts AS (
            SELECT id, row_number() OVER (ORDER BY ts_rank(tsv, query) DESC, id) AS rnk
            FROM scope, websearch_to_tsquery('english', %(text)s) AS query
            WHERE tsv @@ query
            ORDER BY ts_rank(tsv, query) DESC, id LIMIT %(n)s
        ),
        fused AS (
            SELECT coalesce(vec.id, fts.id) AS id, vec.rnk AS vector_rank, fts.rnk AS text_rank,
                   coalesce(1.0 / (%(rrf)s + vec.rnk), 0) + coalesce(1.0 / (%(rrf)s + fts.rnk), 0) AS score
            FROM vec FULL JOIN fts ON fts.id = vec.id
        )
        SELECT c.id, c.text, p.n AS page, c.doc_type, f.score::float AS score, f.vector_rank, f.text_rank
        FROM fused f JOIN chunks c ON c.id = f.id JOIN pages p ON p.id = c.page_id
        ORDER BY f.score DESC, p.n, c.id
        LIMIT %(k)s
        """, params).fetchall()
