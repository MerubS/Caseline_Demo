import json

from psycopg import Connection
from psycopg.types.json import Jsonb

from ...schemas import AgentStep, Run
from . import new_id

END_STATES = {"done", "limited", "failed", "cancelled"}


def create_run(conn: Connection, claim_id: str, batch_id: str | None, config: dict) -> str:
    rid = new_id("run")
    conn.execute("INSERT INTO runs (id, claim_id, batch_id, config) VALUES (%s, %s, %s, %s)",
                 (rid, claim_id, batch_id, Jsonb(config)))
    return rid


def get_run(conn: Connection, run_id: str) -> Run | None:
    r = conn.execute("SELECT * FROM runs WHERE id = %s", (run_id,)).fetchone()
    if not r:
        return None
    return Run(id=r["id"], status=r["status"], started_at=r["started_at"], ended_at=r["ended_at"], tokens=r["tokens"],
               cost_usd=float(r["cost_usd"]))


def finish_run(conn: Connection, run_id: str, status: str, tokens: int, cost: float) -> None:
    if status not in END_STATES:
        raise ValueError(f"a run ends as one of {sorted(END_STATES)}, not {status!r}")
    conn.execute("UPDATE runs SET status = %s, tokens = %s, cost_usd = %s, ended_at = now() WHERE id = %s",
                 (status, tokens, cost, run_id))


def add_step(conn: Connection, run_id: str, tool: str, input: dict, output_summary: str, tokens: int, ms: int) -> int:
    """Records one agent step (AGT-7). Locks the run row so concurrent steps get gap-free seq values."""
    with conn.transaction():
        if not conn.execute("SELECT 1 FROM runs WHERE id = %s FOR UPDATE", (run_id,)).fetchone():
            raise LookupError(f"run {run_id} not found")
        return conn.execute(
            """INSERT INTO agent_steps (run_id, seq, tool, input, output_summary, tokens, ms)
               SELECT %(r)s, coalesce(max(seq), 0) + 1, %(tool)s, %(input)s, %(out)s, %(tokens)s, %(ms)s
               FROM agent_steps WHERE run_id = %(r)s
               RETURNING seq""",
            {"r": run_id, "tool": tool, "input": Jsonb(input), "out": output_summary, "tokens": tokens, "ms": ms}).fetchone()["seq"]


def _input_summary(data: dict) -> str:
    """One line for the trace: an explicit `summary` key, or the compact JSON input."""
    if isinstance(data.get("summary"), str):
        return data["summary"]
    s = json.dumps(data, separators=(", ", ": "), ensure_ascii=False)
    return s if len(s) <= 160 else s[:157] + "..."


def steps_after(conn: Connection, run_id: str, seq: int = 0, limit: int = 200) -> list[AgentStep]:
    rows = conn.execute(
        "SELECT * FROM agent_steps WHERE run_id = %s AND seq > %s ORDER BY seq LIMIT %s", (run_id, seq, limit)).fetchall()
    return [AgentStep(seq=r["seq"], tool=r["tool"], input_summary=_input_summary(r["input"]),
                      output_summary=r["output_summary"] or "", tokens=r["tokens"], ms=r["ms"]) for r in rows]
