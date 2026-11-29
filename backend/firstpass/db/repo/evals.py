from psycopg import Connection
from psycopg.types.json import Jsonb

from ...schemas import EvalRun


def insert_eval_run(conn: Connection, config: dict, metrics: dict, misses: dict | None = None) -> str:
    return str(conn.execute("INSERT INTO eval_runs (config, metrics, misses) VALUES (%s, %s, %s) RETURNING id",
                            (Jsonb(config), Jsonb(metrics), Jsonb(misses or {}))).fetchone()["id"])


def _to_eval(r: dict) -> EvalRun:
    return EvalRun(id=str(r["id"]), at=r["at"], config=r["config"], metrics=r["metrics"], misses=r["misses"])


def list_eval_runs(conn: Connection) -> list[EvalRun]:
    """Iteration history, oldest first."""
    return [_to_eval(r) for r in conn.execute("SELECT * FROM eval_runs ORDER BY at, id").fetchall()]


def get_eval_run(conn: Connection, eval_id: str) -> EvalRun | None:
    r = conn.execute("SELECT * FROM eval_runs WHERE id = %s", (int(eval_id),)).fetchone()
    return _to_eval(r) if r else None


def review_cases(conn: Connection) -> list[dict]:
    """Regression cases from reviewer rejections (EVAL-8)."""
    return conn.execute(
        "SELECT id, claim_ref, expected, created_at FROM eval_cases WHERE source = 'review' ORDER BY id").fetchall()
