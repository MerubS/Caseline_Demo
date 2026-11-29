"""Repositories: every read and write, one module per area.

Each function takes a connection first (rows as dicts, see `db.configure`), so the caller owns the
transaction. Functions that must be atomic on their own open a nested `conn.transaction()` (a savepoint
inside the caller's transaction). Parameterized SQL only. Never log page or document text.
"""
import secrets


def new_id(prefix: str) -> str:
    """Readable prefix plus a short random suffix, e.g. fnd_3f9a1c07b2."""
    return f"{prefix}_{secrets.token_hex(5)}"


def page_id(claim_id: str, n: int) -> str:
    return f"{claim_id}:p{n}"
