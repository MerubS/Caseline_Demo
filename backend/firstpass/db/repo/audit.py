from psycopg import Connection
from psycopg.types.json import Jsonb


def log(conn: Connection, claim_id: str | None, actor: str, action: str, target_type: str | None = None,
        target_id: str | None = None, detail: dict | None = None) -> int:
    """Audit row (REV-3): who did what to which target, and when. Keep page text out of `detail`."""
    return conn.execute(
        """INSERT INTO audit_log (claim_id, actor, action, target_type, target_id, detail)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
        (claim_id, actor, action, target_type, target_id, Jsonb(detail or {}))).fetchone()["id"]


def audit_for_claim(conn: Connection, claim_id: str, limit: int = 500) -> list[dict]:
    return conn.execute(
        """SELECT id, actor, action, target_type, target_id, detail, at FROM audit_log
           WHERE claim_id = %s ORDER BY at DESC, id DESC LIMIT %s""", (claim_id, limit)).fetchall()
