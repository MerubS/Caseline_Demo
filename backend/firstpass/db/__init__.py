"""Database helpers. psycopg 3, plain SQL, rows as dicts. Repositories live in `db.repo`."""
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .. import config

SCHEMA = Path(__file__).with_name("schema.sql")

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()


def connect(url: str | None = None) -> psycopg.Connection:
    """A plain connection (tuple rows). For scripts and schema setup."""
    return psycopg.connect(url or config.DATABASE_URL)


def apply_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA.read_text(encoding="utf-8"))
    conn.commit()


def configure(conn: psycopg.Connection) -> None:
    """Rows as dicts, and Python vectors <-> pgvector `vector`. Needs the vector extension to exist."""
    conn.row_factory = dict_row
    register_vector(conn)
    if not conn.autocommit:
        conn.commit()  # register_vector runs a query; leave the connection idle


def pool() -> ConnectionPool:
    """The process-wide pool, created on first use."""
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ConnectionPool(config.DATABASE_URL, min_size=1, max_size=5, configure=configure, open=True)
        return _pool


def close_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


@contextmanager
def tx() -> Iterator[psycopg.Connection]:
    """A pooled connection inside a transaction: commit on success, rollback on error."""
    with pool().connection() as conn, conn.transaction():
        yield conn
