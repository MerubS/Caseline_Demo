from psycopg import Connection

from ...schemas import Changes

_NEW = """SELECT id FROM findings WHERE claim_id = %(c)s AND batch_id = %(b)s AND supersedes_id IS NULL
          AND verified AND status <> 'unverified' ORDER BY created_at, id"""
_RESOLVED = """SELECT id FROM findings WHERE claim_id = %(c)s AND resolved_batch_id = %(b)s AND status = 'resolved'
               ORDER BY created_at, id"""
_UPDATED = """SELECT id FROM findings WHERE claim_id = %(c)s AND batch_id = %(b)s AND supersedes_id IS NOT NULL
              AND verified ORDER BY created_at, id"""


def changes_for_batch(conn: Connection, claim_id: str, batch_id: str) -> Changes:
    """What changed with a batch (INC-2): findings first raised in it, resolved by it, and updated by it.

    Unverified findings are not news; they stay in the needs-check queue.
    """
    p = {"c": claim_id, "b": batch_id}
    ids = [[r["id"] for r in conn.execute(q, p).fetchall()] for q in (_NEW, _RESOLVED, _UPDATED)]
    return Changes(batch_id=batch_id, new=ids[0], resolved=ids[1], updated=ids[2])
