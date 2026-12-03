from datetime import date

from psycopg import Connection

from ...schemas import Claim
from . import batches, new_id


def create_claim(conn: Connection, *, title: str, claimant: str, claim_number: str, adj_number: str,
                 injury_date: date | None, body_parts: list[str], id: str | None = None) -> str:
    """Creates the claim; an existing id is left unchanged. Returns the id."""
    cid = id or new_id("clm")
    conn.execute(
        """INSERT INTO claims (id, name, title, claimant, claim_number, adj_number, injury_date, body_parts)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING""",
        (cid, title, title, claimant, claim_number, adj_number, injury_date, body_parts))
    return cid


def _to_claim(conn: Connection, row: dict) -> Claim:
    bs = batches.batches_for_claim(conn, row["id"])
    pages = conn.execute("SELECT count(*) AS n FROM pages WHERE claim_id = %s", (row["id"],)).fetchone()["n"]
    planned = max((b.last_page or 0 for b in bs), default=0)
    latest = conn.execute("SELECT id FROM runs WHERE claim_id = %s ORDER BY started_at DESC, id DESC LIMIT 1",
                          (row["id"],)).fetchone()
    return Claim(id=row["id"], title=row["title"] or row["name"], claimant=row["claimant"] or "",
                 claim_number=row["claim_number"] or "", adj_number=row["adj_number"] or "",
                 injury_date=row["injury_date"], body_parts=row["body_parts"], batches=bs,
                 pages_total=max(pages, planned), latest_run_id=latest["id"] if latest else None)


def get_claim(conn: Connection, claim_id: str) -> Claim | None:
    row = conn.execute("SELECT * FROM claims WHERE id = %s", (claim_id,)).fetchone()
    return _to_claim(conn, row) if row else None


def list_claims(conn: Connection) -> list[Claim]:
    return [_to_claim(conn, r) for r in conn.execute("SELECT * FROM claims ORDER BY created_at, id").fetchall()]
